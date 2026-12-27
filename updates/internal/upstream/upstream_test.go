package upstream

import (
	"bytes"
	"context"
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"purili/updates/internal/version"
)

// gpgKey is a throwaway OpenPGP key in its own home folder.
type gpgKey struct{ home, keyring, fpr string }

func newKey(t *testing.T) gpgKey {
	t.Helper()
	home, err := os.MkdirTemp("", "g") // short path: gpg-agent's socket has a length limit
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		exec.Command("gpgconf", "--homedir", home, "--kill", "all").Run()
		os.RemoveAll(home)
	})
	k := gpgKey{home: home, keyring: filepath.Join(home, "pub.gpg")}
	k.gpg(t, nil, "--passphrase", "", "--quick-gen-key", "test@example.invalid", "ed25519", "sign", "1y")
	for _, l := range strings.Split(k.gpg(t, nil, "--with-colons", "--list-keys"), "\n") {
		if f := strings.Split(l, ":"); f[0] == "fpr" && k.fpr == "" {
			k.fpr = f[9]
		}
	}
	os.WriteFile(k.keyring, []byte(k.gpg(t, nil, "--export")), 0o644)
	return k
}

func (k gpgKey) gpg(t *testing.T, in []byte, args ...string) string {
	t.Helper()
	cmd := exec.Command("gpg", append([]string{"--homedir", k.home, "--batch", "--pinentry-mode", "loopback"}, args...)...)
	cmd.Stdin = bytes.NewReader(in)
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		t.Fatalf("gpg %v: %v\n%s", args, err, &stderr)
	}
	return string(out)
}

type mirror map[string][]byte

func (m mirror) release(t *testing.T, k gpgKey, v, content string) {
	name := "tor-browser-linux-x86_64-" + v + ".tar.xz"
	sums := fmt.Appendf(nil, "%x  %s\n", sha256.Sum256([]byte(content)), name)
	m["/"+v+"/"+name] = []byte(content)
	m["/"+v+"/"+sumsName] = sums
	m["/"+v+"/"+sumsName+".asc"] = []byte(k.gpg(t, sums, "--armor", "--detach-sign"))
}

func (m mirror) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if b, ok := m[r.URL.Path]; ok {
		w.Write(b)
		return
	}
	http.NotFound(w, r)
}

func TestFetch(t *testing.T) {
	tor, other := newKey(t), newKey(t)
	const file = "/16.0.4/tor-browser-linux-x86_64-16.0.4.tar.xz"
	const list = "/16.0.4/" + sumsName
	for _, tc := range []struct {
		name   string
		change func(m mirror)
		want   string // part of the error; empty means accepted
	}{
		{"genuine", func(mirror) {}, ""},
		{"changed archive", func(m mirror) { m[file] = []byte("evil") }, "doesn't match the signed list"},
		{"changed list", func(m mirror) { m[list] = append(m[list], ' ') }, "signature check failed"},
		{"signed by someone else", func(m mirror) { m.release(t, other, "16.0.4", "evil") }, "signature check failed"},
		{"signature missing", func(m mirror) { delete(m, list+".asc") }, "404"},
		{"old release under the new number", func(m mirror) {
			for p, b := range m {
				if strings.HasPrefix(p, "/16.0.3/") {
					m[strings.ReplaceAll(p, "16.0.3", "16.0.4")] = b
				}
			}
		}, "wrong or old release"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			m := mirror{}
			m.release(t, tor, "16.0.3", "old browser")
			m.release(t, tor, "16.0.4", "new browser")
			tc.change(m)
			srv := httptest.NewServer(m)
			defer srv.Close()
			s := Source{DistURL: srv.URL, Keyring: tor.keyring, SigningKey: tor.fpr, Client: srv.Client()}
			v, _ := version.ParseUpstream("16.0.4")
			dir := t.TempDir()
			_, err := s.Fetch(context.Background(), v, dir, []string{"tor-browser-linux-x86_64-%s.tar.xz"})
			if tc.want == "" {
				if err != nil {
					t.Fatal(err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("error = %v, want %q", err, tc.want)
			}
			if _, err := os.Stat(filepath.Join(dir, filepath.Base(file))); err == nil {
				t.Error("an unverified archive was left behind")
			}
		})
	}
	t.Run("key in keyring but not the pinned one", func(t *testing.T) {
		m := mirror{}
		m.release(t, other, "16.0.4", "x")
		srv := httptest.NewServer(m)
		defer srv.Close()
		s := Source{DistURL: srv.URL, Keyring: other.keyring, SigningKey: tor.fpr, Client: srv.Client()}
		v, _ := version.ParseUpstream("16.0.4")
		if _, err := s.Fetch(context.Background(), v, t.TempDir(), nil); err == nil || !strings.Contains(err.Error(), "other than the Tor Browser key") {
			t.Fatalf("error = %v", err)
		}
	})
}

func TestBuiltInKeyring(t *testing.T) {
	exp, err := KeyExpiry(context.Background(), "../../trust/torbrowser.gpg")
	if err != nil || exp.IsZero() {
		t.Fatal(exp, err)
	}
	t.Log("signing key valid until", exp)
}
