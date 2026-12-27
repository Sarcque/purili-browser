package main

import (
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"syscall"
)

const dataPath = "TorBrowser/Data/Browser"

// findBrowserDir accepts the unpacked folder or the Browser folder in it.
func findBrowserDir(p string) (string, error) {
	p, err := filepath.Abs(p)
	if err != nil {
		return "", err
	}
	for _, d := range []string{p, filepath.Join(p, "Browser"), filepath.Join(p, "tor-browser", "Browser")} {
		if exists(filepath.Join(d, "firefox")) && exists(filepath.Join(d, "TorBrowser")) {
			return d, nil
		}
	}
	return "", errors.New("no Tor Browser found in " + p)
}

// holdCurrentVersion finds the installed version once, so an update can't swap
// the files while we run, and locks it so that the updater doesn't delete it.
// The lock lasts until the launcher exits.
func holdCurrentVersion(state string) (string, error) {
	link := filepath.Join(state, "current")
	for {
		dir, err := filepath.EvalSymlinks(link)
		if err != nil {
			return "", errors.New("no browser is installed yet; use --tor-browser")
		}
		f, err := os.OpenFile(dir+".lock", os.O_CREATE|os.O_RDWR, 0o600)
		if err != nil {
			return "", err
		}
		if err := syscall.Flock(int(f.Fd()), syscall.LOCK_SH); err != nil {
			return "", err
		}
		if again, err := filepath.EvalSymlinks(link); err == nil && again == dir {
			versionLock = f
			return dir, nil
		}
		f.Close()
	}
}

var versionLock *os.File // kept open on purpose

func profileDir(o *options) string { return filepath.Join(o.stateDir, "browser-data") }

// prepareProfile makes the profile from the clean one that Tor Browser ships.
func prepareProfile(o *options) error {
	data := profileDir(o)
	if o.browserDir == "" || exists(data) {
		return nil
	}
	tmp := data + ".new"
	if err := os.RemoveAll(tmp); err != nil {
		return err
	}
	if err := copyTree(filepath.Join(o.browserDir, dataPath), tmp); err != nil {
		return err
	}
	return os.Rename(tmp, data)
}

// browserArgs mounts Tor Browser read-only, with only its profile and a
// download folder writable. Tor itself lives in the same folder and runs
// outside the wall, so a hacked browser must never be able to change it.
func browserArgs(o *options) (args, program []string, err error) {
	data := profileDir(o)
	args = []string{
		"--ro-bind", o.browserDir, inApp,
		"--bind", data, inApp + "/" + dataPath,
	}
	args = envArgs(args, map[string]string{
		"FONTCONFIG_PATH": inApp + "/fonts",
		"FONTCONFIG_FILE": "fonts.conf",
		// The files are read-only here. Updates are the launcher's job.
		"MOZ_APP_LAUNCHER": inApp + "/firefox",
	})
	program = []string{inApp + "/firefox", "--class", "Purili Browser", "--name", "Purili Browser",
		"-profile", inApp + "/" + dataPath + "/profile.default"}
	if o.url != "" {
		program = append(program, "--", o.url)
	}
	return args, program, nil
}

func copyTree(from, to string) error {
	return filepath.WalkDir(from, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(from, p)
		if err != nil {
			return err
		}
		dst := filepath.Join(to, rel)
		if d.IsDir() {
			return os.MkdirAll(dst, 0o700)
		}
		if !d.Type().IsRegular() {
			return nil
		}
		in, err := os.Open(p)
		if err != nil {
			return err
		}
		defer in.Close()
		out, err := os.OpenFile(dst, os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0o600)
		if err != nil {
			return err
		}
		if _, err := io.Copy(out, in); err != nil {
			out.Close()
			return err
		}
		return out.Close()
	})
}
