// purili-release creates the trust files, approves releases and publishes them.
package main

import (
	"crypto"
	"errors"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/theupdateframework/go-tuf/v2/metadata"

	"purili/updates/internal/keys"
	"purili/updates/internal/release"
)

const usage = `usage: purili-release COMMAND [flags]

  keys      make the root, release and online keys as files
  root      make or replace the root file
  cosign    add the signature of the current root key to a new root file
  renew     extend the root file when it expires within 120 days
  stage     pack a built browser folder for approval (build machine)
  approve   sign a staged release (with the release key)
  publish   put an approved release online (server)
  refresh   repeat "this is still the newest" (server, daily)

Keys are given as file:/key.pem or cmd:/public.pem:COMMAND.
`

type list []string

func (l *list) String() string     { return fmt.Sprint(*l) }
func (l *list) Set(s string) error { *l = append(*l, s); return nil }

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "purili-release:", err)
		os.Exit(1)
	}
}

func run() error {
	if len(os.Args) < 2 {
		fmt.Fprint(os.Stderr, usage)
		os.Exit(2)
	}
	fs := flag.NewFlagSet(os.Args[1], flag.ExitOnError)
	args := os.Args[2:]
	switch os.Args[1] {
	case "root":
		return makeRoot(fs, args)
	case "cosign":
		return cosign(fs, args)
	case "renew":
		return renew(fs, args)
	case "stage":
		return stage(fs, args)
	case "approve":
		return approve(fs, args)
	case "publish":
		return publish(fs, args)
	case "refresh":
		repo := fs.String("repo", "", "folder that the server offers")
		key := fs.String("online-key", "", "online key")
		fs.Parse(args)
		s, err := keys.Load(*key)
		if err != nil {
			return err
		}
		return release.Repo{Dir: *repo}.Refresh(s, time.Now())
	case "keys":
		out := fs.String("out", "", "new folder for the keys")
		fs.Parse(args)
		if err := os.Mkdir(*out, 0o700); err != nil {
			return err
		}
		for _, n := range []string{"root", "release", "online"} {
			if err := keys.Generate(filepath.Join(*out, n)); err != nil {
				return err
			}
		}
		return nil
	}
	fmt.Fprint(os.Stderr, usage)
	os.Exit(2)
	return nil
}

func publics(paths list) (out []crypto.PublicKey, err error) {
	for _, p := range paths {
		k, err := keys.LoadPublic(p)
		if err != nil {
			return nil, err
		}
		out = append(out, k)
	}
	return out, nil
}

func makeRoot(fs *flag.FlagSet, args []string) error {
	var rootPub, relPub, onPub, sign list
	fs.Var(&rootPub, "root-pub", "public root key (repeat for a spare)")
	fs.Var(&relPub, "release-pub", "public release key (repeat for a spare)")
	fs.Var(&onPub, "online-pub", "public online key")
	fs.Var(&sign, "sign", "root key to sign with (repeat when changing root keys)")
	repo := fs.String("repo", "", "folder that the server offers, when replacing the root file")
	out := fs.String("out", "root.json", "where to write the new root file")
	test := fs.Bool("throwaway", false, "mark as made with throwaway keys")
	fs.Parse(args)

	var k release.RootKeys
	var err1, err2, err3 error
	k.Root, err1 = publics(rootPub)
	k.Release, err2 = publics(relPub)
	k.Online, err3 = publics(onPub)
	if err := errors.Join(err1, err2, err3); err != nil {
		return err
	}
	var old *metadata.Metadata[metadata.RootType]
	if *repo != "" {
		var err error
		if old, err = (release.Repo{Dir: *repo}).Root(); err != nil {
			return err
		}
	}
	root, err := release.NewRoot(old, k, *test, time.Now())
	if err != nil {
		return err
	}
	for _, spec := range sign {
		s, err := keys.Load(spec)
		if err != nil {
			return err
		}
		if err := release.SignRoot(root, s); err != nil {
			return err
		}
	}
	return saveRoot(old, root, *out)
}

// saveRoot writes a root file and says whether it still needs signatures.
func saveRoot(old, root *metadata.Metadata[metadata.RootType], out string) error {
	fmt.Printf("root file %d, valid until %s\n", root.Signed.Version, root.Signed.Expires.Format(time.DateOnly))
	if err := release.CheckRoot(old, root); err != nil {
		fmt.Println("NOT COMPLETE, another signature is needed:", err)
	}
	return root.ToFile(out, true)
}

func cosign(fs *flag.FlagSet, args []string) error {
	repo := fs.String("repo", "", "folder that the server offers")
	path := fs.String("root", "", "new root file")
	sign := fs.String("sign", "", "root key to sign with")
	out := fs.String("out", "", "where to write the signed root file")
	fs.Parse(args)
	old, err := release.Repo{Dir: *repo}.Root()
	if err != nil {
		return err
	}
	root, err := (&metadata.Metadata[metadata.RootType]{}).FromFile(*path)
	if err != nil {
		return err
	}
	s, err := keys.Load(*sign)
	if err != nil {
		return err
	}
	if err := release.SignRoot(root, s); err != nil {
		return err
	}
	return saveRoot(old, root, *out)
}

func renew(fs *flag.FlagSet, args []string) error {
	repo := fs.String("repo", "", "folder that the server offers")
	sign := fs.String("sign", "", "root key")
	fs.Parse(args)
	s, err := keys.Load(*sign)
	if err != nil {
		return err
	}
	done, err := release.Repo{Dir: *repo}.Renew(s, time.Now())
	if err == nil && done {
		fmt.Println("the root file was extended")
	}
	return err
}

func stage(fs *flag.FlagSet, args []string) error {
	built := fs.String("built", "", "folder with the built browser")
	out := fs.String("out", "", "folder for the archive and request.json")
	ver := fs.String("version", "", "Purili version, such as 16.0.4-1")
	platform := fs.String("platform", "linux-x86_64", "platform")
	fs.Parse(args)
	r, err := release.Stage(*built, *out, release.Custom{Version: *ver, Platform: *platform})
	if err == nil {
		fmt.Printf("%s\n  SHA-256 %s\n", r.File, r.SHA256)
	}
	return err
}

func approve(fs *flag.FlagSet, args []string) error {
	var reqs, compare list
	fs.Var(&reqs, "request", "request.json from the build machine (repeat for each platform)")
	fs.Var(&compare, "compare", "request.json for the same release from a second machine")
	single := fs.Bool("single-build", false, "approve without a second build to compare with")
	repo := fs.String("repo", "", "folder that the server offers")
	rootPath := fs.String("root", "", "new root file, only when it is published together with this release")
	key := fs.String("release-key", "", "release key")
	out := fs.String("out", "targets.json", "where to write the signed list")
	fs.Parse(args)

	r := release.Repo{Dir: *repo}
	root, err := r.Root()
	if err != nil {
		return err
	}
	if *rootPath != "" {
		next, err := (&metadata.Metadata[metadata.RootType]{}).FromFile(*rootPath)
		if err != nil {
			return err
		}
		if err := release.CheckRoot(root, next); err != nil {
			return err
		}
		root = next
	}
	if left := time.Until(root.Signed.Expires); left < 90*24*time.Hour {
		fmt.Fprintf(os.Stderr, "WARNING: the root file expires on %s. Replace it before then, or all updates stop.\n", root.Signed.Expires.Format(time.DateOnly))
	}
	old, err := r.Targets()
	if err != nil {
		return err
	}
	second := map[string]string{}
	for _, p := range compare {
		r, err := release.ReadRequest(p)
		if err != nil {
			return err
		}
		second[r.File] = r.SHA256
	}
	var rs []*release.Request
	for _, p := range reqs {
		r, err := release.ReadRequest(p)
		if err != nil {
			return err
		}
		switch sum, ok := second[r.File]; {
		case ok && sum != r.SHA256:
			return fmt.Errorf("the two machines built different files for %s: don't release", r.File)
		case !ok && !*single:
			return fmt.Errorf("no second build of %s to compare with (--compare)", r.File)
		}
		fmt.Printf("%s\n  based on Tor Browser %s\n  SHA-256 %s\n", r.File, r.Upstream, r.SHA256)
		rs = append(rs, r)
	}
	s, err := keys.Load(*key)
	if err != nil {
		return err
	}
	t, err := release.Approve(root, old, rs, s, time.Now())
	if err != nil {
		return err
	}
	return t.ToFile(*out, true)
}

func publish(fs *flag.FlagSet, args []string) error {
	var staged list
	repo := fs.String("repo", "", "folder that the server offers")
	targets := fs.String("approved", "", "signed list from approve")
	rootPath := fs.String("root", "", "new root file to put online")
	key := fs.String("online-key", "", "online key")
	fs.Var(&staged, "staged", "folder with the staged archive (repeat for each platform)")
	fs.Parse(args)
	r := release.Repo{Dir: *repo}
	if *rootPath != "" {
		root, err := (&metadata.Metadata[metadata.RootType]{}).FromFile(*rootPath)
		if err != nil {
			return err
		}
		if err := r.AddRoot(root); err != nil {
			return err
		}
	}
	if *targets == "" {
		return nil
	}
	t, err := (&metadata.Metadata[metadata.TargetsType]{}).FromFile(*targets)
	if err != nil {
		return err
	}
	s, err := keys.Load(*key)
	if err != nil {
		return err
	}
	return r.Publish(t, staged, s, time.Now())
}
