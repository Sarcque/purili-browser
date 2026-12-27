package client

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/theupdateframework/go-tuf/v2/metadata"
	"golang.org/x/net/proxy"
)

const (
	stallTimeout = 90 * time.Second
	attempts     = 5
)

// torClient returns an HTTP client that can only connect through Tor. There is
// no fallback: without the SOCKS address nothing is sent.
func torClient(socks string, roots *x509.CertPool) (*http.Client, error) {
	network, addr := "tcp", socks
	if p, ok := strings.CutPrefix(socks, "unix:"); ok {
		network, addr = "unix", p
	} else if host, _, err := net.SplitHostPort(socks); err != nil || !net.ParseIP(host).IsLoopback() {
		return nil, fmt.Errorf("SOCKS address %q must be unix:/path or a port on this computer", socks)
	}
	if addr == "" {
		return nil, errors.New("no SOCKS address for Tor")
	}
	// Tor gives each user name and password its own circuit.
	auth := &proxy.Auth{User: "purili-update", Password: rand.Text()}
	d, err := proxy.SOCKS5(network, addr, auth, &net.Dialer{Timeout: 10 * time.Second})
	if err != nil {
		return nil, err
	}
	return &http.Client{
		Transport: &http.Transport{
			Proxy:                 nil, // ignore http_proxy and friends
			DialContext:           d.(proxy.ContextDialer).DialContext,
			TLSClientConfig:       &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12},
			DisableCompression:    true,
			ResponseHeaderTimeout: stallTimeout,
			MaxIdleConns:          1,
		},
		CheckRedirect: checkRedirect,
	}, nil
}

// checkURL accepts an onion address, or HTTPS on GitHub. HTTPS stops the last
// Tor relay from reading or changing the download; onion addresses don't need it.
func checkURL(s string) error {
	u, err := url.Parse(s)
	if err != nil {
		return err
	}
	if u.User == nil && u.Port() == "" {
		host := u.Hostname()
		switch {
		case u.Scheme == "http" && strings.HasSuffix(host, ".onion"):
			return nil
		case u.Scheme == "https" && (host == "github.com" || strings.HasSuffix(host, ".github.io")):
			return nil
		}
	}
	return fmt.Errorf("update address %q is neither an onion address nor GitHub", s)
}

// checkRedirect allows what GitHub does for release files: one step from
// github.com to its own download servers, always encrypted.
func checkRedirect(req *http.Request, via []*http.Request) error {
	if len(via) == 1 && via[0].URL.Scheme == "https" && via[0].URL.Hostname() == "github.com" &&
		req.URL.Scheme == "https" && req.URL.Port() == "" && strings.HasSuffix(req.URL.Hostname(), ".githubusercontent.com") {
		req.Header.Del("Referer")
		return nil
	}
	return fmt.Errorf("redirect to %s is not allowed", req.URL.Host)
}

type fetcher struct {
	ctx    context.Context
	client *http.Client
}

func (f *fetcher) open(ctx context.Context, u string, from int64) (*http.Response, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	if err != nil {
		return nil, err
	}
	// The same for everyone: the server learns no version and no ID.
	req.Header.Set("User-Agent", "purili-update")
	if from > 0 {
		req.Header.Set("Range", fmt.Sprintf("bytes=%d-", from))
	}
	return f.client.Do(req)
}

// DownloadFile fetches signed metadata for the TUF library.
func (f *fetcher) DownloadFile(u string, limit int64, _ time.Duration) ([]byte, error) {
	ctx, cancel := context.WithTimeout(f.ctx, stallTimeout)
	defer cancel()
	resp, err := f.open(ctx, u, 0)
	if err != nil {
		return nil, &unreachable{err}
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, &metadata.ErrDownloadHTTP{StatusCode: resp.StatusCode, URL: u}
	}
	b, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil {
		return nil, &unreachable{err}
	}
	if int64(len(b)) > limit {
		return nil, &metadata.ErrDownloadLengthMismatch{Msg: u + " is too large"}
	}
	return b, nil
}

type unreachable struct{ err error }

func (e *unreachable) Error() string { return "update server not reached: " + e.err.Error() }
func (e *unreachable) Unwrap() error { return e.err }

// download fetches an archive, continuing where an interrupted download
// stopped. It returns only when length and SHA-256 match the signed list.
func (f *fetcher) download(u, path string, length int64, sum []byte) error {
	var last error
	for try := range attempts {
		if try > 0 {
			select {
			case <-f.ctx.Done():
				return &unreachable{f.ctx.Err()}
			case <-time.After(time.Duration(try) * retryPause):
			}
		}
		done, err := f.resume(u, path, length)
		if err != nil {
			last = &unreachable{err}
			continue
		}
		if !done {
			last = &unreachable{errors.New("connection ended early")}
			continue
		}
		if err := verifyFile(path, length, sum); err != nil {
			os.Remove(path)
			return err
		}
		return nil
	}
	return last
}

var retryPause = 5 * time.Second

func (f *fetcher) resume(u, path string, length int64) (bool, error) {
	out, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return false, err
	}
	defer out.Close()
	have, err := out.Seek(0, io.SeekEnd)
	if err != nil {
		return false, err
	}
	if have > length {
		have = 0
	}
	if have == length {
		return true, nil
	}
	ctx, cancel := context.WithCancel(f.ctx)
	defer cancel()
	resp, err := f.open(ctx, u, have)
	if err != nil {
		return false, err
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case http.StatusPartialContent:
		if !strings.HasPrefix(resp.Header.Get("Content-Range"), fmt.Sprintf("bytes %d-", have)) {
			return false, errors.New("server sent the wrong part of the file")
		}
	case http.StatusOK:
		have = 0
	default:
		return false, fmt.Errorf("server answered %s", resp.Status)
	}
	if err := out.Truncate(have); err != nil {
		return false, err
	}
	if _, err := out.Seek(have, io.SeekStart); err != nil {
		return false, err
	}
	stall := time.AfterFunc(stallTimeout, cancel)
	defer stall.Stop()
	body := io.LimitReader(resp.Body, length-have)
	buf := make([]byte, 64<<10)
	for {
		n, err := body.Read(buf)
		if n > 0 {
			stall.Reset(stallTimeout)
			if _, err := out.Write(buf[:n]); err != nil {
				return false, err
			}
			have += int64(n)
		}
		if errors.Is(err, io.EOF) {
			return have == length, out.Sync()
		}
		if err != nil {
			return false, err
		}
	}
}

func verifyFile(path string, length int64, sum []byte) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	h := sha256.New()
	n, err := io.Copy(h, f)
	if err != nil {
		return err
	}
	if got := h.Sum(nil); n != length || len(sum) != sha256.Size || hex.EncodeToString(got) != hex.EncodeToString(sum) {
		return &refused{fmt.Errorf("%s doesn't match the signed list", filepath.Base(path))}
	}
	return nil
}
