// Package release creates and signs what the update server offers, using The
// Update Framework (TUF). There are three keys:
//
//   - root names the other keys. Used about once a year.
//   - release approves one browser version. Used for every release.
//   - online says "this is still the newest" every day. It sits on the server
//     and can't approve a browser version.
package release

import (
	"crypto"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/sigstore/sigstore/pkg/signature"
	"github.com/theupdateframework/go-tuf/v2/metadata"

	"purili/updates/internal/keys"
	"purili/updates/internal/payload"
	"purili/updates/internal/version"
)

const (
	RootLife      = 400 * 24 * time.Hour
	TargetsLife   = 90 * 24 * time.Hour
	TimestampLife = 7 * 24 * time.Hour

	// TestMark is a field in root files made with throwaway keys. Release
	// builds of the updater refuse a root that has it.
	TestMark = "x-purili-throwaway-keys"
)

// Custom is the signed description of one browser archive.
type Custom struct {
	Version  string `json:"version"`
	Platform string `json:"platform"`
	Upstream string `json:"tor_browser_version"`
}

// Request is what a build machine hands over for approval.
type Request struct {
	Custom
	File   string `json:"file"`
	Length int64  `json:"length"`
	SHA256 string `json:"sha256"`
}

type RootKeys struct{ Root, Release, Online []crypto.PublicKey }

// MakeRoot makes and signs the next root file in one go. Changing root keys
// needs signatures from an old and a new key; pass both in signers.
func MakeRoot(prev *metadata.Metadata[metadata.RootType], k RootKeys, signers []signature.Signer, test bool, now time.Time) (*metadata.Metadata[metadata.RootType], error) {
	root, err := NewRoot(prev, k, test, now)
	if err != nil {
		return nil, err
	}
	for _, s := range signers {
		if err := SignRoot(root, s); err != nil {
			return nil, err
		}
	}
	return root, CheckRoot(prev, root)
}

// SignRoot adds one signature. Old and new root keys can sign in turn, on
// different computers.
func SignRoot(root *metadata.Metadata[metadata.RootType], s signature.Signer) error {
	_, err := root.Sign(s)
	return err
}

// CheckRoot reports whether installed browsers that trust prev accept root.
func CheckRoot(prev, root *metadata.Metadata[metadata.RootType]) error {
	if err := root.VerifyDelegate(metadata.ROOT, root); err != nil {
		return err
	}
	if prev == nil {
		return nil
	}
	if root.Signed.Version != prev.Signed.Version+1 {
		return fmt.Errorf("root file is number %d, want %d", root.Signed.Version, prev.Signed.Version+1)
	}
	if err := prev.VerifyDelegate(metadata.ROOT, root); err != nil {
		return fmt.Errorf("the previous root key must sign too: %w", err)
	}
	return nil
}

// NewRoot makes the next root file, unsigned. Any one key of a role is enough,
// so each role can have a spare.
func NewRoot(prev *metadata.Metadata[metadata.RootType], k RootKeys, test bool, now time.Time) (*metadata.Metadata[metadata.RootType], error) {
	root := metadata.Root(now.Add(RootLife).UTC().Truncate(time.Second))
	if prev != nil {
		root.Signed.Version = prev.Signed.Version + 1
	}
	if test {
		root.Signed.UnrecognizedFields = map[string]any{TestMark: true}
	}
	seen := map[string]string{}
	for role, pubs := range map[string][]crypto.PublicKey{
		metadata.ROOT: k.Root, metadata.TARGETS: k.Release, metadata.SNAPSHOT: k.Online, metadata.TIMESTAMP: k.Online,
	} {
		if len(pubs) == 0 {
			return nil, fmt.Errorf("no key for role %s", role)
		}
		group := role
		if role == metadata.TIMESTAMP {
			group = metadata.SNAPSHOT
		}
		for _, p := range pubs {
			key, err := keys.TUFKey(p)
			if err != nil {
				return nil, err
			}
			id, err := key.ID()
			if err != nil {
				return nil, err
			}
			if g, ok := seen[id]; ok && g != group {
				return nil, errors.New("the root, release and online keys must all be different")
			}
			seen[id] = group
			if err := root.Signed.AddKey(key, role); err != nil {
				return nil, err
			}
		}
	}
	return root, nil
}

// Stage packs a built browser folder and writes request.json beside it.
func Stage(built, out string, c Custom) (*Request, error) {
	v, err := version.Parse(c.Version)
	if err != nil {
		return nil, err
	}
	c.Upstream = v.Upstream
	if err := os.MkdirAll(out, 0o755); err != nil {
		return nil, err
	}
	req := &Request{Custom: c, File: fmt.Sprintf("purili-browser-%s-%s.tar.zst", c.Platform, c.Version)}
	f, err := os.Create(filepath.Join(out, req.File))
	if err != nil {
		return nil, err
	}
	defer f.Close()
	h := sha256.New()
	if err := payload.Pack(built, payload.Info{Version: c.Version, Platform: c.Platform}, io.MultiWriter(f, h)); err != nil {
		return nil, err
	}
	fi, err := f.Stat()
	if err != nil {
		return nil, err
	}
	req.Length, req.SHA256 = fi.Size(), hex.EncodeToString(h.Sum(nil))
	return req, WriteJSON(filepath.Join(out, "request.json"), req)
}

func ReadRequest(path string) (*Request, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	r := &Request{}
	if err := json.Unmarshal(b, r); err != nil {
		return nil, err
	}
	v, err := version.Parse(r.Version)
	if err != nil {
		return nil, err
	}
	sum, err := hex.DecodeString(r.SHA256)
	if err != nil || len(sum) != sha256.Size || r.Length <= 0 || r.Upstream != v.Upstream ||
		r.File != fmt.Sprintf("purili-browser-%s-%s.tar.zst", r.Platform, r.Version) || strings.ContainsAny(r.File, "/\\") {
		return nil, fmt.Errorf("%s is inconsistent", path)
	}
	return r, nil
}

// Approve makes the signed list for the next release. reqs holds one request
// per platform, and all must be the same version. prev is
// the list now on offer, from Repo.Targets.
func Approve(root *metadata.Metadata[metadata.RootType], prev *metadata.Metadata[metadata.TargetsType], reqs []*Request, s signature.Signer, now time.Time) (*metadata.Metadata[metadata.TargetsType], error) {
	if len(reqs) == 0 {
		return nil, errors.New("nothing to approve")
	}
	t := metadata.Targets(now.Add(TargetsLife).UTC().Truncate(time.Second))
	v, err := version.Parse(reqs[0].Version)
	if err != nil {
		return nil, err
	}
	if prev != nil {
		t.Signed.Version = prev.Signed.Version + 1
		for path, f := range prev.Signed.Targets {
			_, old, err := Describe(f)
			if err != nil {
				return nil, fmt.Errorf("%s: %w", path, err)
			}
			if v.Compare(old) <= 0 {
				return nil, fmt.Errorf("%s is not newer than %s, which is already released", v, old)
			}
		}
	}
	for _, r := range reqs {
		if r.Version != reqs[0].Version {
			return nil, errors.New("all platforms must be released with the same version")
		}
		if _, dup := t.Signed.Targets[r.File]; dup {
			return nil, fmt.Errorf("%s is listed twice", r.File)
		}
		sum, err := hex.DecodeString(r.SHA256)
		if err != nil {
			return nil, err
		}
		custom, err := json.Marshal(r.Custom)
		if err != nil {
			return nil, err
		}
		raw := json.RawMessage(custom)
		t.Signed.Targets[r.File] = &metadata.TargetFiles{Length: r.Length, Hashes: metadata.Hashes{"sha256": sum}, Custom: &raw, Path: r.File}
	}
	if _, err := t.Sign(s); err != nil {
		return nil, err
	}
	return t, root.VerifyDelegate(metadata.TARGETS, t)
}

func Describe(f *metadata.TargetFiles) (Custom, version.Version, error) {
	var c Custom
	if f.Custom == nil {
		return c, version.Version{}, errors.New("no version in the signed list")
	}
	if err := json.Unmarshal(*f.Custom, &c); err != nil {
		return c, version.Version{}, err
	}
	v, err := version.Parse(c.Version)
	return c, v, err
}

func WriteJSON(path string, v any) error {
	b, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	return WriteFile(path, append(b, '\n'))
}

// WriteFile replaces a file in one step, so readers never see half of it.
func WriteFile(path string, b []byte) error {
	tmp := path + ".tmp"
	f, err := os.OpenFile(tmp, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	_, err = f.Write(b)
	if err := errors.Join(err, f.Sync(), f.Close()); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}
