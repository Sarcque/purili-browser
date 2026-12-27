package client

import (
	"bytes"
	"context"
	"crypto"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"encoding/binary"
	"io"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	"github.com/sigstore/sigstore/pkg/signature"
	"github.com/theupdateframework/go-tuf/v2/metadata"

	"purili/updates/internal/keys"
	"purili/updates/internal/payload"
	"purili/updates/internal/release"
)

const platform = "linux-x86_64"

var onion = "http://" + strings.Repeat("a", 56) + ".onion"

type world struct {
	t                    *testing.T
	repo                 release.Repo
	root                 *metadata.Metadata[metadata.RootType]
	rootK, relK, onlineK signature.Signer
	srv                  *httptest.Server
	handler              atomic.Value // http.HandlerFunc
	now                  time.Time
	c                    *Client
}

func key(t *testing.T) signature.Signer {
	t.Helper()
	p := filepath.Join(t.TempDir(), "k")
	if err := keys.Generate(p); err != nil {
		t.Fatal(err)
	}
	s, err := keys.Load("file:" + p + ".pem")
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func pub(s signature.Signer) []crypto.PublicKey { p, _ := s.PublicKey(); return []crypto.PublicKey{p} }

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

// newWorld has 16.0.3-1 installed and 16.0.3-1 published.
func newWorld(t *testing.T) *world {
	retryPause = 0
	w := &world{t: t, repo: release.Repo{Dir: t.TempDir()}, rootK: key(t), relK: key(t), onlineK: key(t), now: time.Now()}
	var err error
	w.root, err = release.MakeRoot(nil, release.RootKeys{Root: pub(w.rootK), Release: pub(w.relK), Online: pub(w.onlineK)}, []signature.Signer{w.rootK}, true, w.now)
	must(t, err)
	must(t, w.repo.AddRoot(w.root))
	files := http.FileServer(http.Dir(w.repo.Dir))
	w.handler.Store(http.HandlerFunc(files.ServeHTTP))
	w.srv = httptest.NewServer(http.HandlerFunc(func(rw http.ResponseWriter, r *http.Request) { w.handler.Load().(http.HandlerFunc)(rw, r) }))
	t.Cleanup(w.srv.Close)
	rootBytes, err := w.root.ToBytes(false)
	must(t, err)

	home := t.TempDir()
	built := w.tree("16.0.3-1")
	var buf bytes.Buffer
	must(t, payload.Pack(built, payload.Info{Version: "16.0.3-1", Platform: platform}, &buf))
	must(t, os.MkdirAll(filepath.Join(home, "versions"), 0o755))
	must(t, payload.Unpack(&buf, filepath.Join(home, "versions", "16.0.3-1")))
	must(t, os.Symlink("versions/16.0.3-1", filepath.Join(home, "current")))
	w.c = &Client{Home: home, MetadataURL: onion + "/metadata", FilesURL: onion + "/files", Socks: fakeTor(t, w.srv.Listener.Addr().String()), Platform: platform, Root: rootBytes, AllowThrowawayKeys: true, Now: func() time.Time { return w.now }}
	w.publish("16.0.3-1")
	return w
}

func (w *world) tree(v string) string {
	d := w.t.TempDir()
	must(w.t, os.MkdirAll(filepath.Join(d, "Browser"), 0o755))
	must(w.t, os.WriteFile(filepath.Join(d, "Browser", "firefox"), []byte("browser "+v), 0o755))
	must(w.t, os.Symlink("Browser/firefox", filepath.Join(d, "start")))
	return d
}

func (w *world) stage(v string) (string, *release.Request) {
	d := w.t.TempDir()
	r, err := release.Stage(w.tree(v), d, release.Custom{Version: v, Platform: platform})
	must(w.t, err)
	return d, r
}

func (w *world) publish(v string) {
	w.t.Helper()
	d, r := w.stage(v)
	prev, err := w.repo.Targets()
	must(w.t, err)
	list, err := release.Approve(w.root, prev, []*release.Request{r}, w.relK, w.now)
	must(w.t, err)
	must(w.t, w.repo.Publish(list, []string{d}, w.onlineK, w.now))
}

func (w *world) check(want State) Status {
	w.t.Helper()
	st, err := w.c.Check(context.Background())
	if st.State != want {
		w.t.Fatalf("state = %q (%v), want %q", st.State, err, want)
	}
	if want == Offline || want == Stale || want == Refused {
		if err == nil {
			w.t.Fatal("no error reported")
		}
	}
	return st
}

func (w *world) installed(want string) {
	w.t.Helper()
	b, err := os.ReadFile(filepath.Join(w.c.Home, "current", "start"))
	must(w.t, err)
	if string(b) != "browser "+want {
		w.t.Fatalf("installed %q, want %s", b, want)
	}
}

func (w *world) copyRepo() string {
	d := w.t.TempDir()
	must(w.t, os.CopyFS(d, os.DirFS(w.repo.Dir)))
	return d
}

func (w *world) serve(dir string) {
	w.handler.Store(http.HandlerFunc(http.FileServer(http.Dir(dir)).ServeHTTP))
}

func (w *world) archive() string {
	list, err := w.repo.Targets()
	must(w.t, err)
	for n, f := range list.Signed.Targets {
		return filepath.Join(w.repo.Dir, "files", f.Hashes["sha256"].String()+"."+n)
	}
	return ""
}

func TestUpdate(t *testing.T) {
	w := newWorld(t)
	w.check(UpToDate)
	w.publish("16.0.4-1")
	if st := w.check(Ready); st.Installed != "16.0.3-1" || st.Ready != "16.0.4-1" {
		t.Fatalf("%+v", st)
	}
	w.installed("16.0.4-1")
	// Still "ready" until the browser restarts.
	w.check(Ready)
	w.c.running = ""
	w.check(UpToDate)
}

func TestRefusesOlderVersion(t *testing.T) {
	t.Run("server replays yesterday's files", func(t *testing.T) {
		w := newWorld(t)
		old := w.copyRepo()
		w.publish("16.0.4-1")
		w.check(Ready)
		w.serve(old)
		w.check(Refused)
		w.installed("16.0.4-1")
	})
	t.Run("same, after the saved trust data was lost", func(t *testing.T) {
		w := newWorld(t)
		old := w.copyRepo()
		w.publish("16.0.4-1")
		w.check(Ready)
		must(t, os.RemoveAll(filepath.Join(w.c.Home, "update")))
		w.serve(old)
		w.check(Refused)
		w.installed("16.0.4-1")
	})
	t.Run("old copy put back by hand doesn't lower the floor", func(t *testing.T) {
		w := newWorld(t)
		old := w.copyRepo()
		w.publish("16.0.5-1")
		w.check(Ready)
		must(t, os.RemoveAll(filepath.Join(w.c.Home, "update", "tuf")))
		must(t, os.RemoveAll(filepath.Join(w.c.Home, "versions", "16.0.5-1")))
		must(t, payload.Unpack(packed(t, w, "16.0.3-1"), filepath.Join(w.c.Home, "versions", "old")))
		must(t, os.Remove(filepath.Join(w.c.Home, "current")))
		must(t, os.Symlink("versions/old", filepath.Join(w.c.Home, "current")))
		w.serve(old)
		w.check(Refused)
	})
	t.Run("release key holder signs an older version by mistake", func(t *testing.T) {
		w := newWorld(t)
		_, r := w.stage("16.0.2-1")
		prev, _ := w.repo.Targets()
		if _, err := release.Approve(w.root, prev, []*release.Request{r}, w.relK, w.now); err == nil {
			t.Fatal("approved")
		}
		// Even if it were signed and put online, users refuse it.
		list, err := release.Approve(w.root, nil, []*release.Request{r}, w.relK, w.now)
		must(t, err)
		list.Signed.Version = 2
		list.ClearSignatures()
		_, err = list.Sign(w.relK)
		must(t, err)
		d, _ := w.stage("16.0.2-1")
		must(t, w.repo.Publish(list, []string{d}, w.onlineK, w.now))
		w.check(Refused)
		w.installed("16.0.3-1")
	})
}

func packed(t *testing.T, w *world, v string) io.Reader {
	var b bytes.Buffer
	must(t, payload.Pack(w.tree(v), payload.Info{Version: v, Platform: platform}, &b))
	return &b
}

func TestRefusesForgery(t *testing.T) {
	t.Run("changed archive", func(t *testing.T) {
		w := newWorld(t)
		w.publish("16.0.4-1")
		b, err := os.ReadFile(w.archive())
		must(t, err)
		b[len(b)/2] ^= 1
		must(t, os.WriteFile(w.archive(), b, 0o644))
		w.check(Refused)
		w.installed("16.0.3-1")
	})
	t.Run("online key alone can't approve a browser", func(t *testing.T) {
		w := newWorld(t)
		d, r := w.stage("16.0.4-1")
		prev, _ := w.repo.Targets()
		if _, err := release.Approve(w.root, prev, []*release.Request{r}, w.onlineK, w.now); err == nil {
			t.Fatal("approved with the online key")
		}
		// An attacker who holds the server writes the files directly.
		evil := release.Repo{Dir: w.copyRepo()}
		list := metadata.Targets(w.now.Add(time.Hour))
		good, err := release.Approve(w.root, prev, []*release.Request{r}, w.relK, w.now)
		must(t, err)
		list.Signed = good.Signed
		_, err = list.Sign(w.onlineK)
		must(t, err)
		b, _ := list.ToBytes(true)
		must(t, os.WriteFile(filepath.Join(evil.Dir, "metadata", "2.targets.json"), b, 0o644))
		_ = d
		snap, ts := metadata.Snapshot(w.now.Add(time.Hour)), metadata.Timestamp(w.now.Add(time.Hour))
		snap.Signed.Version, ts.Signed.Version = 2, 2
		snap.Signed.Meta["targets.json"], ts.Signed.Meta["snapshot.json"] = metadata.MetaFile(2), metadata.MetaFile(2)
		snap.Sign(w.onlineK)
		ts.Sign(w.onlineK)
		must(t, snap.ToFile(filepath.Join(evil.Dir, "metadata", "2.snapshot.json"), true))
		must(t, ts.ToFile(filepath.Join(evil.Dir, "metadata", "timestamp.json"), true))
		w.serve(evil.Dir)
		w.check(Refused)
		w.installed("16.0.3-1")
	})
	t.Run("whole server replaced with other keys", func(t *testing.T) {
		w, x := newWorld(t), newWorld(t)
		x.publish("16.0.4-1")
		w.serve(x.repo.Dir)
		w.check(Refused)
		w.installed("16.0.3-1")
	})
	t.Run("archive contains another version than signed", func(t *testing.T) {
		w := newWorld(t)
		d, r := w.stage("16.0.3-1")
		must(t, os.Rename(filepath.Join(d, r.File), filepath.Join(d, "purili-browser-linux-x86_64-16.0.4-1.tar.zst")))
		r.Version, r.Upstream, r.File = "16.0.4-1", "16.0.4", "purili-browser-linux-x86_64-16.0.4-1.tar.zst"
		prev, _ := w.repo.Targets()
		list, err := release.Approve(w.root, prev, []*release.Request{r}, w.relK, w.now)
		must(t, err)
		must(t, w.repo.Publish(list, []string{d}, w.onlineK, w.now))
		w.check(Refused)
		w.installed("16.0.3-1")
	})
}

func TestStaleServer(t *testing.T) {
	w := newWorld(t)
	w.check(UpToDate)
	w.now = w.now.Add(8 * 24 * time.Hour)
	w.check(Stale)
	must(t, w.repo.Refresh(w.onlineK, w.now))
	w.check(UpToDate)
}

func TestRootRenewal(t *testing.T) {
	w := newWorld(t)
	w.check(UpToDate)
	if done, err := w.repo.Renew(w.rootK, w.now); done || err != nil {
		t.Fatal("renewed too early", err)
	}
	w.now = w.now.Add(300 * 24 * time.Hour)
	if done, err := w.repo.Renew(w.rootK, w.now); !done || err != nil {
		t.Fatal("not renewed", err)
	}
	w.root, _ = w.repo.Root()
	w.now = w.now.Add(200 * 24 * time.Hour) // the first root file has expired
	w.publish("16.0.4-1")
	w.check(Ready)
}

func TestReplacedKeys(t *testing.T) {
	w := newWorld(t)
	w.check(UpToDate)
	newRoot, newRel := key(t), key(t)
	k := release.RootKeys{Root: pub(newRoot), Release: pub(newRel), Online: pub(w.onlineK)}
	if _, err := release.MakeRoot(w.root, k, []signature.Signer{newRoot}, true, w.now); err == nil {
		t.Fatal("new root accepted without the old root key")
	}
	next, err := release.MakeRoot(w.root, k, []signature.Signer{w.rootK, newRoot}, true, w.now)
	must(t, err)
	must(t, w.repo.AddRoot(next))
	oldRel := w.relK
	w.root, w.relK = next, newRel
	d, r := w.stage("16.0.4-1")
	if _, err := release.Approve(w.root, nil, []*release.Request{r}, oldRel, w.now); err == nil {
		t.Fatal("the replaced release key still works")
	}
	prev, err := w.repo.Targets()
	must(t, err)
	list, err := release.Approve(next, prev, []*release.Request{r}, newRel, w.now)
	must(t, err)
	must(t, w.repo.Publish(list, []string{d}, w.onlineK, w.now))
	w.check(Ready)
	w.installed("16.0.4-1")
}

// TestMoveToHardwareKeys replaces automatic keys with new ones when no computer
// holds both: each side adds its signature to the same root file.
func TestMoveToHardwareKeys(t *testing.T) {
	w := newWorld(t)
	w.check(UpToDate)
	first, autoRoot, autoRel := w.root, w.rootK, w.relK
	hwRoot, hwRel := key(t), key(t)
	next, err := release.NewRoot(first, release.RootKeys{Root: pub(hwRoot), Release: pub(hwRel), Online: pub(w.onlineK)}, true, w.now)
	must(t, err)
	must(t, release.SignRoot(next, hwRoot))
	if err := release.CheckRoot(first, next); err == nil {
		t.Fatal("accepted without the automatic root key")
	}
	must(t, release.SignRoot(next, autoRoot))
	must(t, release.CheckRoot(first, next))
	must(t, w.repo.AddRoot(next))
	w.root = next

	d, r := w.stage("16.0.4-2")
	prev, _ := w.repo.Targets()
	list, err := release.Approve(next, prev, []*release.Request{r}, hwRel, w.now)
	must(t, err)
	must(t, w.repo.Publish(list, []string{d}, w.onlineK, w.now))
	w.check(Ready)
	w.installed("16.0.4-2")

	// From here on the old automatic keys are worthless to a thief.
	_, r = w.stage("16.0.5-1")
	if _, err := release.Approve(next, list, []*release.Request{r}, autoRel, w.now); err == nil {
		t.Fatal("the automatic release key still works")
	}
	evil, err := release.NewRoot(next, release.RootKeys{Root: pub(autoRoot), Release: pub(autoRel), Online: pub(w.onlineK)}, true, w.now)
	must(t, err)
	must(t, release.SignRoot(evil, autoRoot))
	b, err := evil.ToBytes(false)
	must(t, err)
	must(t, os.WriteFile(filepath.Join(w.repo.Dir, "metadata", "3.root.json"), b, 0o644))
	w.check(Refused)
}

func TestThrowawayKeysRefusedInReleaseBuild(t *testing.T) {
	w := newWorld(t)
	w.c.AllowThrowawayKeys = false
	w.check(Refused)
	w.c.Root = nil
	w.check(Refused)
}

func TestOnlyThroughTor(t *testing.T) {
	w := newWorld(t)
	w.c.Socks = "unix:/nonexistent"
	w.check(Offline)
	for _, socks := range []string{"", "10.0.0.1:9050", "example.com:9050"} {
		if _, err := torClient(socks, nil); err == nil {
			t.Errorf("SOCKS address %q accepted", socks)
		}
	}
	for _, u := range []string{"https://puri.li", "http://127.0.0.1", "http://puri.li/.onion", "http://github.com/x", "https://github.com.evil.example", "https://github.com@evil.example", "https://x.github.io:444", ""} {
		if checkURL(u) == nil {
			t.Errorf("update address %q accepted", u)
		}
	}
	t.Setenv("http_proxy", w.srv.URL)
	w.check(Offline)
}

// TestGitHub serves the lists and files the way GitHub does, with a redirect
// to another host, behind a TLS certificate for those names.
func TestGitHub(t *testing.T) {
	for _, tc := range []struct {
		name, to string
		want     State
	}{
		{"GitHub's own download server", "https://release-assets.githubusercontent.com", Ready},
		{"redirect to another site", "https://evil.example", Offline},
		{"redirect without encryption", "http://release-assets.githubusercontent.com", Offline},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := newWorld(t)
			w.publish("16.0.4-1")
			srv := httptest.NewUnstartedServer(http.HandlerFunc(func(rw http.ResponseWriter, r *http.Request) {
				dir, name := filepath.Split(r.URL.Path)
				switch {
				case r.Host == "o.github.io" && dir == "/r/metadata/":
					http.ServeFile(rw, r, filepath.Join(w.repo.Dir, "metadata", name))
				case r.Host == "github.com" && dir == "/o/r/releases/download/v16.0.4-1/":
					http.Redirect(rw, r, tc.to+"/signed/"+name+"?token=1", http.StatusFound)
				case strings.HasSuffix(r.Host, ".githubusercontent.com") && dir == "/signed/":
					if r.Header.Get("Referer") != "" {
						t.Error("sent a Referer")
					}
					http.ServeFile(rw, r, filepath.Join(w.repo.Dir, "files", name))
				default:
					http.NotFound(rw, r)
				}
			}))
			cert, pool := testCert(t, "o.github.io", "github.com", "release-assets.githubusercontent.com", "evil.example")
			srv.TLS = &tls.Config{Certificates: []tls.Certificate{cert}}
			srv.StartTLS()
			defer srv.Close()
			w.c.Socks, w.c.tlsRoots = fakeTor(t, srv.Listener.Addr().String()), pool
			w.c.MetadataURL, w.c.FilesURL = "https://o.github.io/r/metadata", "https://github.com/o/r/releases/download/v{version}"
			w.check(tc.want)
			w.c.running = ""
			w.c.tlsRoots = x509.NewCertPool() // a relay with its own certificate
			w.check(Offline)
		})
	}
}

func testCert(t *testing.T, names ...string) (tls.Certificate, *x509.CertPool) {
	k, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	must(t, err)
	c := &x509.Certificate{SerialNumber: big.NewInt(1), DNSNames: names, NotAfter: time.Now().Add(time.Hour), IsCA: true, BasicConstraintsValid: true}
	der, err := x509.CreateCertificate(rand.Reader, c, c, &k.PublicKey, k)
	must(t, err)
	leaf, err := x509.ParseCertificate(der)
	must(t, err)
	pool := x509.NewCertPool()
	pool.AddCert(leaf)
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: k}, pool
}

func TestInterruptedDownload(t *testing.T) {
	w := newWorld(t)
	w.publish("16.0.4-1")
	files := http.FileServer(http.Dir(w.repo.Dir))
	var ranges atomic.Int32
	w.handler.Store(http.HandlerFunc(func(rw http.ResponseWriter, r *http.Request) {
		if !strings.HasPrefix(r.URL.Path, "/files/") {
			files.ServeHTTP(rw, r)
			return
		}
		if r.Header.Get("Range") != "" {
			ranges.Add(1)
			files.ServeHTTP(rw, r)
			return
		}
		b, _ := os.ReadFile(w.archive())
		rw.Write(b[:len(b)/2])
		rw.(http.Flusher).Flush()
		panic(http.ErrAbortHandler)
	}))
	w.check(Ready)
	w.installed("16.0.4-1")
	if ranges.Load() != 1 {
		t.Errorf("%d resumed requests, want 1", ranges.Load())
	}
}

func TestSameRequestsForEveryone(t *testing.T) {
	w := newWorld(t)
	files := http.FileServer(http.Dir(w.repo.Dir))
	w.handler.Store(http.HandlerFunc(func(rw http.ResponseWriter, r *http.Request) {
		if len(r.Header) != 1 || r.Header.Get("User-Agent") != "purili-update" || r.URL.RawQuery != "" {
			t.Errorf("request reveals more than it should: %s %v", r.URL, r.Header)
		}
		files.ServeHTTP(rw, r)
	}))
	w.check(UpToDate)
}

func TestPruneKeepsRunningCopy(t *testing.T) {
	w := newWorld(t)
	old := filepath.Join(w.c.Home, "versions", "16.0.3-1")
	f, err := os.Create(old + ".lock")
	must(t, err)
	must(t, syscall.Flock(int(f.Fd()), syscall.LOCK_SH))
	w.publish("16.0.4-1")
	w.check(Ready)
	if _, err := os.Stat(old); err != nil {
		t.Fatal("deleted a version in use")
	}
	f.Close()
	must(t, w.c.Prune())
	if _, err := os.Stat(old); err == nil {
		t.Fatal("old version kept")
	}
}

// fakeTor is a minimal SOCKS5 proxy that sends every host name to addr.
func fakeTor(t *testing.T, addr string) string {
	path := filepath.Join(t.TempDir(), "s")
	l, err := net.Listen("unix", path)
	must(t, err)
	t.Cleanup(func() { l.Close() })
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			go func() {
				defer c.Close()
				read := func(n int) []byte { b := make([]byte, n); io.ReadFull(c, b); return b }
				read(int(read(2)[1]))
				c.Write([]byte{5, 2})
				read(int(read(2)[1]))
				read(int(read(1)[0]))
				c.Write([]byte{1, 0})
				if h := read(4); h[3] != 3 { // must be a host name, not a looked-up address
					return
				}
				host := string(read(int(read(1)[0])))
				_ = binary.BigEndian.Uint16(read(2))
				if net.ParseIP(host) != nil {
					return
				}
				up, err := net.Dial("tcp", addr)
				if err != nil {
					return
				}
				defer up.Close()
				c.Write([]byte{5, 0, 0, 1, 0, 0, 0, 0, 0, 0})
				go io.Copy(up, c)
				io.Copy(c, up)
			}()
		}
	}()
	return "unix:" + path
}
