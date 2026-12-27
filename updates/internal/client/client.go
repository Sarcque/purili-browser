// Package client keeps an installed Purili Browser up to date. It runs outside
// the browser's sandbox, so a hacked browser can neither change the installed
// files nor stop a fix from arriving.
package client

import (
	"context"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/theupdateframework/go-tuf/v2/metadata"
	"github.com/theupdateframework/go-tuf/v2/metadata/config"
	"github.com/theupdateframework/go-tuf/v2/metadata/updater"

	"purili/updates/internal/payload"
	"purili/updates/internal/release"
	"purili/updates/internal/version"
)

type State string

const (
	UpToDate State = "up_to_date"
	Ready    State = "ready"        // installed, used at the next start
	Offline  State = "cannot_check" // server not reached
	Stale    State = "stale"        // the server's "still the newest" note has run out
	Refused  State = "refused"      // signature, age or content is wrong
)

// Status is what the browser window may show. It holds nothing private.
type Status struct {
	State         State     `json:"state"`
	Installed     string    `json:"installed"`
	Ready         string    `json:"ready,omitempty"`
	CheckedAt     time.Time `json:"checked_at"`
	LastConfirmed time.Time `json:"last_confirmed,omitzero"` // last time the server proved what is newest
	Detail        string    `json:"detail,omitempty"`
}

type Client struct {
	Home string // holds versions/, current and update/
	// MetadataURL is the folder with the signed lists. FilesURL is the folder
	// with the archives; "{version}" in it stands for the Purili version.
	MetadataURL string
	FilesURL    string
	Socks       string
	Platform    string
	Root        []byte
	// AllowThrowawayKeys is only set in prototype builds and tests.
	AllowThrowawayKeys bool
	// Now and tlsRoots are only set in tests.
	Now      func() time.Time
	tlsRoots *x509.CertPool

	running string // version in use when this process started
}

type refused struct{ err error }

func (e *refused) Error() string { return e.err.Error() }
func (e *refused) Unwrap() error { return e.err }

type saved struct {
	// Highest is the newest version ever seen in a valid signed list. It stays
	// even if the installed copy is replaced by hand.
	Highest       string    `json:"highest"`
	LastConfirmed time.Time `json:"last_confirmed,omitzero"`
}

func (c *Client) path(p ...string) string { return filepath.Join(append([]string{c.Home}, p...)...) }

// Check looks for an update once and installs it beside the running copy.
func (c *Client) Check(ctx context.Context) (Status, error) {
	if c.Now == nil {
		c.Now = time.Now
	}
	for _, d := range []string{"versions", "update/tuf", "update/public"} {
		if err := os.MkdirAll(c.path(d), 0o755); err != nil {
			return Status{}, err
		}
	}
	lock, err := tryLock(c.path("update", "lock"))
	if err != nil {
		return Status{}, fmt.Errorf("another update check is running: %w", err)
	}
	defer lock.Close()

	sv, err := c.loadSaved()
	if err != nil {
		return Status{}, err
	}
	st := Status{CheckedAt: c.Now().UTC().Truncate(time.Second)}
	info, installed, err := payload.ReadInfo(c.path("current"))
	if err != nil {
		return st, fmt.Errorf("installed copy: %w", err)
	}
	if info.Platform != c.Platform {
		return st, fmt.Errorf("installed copy is for %s, not %s", info.Platform, c.Platform)
	}
	if c.running == "" {
		c.running = installed.String()
	}
	st.Installed = c.running

	next, err := c.update(ctx, installed, &sv)
	var exp *metadata.ErrExpiredMetadata
	var off *unreachable
	var web *metadata.ErrDownloadHTTP
	var bad *refused
	switch {
	case err == nil && next == nil && installed.String() == c.running:
		st.State = UpToDate
	case err == nil && next == nil:
		st.State, st.Ready = Ready, installed.String()
	case err == nil:
		st.State, st.Ready = Ready, next.String()
	case errors.As(err, &bad):
		st.State, st.Detail = Refused, err.Error()
	case errors.As(err, &exp):
		st.State, st.Detail = Stale, err.Error()
	case errors.As(err, &off), errors.As(err, &web), ctx.Err() != nil:
		st.State, st.Detail = Offline, err.Error()
	case isTUF(err):
		st.State, st.Detail = Refused, err.Error()
	default:
		// A local fault, such as a full disk.
		st.State, st.Detail = Offline, err.Error()
	}
	st.LastConfirmed = sv.LastConfirmed
	return st, errors.Join(err, c.writeStatus(st))
}

func isTUF(err error) bool {
	var a *metadata.ErrRepository
	var b *metadata.ErrUnsignedMetadata
	var d *metadata.ErrBadVersionNumber
	var e *metadata.ErrLengthOrHashMismatch
	var f *metadata.ErrDownloadLengthMismatch
	var g *metadata.ErrDeserialization
	var h *metadata.ErrValue
	var i *metadata.ErrType
	var j *metadata.ErrEqualVersionNumber
	return errors.As(err, &a) || errors.As(err, &b) || errors.As(err, &d) || errors.As(err, &e) ||
		errors.As(err, &f) || errors.As(err, &g) || errors.As(err, &h) || errors.As(err, &i) || errors.As(err, &j)
}

// checkRoot refuses a build without a real key, or with throwaway test keys.
func (c *Client) checkRoot(b []byte) error {
	if len(strings.TrimSpace(string(b))) == 0 {
		return &refused{errors.New("this build has no Purili release key, so it can't update")}
	}
	root, err := (&metadata.Metadata[metadata.RootType]{}).FromBytes(b)
	if err != nil {
		return &refused{err}
	}
	if _, test := root.Signed.UnrecognizedFields[release.TestMark]; test && !c.AllowThrowawayKeys {
		return &refused{errors.New("signed with throwaway test keys")}
	}
	return nil
}

func (c *Client) update(ctx context.Context, installed version.Version, sv *saved) (*version.Version, error) {
	if err := c.checkRoot(c.Root); err != nil {
		return nil, err
	}
	for _, u := range []string{c.MetadataURL, c.FilesURL} {
		if err := checkURL(u); err != nil {
			return nil, err
		}
	}
	hc, err := torClient(c.Socks, c.tlsRoots)
	if err != nil {
		return nil, err
	}
	defer hc.CloseIdleConnections()
	f := &fetcher{ctx: ctx, client: hc}

	cfg, err := config.New(c.MetadataURL, c.Root)
	if err != nil {
		return nil, err
	}
	cfg.LocalMetadataDir = c.path("update", "tuf")
	cfg.LocalTargetsDir = c.path("update", "tuf")
	cfg.Fetcher = f
	up, err := updater.New(cfg)
	if err != nil {
		return nil, err
	}
	up.UnsafeSetRefTime(c.Now())
	// Checks root changes, signatures, version numbers and expiry dates.
	if err := up.Refresh(); err != nil {
		return nil, err
	}
	name, target, newest, err := c.pick(up.GetTopLevelTargets())
	if err != nil {
		return nil, err
	}
	// The floor holds even if TUF's own saved files are lost.
	floor := installed
	if sv.Highest != "" {
		h, err := version.Parse(sv.Highest)
		if err != nil {
			return nil, err
		}
		if h.Compare(floor) > 0 {
			floor = h
		}
	}
	if newest.Compare(floor) < 0 {
		return nil, &refused{fmt.Errorf("the server offers %s, which is older than %s", newest, floor)}
	}
	sv.Highest, sv.LastConfirmed = newest.String(), c.Now().UTC().Truncate(time.Second)
	if err := release.WriteJSON(c.path("update", "state.json"), sv); err != nil {
		return nil, err
	}
	if newest.Compare(installed) == 0 {
		return nil, nil
	}
	if err := c.install(f, name, target, newest); err != nil {
		return nil, err
	}
	return &newest, nil
}

// pick finds the newest archive for this platform in the signed list.
func (c *Client) pick(all map[string]*metadata.TargetFiles) (name string, target *metadata.TargetFiles, newest version.Version, err error) {
	for n, t := range all {
		d, v, err := release.Describe(t)
		if err != nil {
			return "", nil, newest, &refused{fmt.Errorf("%s: %w", n, err)}
		}
		if d.Platform != c.Platform || (target != nil && v.Compare(newest) <= 0) {
			continue
		}
		if n != filepath.Base(n) {
			return "", nil, newest, &refused{fmt.Errorf("unsafe name %q", n)}
		}
		name, target, newest = n, t, v
	}
	if target == nil {
		return "", nil, newest, &refused{fmt.Errorf("nothing is offered for %s", c.Platform)}
	}
	return name, target, newest, nil
}

func (c *Client) install(f *fetcher, name string, t *metadata.TargetFiles, v version.Version) error {
	final := c.path("versions", v.String())
	// A finished copy may exist if the last run stopped before the switch.
	if _, have, err := payload.ReadInfo(final); err != nil || have.Compare(v) != 0 {
		sum := t.Hashes["sha256"]
		part := c.path("update", "download-"+sum.String())
		c.dropOtherDownloads(part)
		if err := f.download(strings.ReplaceAll(c.FilesURL, "{version}", v.String())+"/"+sum.String()+"."+name, part, t.Length, sum); err != nil {
			return err
		}
		tmp := c.path("versions", ".new")
		if err := os.RemoveAll(tmp); err != nil {
			return err
		}
		defer os.RemoveAll(tmp)
		in, err := os.Open(part)
		if err != nil {
			return err
		}
		err = payload.Unpack(in, tmp)
		in.Close()
		if err != nil {
			return err
		}
		info, got, err := payload.ReadInfo(tmp)
		if err != nil || got.Compare(v) != 0 || info.Platform != c.Platform {
			os.Remove(part)
			return &refused{fmt.Errorf("the archive isn't %s for %s, although the signed list says so", v, c.Platform)}
		}
		syscall.Sync()
		if err := os.RemoveAll(final); err != nil {
			return err
		}
		if err := os.Rename(tmp, final); err != nil {
			return err
		}
		os.Remove(part)
	}
	if err := c.activate(v); err != nil {
		return err
	}
	c.prune(v)
	return nil
}

// activate points "current" at a version in one step.
func (c *Client) activate(v version.Version) error {
	tmp := c.path(".current.new")
	if err := os.Remove(tmp); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	if err := os.Symlink(filepath.Join("versions", v.String()), tmp); err != nil {
		return err
	}
	if err := os.Rename(tmp, c.path("current")); err != nil {
		return err
	}
	d, err := os.Open(c.Home)
	if err != nil {
		return err
	}
	defer d.Close()
	return d.Sync()
}

// prune deletes old versions that no running browser holds a lock on.
func (c *Client) prune(keep version.Version) {
	list, err := os.ReadDir(c.path("versions"))
	if err != nil {
		return
	}
	for _, e := range list {
		v, err := version.Parse(e.Name())
		if err != nil || !e.IsDir() || v.Compare(keep) == 0 {
			continue
		}
		dir := c.path("versions", e.Name())
		if l, err := tryLock(dir + ".lock"); err == nil {
			// The lock file stays: deleting it could split a lock in two.
			os.RemoveAll(dir)
			l.Close()
		}
	}
}

// Prune removes versions left over from earlier updates.
func (c *Client) Prune() error {
	_, v, err := payload.ReadInfo(c.path("current"))
	if err != nil {
		return err
	}
	c.prune(v)
	return nil
}

func (c *Client) dropOtherDownloads(keep string) {
	old, _ := filepath.Glob(c.path("update", "download-*"))
	for _, p := range old {
		if p != keep {
			os.Remove(p)
		}
	}
}

func (c *Client) loadSaved() (saved, error) {
	var s saved
	b, err := os.ReadFile(c.path("update", "state.json"))
	if errors.Is(err, fs.ErrNotExist) {
		return s, nil
	}
	if err != nil {
		return s, err
	}
	return s, json.Unmarshal(b, &s)
}

func (c *Client) writeStatus(s Status) error {
	return release.WriteJSON(c.path("update", "public", "status.json"), s)
}

func tryLock(path string) (*os.File, error) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, err
	}
	return f, nil
}
