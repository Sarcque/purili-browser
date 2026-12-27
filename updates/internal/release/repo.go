package release

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"time"

	"github.com/sigstore/sigstore/pkg/signature"
	"github.com/theupdateframework/go-tuf/v2/metadata"
)

// Repo is the folder that the onion service serves:
//
//	metadata/  N.root.json, N.targets.json, N.snapshot.json, timestamp.json
//	files/     <sha256>.<archive name>
type Repo struct{ Dir string }

func (r Repo) meta(name string) string { return filepath.Join(r.Dir, "metadata", name) }

// Root returns the newest root file.
func (r Repo) Root() (*metadata.Metadata[metadata.RootType], error) {
	all, err := r.roots()
	if err != nil {
		return nil, err
	}
	return all[len(all)-1], nil
}

func (r Repo) roots() (all []*metadata.Metadata[metadata.RootType], err error) {
	for n := 1; ; n++ {
		b, err := os.ReadFile(r.meta(fmt.Sprintf("%d.root.json", n)))
		if errors.Is(err, fs.ErrNotExist) && len(all) > 0 {
			return all, nil
		}
		if err != nil {
			return nil, err
		}
		root, err := (&metadata.Metadata[metadata.RootType]{}).FromBytes(b)
		if err != nil {
			return nil, err
		}
		all = append(all, root)
	}
}

// Renew extends the newest root file, with the same keys, when it expires
// within 120 days.
func (r Repo) Renew(s signature.Signer, now time.Time) (bool, error) {
	root, err := r.Root()
	if err != nil || root.Signed.Expires.Sub(now) > 120*24*time.Hour {
		return false, err
	}
	root.Signed.Version++
	root.Signed.Expires = now.Add(RootLife).UTC().Truncate(time.Second)
	root.ClearSignatures()
	if err := SignRoot(root, s); err != nil {
		return false, err
	}
	return true, r.AddRoot(root)
}

// AddRoot publishes a root file made by MakeRoot.
func (r Repo) AddRoot(root *metadata.Metadata[metadata.RootType]) error {
	for _, d := range []string{"metadata", "files"} {
		if err := os.MkdirAll(filepath.Join(r.Dir, d), 0o755); err != nil {
			return err
		}
	}
	cur, err := r.Root()
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	if cur == nil && root.Signed.Version != 1 {
		return errors.New("the first root file must be number 1")
	}
	if err := CheckRoot(cur, root); err != nil {
		return err
	}
	b, err := root.ToBytes(true)
	if err != nil {
		return err
	}
	return WriteFile(r.meta(fmt.Sprintf("%d.root.json", root.Signed.Version)), b)
}

func (r Repo) timestamp() (*metadata.Metadata[metadata.TimestampType], error) {
	b, err := os.ReadFile(r.meta("timestamp.json"))
	if err != nil {
		return nil, err
	}
	return (&metadata.Metadata[metadata.TimestampType]{}).FromBytes(b)
}

func (r Repo) snapshot() (*metadata.Metadata[metadata.SnapshotType], error) {
	ts, err := r.timestamp()
	if err != nil {
		return nil, err
	}
	b, err := os.ReadFile(r.meta(fmt.Sprintf("%d.snapshot.json", ts.Signed.Meta["snapshot.json"].Version)))
	if err != nil {
		return nil, err
	}
	return (&metadata.Metadata[metadata.SnapshotType]{}).FromBytes(b)
}

// Targets returns the signed list now on offer, or nil before the first release.
// After a change of release key it is still signed with the old one, so any root
// file in the chain may vouch for it.
func (r Repo) Targets() (*metadata.Metadata[metadata.TargetsType], error) {
	snap, err := r.snapshot()
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	b, err := os.ReadFile(r.meta(fmt.Sprintf("%d.targets.json", snap.Signed.Meta["targets.json"].Version)))
	if err != nil {
		return nil, err
	}
	t, err := (&metadata.Metadata[metadata.TargetsType]{}).FromBytes(b)
	if err != nil {
		return nil, err
	}
	all, err := r.roots()
	if err != nil {
		return nil, err
	}
	for _, root := range all {
		if err = root.VerifyDelegate(metadata.TARGETS, t); err == nil {
			return t, nil
		}
	}
	return nil, fmt.Errorf("the list on offer: %w", err)
}

// Publish puts an approved release online. Archives come from the staged
// folders and are checked against the signed list before anything changes.
// timestamp.json is written last, so users switch over in one step.
func (r Repo) Publish(t *metadata.Metadata[metadata.TargetsType], staged []string, online signature.Signer, now time.Time) error {
	root, err := r.Root()
	if err != nil {
		return err
	}
	if err := root.VerifyDelegate(metadata.TARGETS, t); err != nil {
		return err
	}
	prev, err := r.Targets()
	if err != nil {
		return err
	}
	want := int64(1)
	if prev != nil {
		want = prev.Signed.Version + 1
	}
	if t.Signed.Version != want {
		return fmt.Errorf("signed list is number %d, want %d", t.Signed.Version, want)
	}
	if err := os.MkdirAll(filepath.Join(r.Dir, "files"), 0o755); err != nil {
		return err
	}
	for name, f := range t.Signed.Targets {
		if name != filepath.Base(name) {
			return fmt.Errorf("unsafe name %q", name)
		}
		sum := hex.EncodeToString(f.Hashes["sha256"])
		dest := filepath.Join(r.Dir, "files", sum+"."+name)
		if err := copyChecked(name, staged, dest, sum, f.Length); err != nil {
			return err
		}
	}
	b, err := t.ToBytes(true)
	if err != nil {
		return err
	}
	if err := WriteFile(r.meta(fmt.Sprintf("%d.targets.json", want)), b); err != nil {
		return err
	}
	return r.sign(want, online, now)
}

// Refresh repeats "this is still the newest". Run it daily.
func (r Repo) Refresh(online signature.Signer, now time.Time) error {
	t, err := r.Targets()
	if err != nil {
		return err
	}
	if t == nil {
		return errors.New("nothing is published yet")
	}
	return r.sign(t.Signed.Version, online, now)
}

func (r Repo) sign(targets int64, online signature.Signer, now time.Time) error {
	root, err := r.Root()
	if err != nil {
		return err
	}
	expires := now.Add(TimestampLife).UTC().Truncate(time.Second)
	snap, ts := metadata.Snapshot(expires), metadata.Timestamp(expires)
	if old, err := r.snapshot(); err == nil {
		oldTS, err := r.timestamp()
		if err != nil {
			return err
		}
		snap.Signed.Version, ts.Signed.Version = old.Signed.Version+1, oldTS.Signed.Version+1
	} else if !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	snap.Signed.Meta["targets.json"] = metadata.MetaFile(targets)
	if _, err := snap.Sign(online); err != nil {
		return err
	}
	if err := root.VerifyDelegate(metadata.SNAPSHOT, snap); err != nil {
		return err
	}
	ts.Signed.Meta["snapshot.json"] = metadata.MetaFile(snap.Signed.Version)
	if _, err := ts.Sign(online); err != nil {
		return err
	}
	if err := root.VerifyDelegate(metadata.TIMESTAMP, ts); err != nil {
		return err
	}
	sb, err := snap.ToBytes(true)
	if err != nil {
		return err
	}
	tb, err := ts.ToBytes(true)
	if err != nil {
		return err
	}
	if err := WriteFile(r.meta(fmt.Sprintf("%d.snapshot.json", snap.Signed.Version)), sb); err != nil {
		return err
	}
	return WriteFile(r.meta("timestamp.json"), tb)
}

func copyChecked(name string, dirs []string, dest, sum string, length int64) error {
	for _, d := range dirs {
		in, err := os.Open(filepath.Join(d, name))
		if errors.Is(err, fs.ErrNotExist) {
			continue
		}
		if err != nil {
			return err
		}
		defer in.Close()
		out, err := os.Create(dest + ".tmp")
		if err != nil {
			return err
		}
		defer os.Remove(dest + ".tmp")
		h := sha256.New()
		n, err := io.Copy(io.MultiWriter(out, h), in)
		if err := errors.Join(err, out.Sync(), out.Close()); err != nil {
			return err
		}
		if n != length || hex.EncodeToString(h.Sum(nil)) != sum {
			return fmt.Errorf("%s isn't the archive that was approved", name)
		}
		return os.Rename(dest+".tmp", dest)
	}
	return fmt.Errorf("%s not found in the staged folders", name)
}
