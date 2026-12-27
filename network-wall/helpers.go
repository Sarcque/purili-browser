package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// programsBeside are the helpers that travel with a Purili build, in the folder
// that holds this launcher.
var programsBeside = map[string]string{
	"update":    "purili-update",
	"handoff":   "handoff/purili_handoff.py",
	"downloads": "downloads/outside/purili_downloads.py",
}

const statusBeside = "connect-window/purili_connect.py"

// useProgramsBeside fills in every helper that wasn't named on the command line.
func useProgramsBeside(o *options) {
	self, err := os.Executable()
	if err != nil {
		return
	}
	fill := func(prog *string, name string) {
		if p := filepath.Join(filepath.Dir(self), name); *prog == "" && exists(p) {
			*prog = p
		}
	}
	for name, p := range programsBeside {
		fill(o.helpers[name], p)
	}
	fill(&o.statusProg, statusBeside)
}

func socketVariable(name string) string { return "PURILI_" + strings.ToUpper(name) + "_SOCKET" }

// startHelpers runs the Tor-off, downloads and update programs outside the
// wall. A helper that doesn't start only costs its own feature: its socket
// simply isn't there. The returned function stops them.
func startHelpers(o *options, rt *runtime) func() {
	var stops []func()
	var hidden []string
	for _, p := range []string{filepath.Join(o.stateDir, "browser-data"), filepath.Join(o.stateDir, "tor-data"), rt.root} {
		if exists(p) {
			hidden = append(hidden, p)
		}
	}
	for name, prog := range o.helpers {
		if *prog == "" {
			continue
		}
		cmd := exec.Command(*prog)
		cmd.Env = append(os.Environ(),
			"PYTHONDONTWRITEBYTECODE=1", // the installed copy stays as it was signed
			"PURILI_STATE_DIR="+o.stateDir,
			"PURILI_DOWNLOADS_DIR="+o.downloads,
			// For the browser without Tor, which must not see the Tor side.
			"PURILI_BROWSER="+o.browserDir,
			"PURILI_HIDE="+strings.Join(hidden, ":"))
		sock := ""
		if name == "update" {
			cmd.Args = append(cmd.Args, "run", "--socks", "unix:"+rt.updateSocks())
		} else {
			dir := filepath.Join(rt.root, name)
			if err := os.Mkdir(dir, 0o700); err != nil {
				fmt.Fprintln(os.Stderr, "purili-wall:", err)
				continue
			}
			sock = filepath.Join(dir, "s")
			cmd.Env = append(cmd.Env, socketVariable(name)+"="+sock)
		}
		cmd.Stdout, cmd.Stderr = os.Stderr, os.Stderr
		cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
		if err := cmd.Start(); err != nil {
			fmt.Fprintf(os.Stderr, "purili-wall: the %s helper did not start: %v\n", name, err)
			continue
		}
		exited := make(chan struct{})
		go func() { cmd.Wait(); close(exited) }()
		stops = append(stops, func() {
			cmd.Process.Signal(syscall.SIGTERM)
			select {
			case <-exited:
			case <-time.After(3 * time.Second):
			}
		})
		if sock != "" {
			if waitForSocket(sock, exited) {
				rt.helpers[name] = sock
			} else {
				fmt.Fprintf(os.Stderr, "purili-wall: the %s helper is not answering, so its feature is off\n", name)
			}
		}
	}
	return func() {
		for _, s := range stops {
			s()
		}
	}
}

func waitForSocket(p string, exited <-chan struct{}) bool {
	for deadline := time.Now().Add(5 * time.Second); time.Now().Before(deadline); {
		if st, err := os.Lstat(p); err == nil && st.Mode()&os.ModeSocket != 0 {
			return true
		}
		select {
		case <-exited:
			return false
		case <-time.After(50 * time.Millisecond):
		}
	}
	return false
}
