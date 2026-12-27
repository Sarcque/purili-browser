// purili-watch looks for a new Tor Browser release, verifies it, builds Purili
// from it and stages the result for approval. A timer runs it every hour. It
// holds no signing key and can't publish anything.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"purili/updates/internal/release"
	"purili/updates/internal/upstream"
	"purili/updates/internal/version"
)

const (
	quietLimit = 45 * 24 * time.Hour // longest gap in 2026 was four weeks
	keyWarning = 45 * 24 * time.Hour
)

type state struct {
	Built      string    `json:"built"` // last version staged
	SignedAt   time.Time `json:"signed_at,omitzero"`
	LastNotice string    `json:"last_notice,omitempty"`
}

type watcher struct {
	src       upstream.Source
	work      string
	build     string
	notifyCmd string
	arch      string
	revision  int
	next      bool
	fetch     string
	st        state
}

func main() {
	w := watcher{}
	flag.StringVar(&w.work, "work", "", "folder for downloads, builds and staged releases")
	flag.StringVar(&w.src.Keyring, "keyring", "trust/torbrowser.gpg", "Tor Browser public key")
	flag.StringVar(&w.build, "build", "", "build command; called with the verified archive and an output folder")
	flag.StringVar(&w.notifyCmd, "notify", "", "command that gets notices on standard input")
	flag.StringVar(&w.arch, "arch", "linux-x86_64", "platform")
	flag.IntVar(&w.revision, "rebuild", 0, "build this Purili revision of the current Tor Browser version")
	flag.BoolVar(&w.next, "next-revision", false, "build again, to release a change in Purili itself")
	flag.StringVar(&w.fetch, "fetch", "", "only download and verify this Tor Browser version, with its geckodriver, for tests")
	flag.StringVar(&w.src.VersionURL, "version-url", upstream.DefaultVersionURL, "where the current version is announced")
	flag.StringVar(&w.src.DistURL, "dist-url", upstream.DefaultDistURL, "where releases are downloaded")
	flag.Parse()
	w.src.SigningKey = upstream.SigningKey
	w.src.Client = &http.Client{Timeout: time.Hour}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if w.work == "" || (w.build == "" && w.fetch == "") {
		fmt.Fprintln(os.Stderr, "purili-watch: --work and --build are required")
		os.Exit(2)
	}
	if w.fetch != "" {
		if err := w.fetchForTests(ctx); err != nil {
			fmt.Fprintln(os.Stderr, "purili-watch:", err)
			os.Exit(1)
		}
		return
	}
	if err := w.load(); err != nil {
		fmt.Fprintln(os.Stderr, "purili-watch:", err)
		os.Exit(1)
	}
	if err := w.run(ctx); err != nil {
		w.notify("Purili update needs attention: " + err.Error())
		fmt.Fprintln(os.Stderr, "purili-watch:", err)
		os.Exit(1)
	}
}

func (w *watcher) fetchForTests(ctx context.Context) error {
	v, err := version.ParseUpstream(w.fetch)
	if err != nil {
		return err
	}
	_, err = w.src.Fetch(ctx, v, w.work, []string{"tor-browser-" + w.arch + "-%s.tar.xz", "geckodriver-" + w.arch + "-%s.tar.xz"})
	return err
}

func (w *watcher) run(ctx context.Context) error {
	exp, err := upstream.KeyExpiry(ctx, w.src.Keyring)
	if err != nil {
		return err
	}
	if time.Until(exp) < keyWarning {
		w.notify(fmt.Sprintf("The Tor Browser signing key we hold runs out on %s. Refresh trust/torbrowser.gpg and check that the fingerprint is still %s.", exp.Format(time.DateOnly), upstream.SigningKey))
	}
	latest, err := w.src.Latest(ctx)
	if err != nil {
		return err
	}
	v := latest
	v.Revision = max(w.revision, 1)
	if w.st.Built != "" {
		built, err := version.Parse(w.st.Built)
		if err != nil {
			return err
		}
		if w.next && latest.Upstream == built.Upstream {
			v.Revision = built.Revision + 1
		}
		switch c := v.Compare(built); {
		case c < 0 && w.revision == 0 && latest.Upstream == built.Upstream:
			// We already built a later revision of this release.
		case c < 0:
			return fmt.Errorf("Tor Browser %s is announced, but we already built %s", latest, built)
		}
		if v.Compare(built) <= 0 {
			if !w.st.SignedAt.IsZero() && time.Since(w.st.SignedAt) > quietLimit {
				w.notify(fmt.Sprintf("No new Tor Browser release seen since %s. Check https://blog.torproject.org by hand.", w.st.SignedAt.Format(time.DateOnly)))
			}
			fmt.Println("up to date:", built)
			return nil
		}
	}

	fmt.Println("building", v)
	archive := "tor-browser-" + w.arch + "-%s.tar.xz"
	in := filepath.Join(w.work, "inputs", latest.Upstream)
	rel, err := w.src.Fetch(ctx, latest, in, []string{archive})
	if err != nil {
		return fmt.Errorf("Tor Browser %s: %w", latest, err)
	}
	built, err := os.MkdirTemp(w.work, "build-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(built)
	out := filepath.Join(built, "out")
	src := filepath.Join(in, strings.ReplaceAll(archive, "%s", latest.Upstream))
	cmd := exec.CommandContext(ctx, w.build, src, out)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("building %s failed: %w", v, err)
	}
	staged := filepath.Join(w.work, "staged", v.String())
	req, err := release.Stage(out, staged, release.Custom{Version: v.String(), Platform: w.arch})
	if err != nil {
		return err
	}
	w.st.Built, w.st.SignedAt = v.String(), rel.SignedAt
	if err := w.save(); err != nil {
		return err
	}
	w.notify(fmt.Sprintf("Purili %s is built and waits for approval. Tor Browser %s was signed on %s.\nSHA-256 %s\n%s",
		v, latest, rel.SignedAt.Format(time.DateOnly), req.SHA256, filepath.Join(staged, "request.json")))
	return nil
}

func (w *watcher) statePath() string { return filepath.Join(w.work, "watch.json") }

func (w *watcher) load() error {
	if err := os.MkdirAll(w.work, 0o755); err != nil {
		return err
	}
	b, err := os.ReadFile(w.statePath())
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	return json.Unmarshal(b, &w.st)
}

func (w *watcher) save() error { return release.WriteJSON(w.statePath(), w.st) }

// notify sends each notice once, not every hour.
func (w *watcher) notify(msg string) {
	if msg == w.st.LastNotice {
		return
	}
	fmt.Println(msg)
	if w.notifyCmd != "" {
		cmd := exec.Command(w.notifyCmd)
		cmd.Stdin, cmd.Stderr = strings.NewReader(msg+"\n"), os.Stderr
		if err := cmd.Run(); err != nil {
			fmt.Fprintln(os.Stderr, "purili-watch: notice not sent:", err)
			return
		}
	}
	w.st.LastNotice = msg
	if err := w.save(); err != nil {
		fmt.Fprintln(os.Stderr, "purili-watch:", err)
	}
}
