// Package upstream finds new Tor Browser releases and verifies them.
//
// The Tor Project's version file only says that something may be new. What we
// trust is the signed checksum list. OpenPGP signatures don't cover a file's
// name, so checking only the archive's own signature would let a hostile
// mirror pass off an old, vulnerable release as the new one. The checksum list
// is signed and names the version, which closes that gap.
package upstream

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"purili/updates/internal/version"
)

// SigningKey is the primary key published at
// https://support.torproject.org/tbb/how-to-verify-signature
const SigningKey = "EF6E286DDA85EA2A4BA7DE684E2C6E8793298290"

const (
	DefaultVersionURL = "https://aus1.torproject.org/torbrowser/update_3/release/download-linux-x86_64.json"
	DefaultDistURL    = "https://dist.torproject.org/torbrowser"
	sumsName          = "sha256sums-signed-build.txt"
)

type Source struct {
	VersionURL string
	DistURL    string
	Keyring    string // file with the Tor Browser public key
	SigningKey string // primary fingerprint; SigningKey unless testing
	Client     *http.Client
}

type Release struct {
	Version  version.Version
	Dir      string
	Files    map[string]string // name -> SHA-256
	SignedAt time.Time
}

// Latest asks which stable version is current. The answer isn't trusted.
func (s *Source) Latest(ctx context.Context) (version.Version, error) {
	b, err := s.get(ctx, s.VersionURL, 64<<10)
	if err != nil {
		return version.Version{}, err
	}
	var v struct {
		Version string `json:"version"`
	}
	if err := json.Unmarshal(b, &v); err != nil {
		return version.Version{}, fmt.Errorf("version file: %w", err)
	}
	return version.ParseUpstream(v.Version)
}

// Fetch downloads the named files of a release into dir and verifies them.
// "%s" in a name stands for the version. Nothing unverified stays in dir.
func (s *Source) Fetch(ctx context.Context, v version.Version, dir string, names []string) (*Release, error) {
	base := s.DistURL + "/" + v.Upstream + "/"
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	sums, err := s.get(ctx, base+sumsName, 1<<20)
	if err != nil {
		return nil, err
	}
	sig, err := s.get(ctx, base+sumsName+".asc", 64<<10)
	if err != nil {
		return nil, err
	}
	sumsPath := filepath.Join(dir, sumsName)
	if err := os.WriteFile(sumsPath, sums, 0o644); err != nil {
		return nil, err
	}
	if err := os.WriteFile(sumsPath+".asc", sig, 0o644); err != nil {
		return nil, err
	}
	discard := func() { os.Remove(sumsPath); os.Remove(sumsPath + ".asc") }
	rel := &Release{Version: v, Dir: dir, Files: map[string]string{}}
	if rel.SignedAt, err = s.verify(ctx, sumsPath); err != nil {
		discard()
		return nil, err
	}
	want, err := parseSums(sums)
	if err != nil {
		discard()
		return nil, err
	}
	for _, pattern := range names {
		name := strings.ReplaceAll(pattern, "%s", v.Upstream)
		if !strings.Contains(name, v.Upstream) {
			return nil, fmt.Errorf("%s doesn't carry the version, so its age can't be checked", name)
		}
		sum, ok := want[name]
		if !ok {
			discard()
			return nil, fmt.Errorf("the signed list for %s doesn't contain %s: wrong or old release", v, name)
		}
		if err := s.download(ctx, base+name, filepath.Join(dir, name), sum); err != nil {
			return nil, err
		}
		rel.Files[name] = sum
	}
	return rel, nil
}

func (s *Source) verify(ctx context.Context, path string) (signed time.Time, err error) {
	keyring, err := filepath.Abs(s.Keyring)
	if err != nil {
		return
	}
	cmd := exec.CommandContext(ctx, "gpgv", "--status-fd", "1", "--keyring", keyring, path+".asc", path)
	var stdout, stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	if err = cmd.Run(); err != nil {
		return signed, fmt.Errorf("signature check failed: %w: %s", err, strings.TrimSpace(stderr.String()))
	}
	return parseStatus(stdout.String(), s.SigningKey)
}

// parseStatus requires exactly one valid signature, made by the pinned key.
func parseStatus(status, primary string) (signed time.Time, err error) {
	valid := 0
	for _, line := range strings.Split(status, "\n") {
		f := strings.Fields(line)
		if len(f) < 2 || f[0] != "[GNUPG:]" {
			continue
		}
		switch f[1] {
		case "BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG":
			return signed, fmt.Errorf("signature check failed: %s", f[1])
		case "VALIDSIG":
			// VALIDSIG fpr date timestamp expire ... primary-fpr
			if len(f) < 12 || f[11] != primary {
				return signed, errors.New("signed by a key other than the Tor Browser key")
			}
			sec, perr := strconv.ParseInt(f[4], 10, 64)
			if perr != nil {
				return signed, perr
			}
			signed = time.Unix(sec, 0).UTC()
			valid++
		}
	}
	if valid != 1 {
		return signed, fmt.Errorf("found %d valid signatures, want 1", valid)
	}
	return signed, nil
}

var sumLine = regexp.MustCompile(`^([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]*)$`)

func parseSums(b []byte) (map[string]string, error) {
	out := map[string]string{}
	for _, line := range strings.Split(strings.TrimSpace(string(b)), "\n") {
		m := sumLine.FindStringSubmatch(line)
		if m == nil {
			return nil, fmt.Errorf("unexpected line in checksum list: %q", line)
		}
		if _, dup := out[m[2]]; dup {
			return nil, fmt.Errorf("%s is listed twice", m[2])
		}
		out[m[2]] = m[1]
	}
	return out, nil
}

func (s *Source) request(ctx context.Context, url string) (*http.Response, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := s.Client.Do(req)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		resp.Body.Close()
		return nil, fmt.Errorf("%s: %s", url, resp.Status)
	}
	return resp, nil
}

func (s *Source) get(ctx context.Context, url string, limit int64) ([]byte, error) {
	resp, err := s.request(ctx, url)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err == nil && int64(len(b)) > limit {
		err = fmt.Errorf("%s is larger than expected", url)
	}
	return b, err
}

func (s *Source) download(ctx context.Context, url, dest, sum string) error {
	if have, err := fileSum(dest); err == nil && have == sum {
		return nil
	}
	resp, err := s.request(ctx, url)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	tmp := dest + ".unverified"
	f, err := os.Create(tmp)
	if err != nil {
		return err
	}
	defer os.Remove(tmp)
	h := sha256.New()
	_, err = io.Copy(io.MultiWriter(f, h), io.LimitReader(resp.Body, 4<<30))
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		return err
	}
	if got := hex.EncodeToString(h.Sum(nil)); got != sum {
		return fmt.Errorf("%s doesn't match the signed list", filepath.Base(dest))
	}
	return os.Rename(tmp, dest)
}

func fileSum(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

// KeyExpiry returns when the last usable signing subkey in the keyring expires.
// The zero time means that none is usable.
func KeyExpiry(ctx context.Context, keyring string) (time.Time, error) {
	home, err := os.MkdirTemp("", "gpg")
	if err != nil {
		return time.Time{}, err
	}
	defer os.RemoveAll(home)
	out, err := exec.CommandContext(ctx, "gpg", "--homedir", home, "--batch", "--with-colons", "--show-keys", keyring).Output()
	if err != nil {
		return time.Time{}, err
	}
	var last time.Time
	for _, line := range strings.Split(string(out), "\n") {
		f := strings.Split(line, ":")
		if f[0] != "sub" || len(f) < 12 || f[1] == "r" || f[1] == "e" || !strings.Contains(f[11], "s") {
			continue
		}
		if sec, err := strconv.ParseInt(f[6], 10, 64); err == nil {
			if t := time.Unix(sec, 0).UTC(); t.After(last) {
				last = t
			}
		}
	}
	return last, nil
}
