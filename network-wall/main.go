// purili-wall runs a browser in a closed network whose only way out is Tor.
//
//	host side                         | wall (own user, mount, PID and network namespaces)
//	launcher -> tor -> internet       |
//	socks.sock  <---------------------+--- browser
//	control.sock (filtered) <---------+--- browser
//
// The browser has no network card, no route and no name server. If any part of
// that can't be set up and checked, the browser is never started.
package main

import (
	"errors"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"
)

// Exit codes that other programs may rely on.
const (
	exitUsage   = 2
	exitNoWall  = 97 // the wall can't be set up or didn't pass its checks
	exitNoTor   = 98 // Tor didn't start or connect
	exitStopped = 99 // Tor stopped while the browser was open
)

type options struct {
	browserDir string
	stateDir   string
	torPath    string
	bwrapPath  string
	extraTorrc string
	downloads  string
	helpers    map[string]*string
	statusProg string
	status     *statusWindow
	torTimeout time.Duration
	check      bool
	noDialog   bool
	command    []string // --exec: run this instead of the browser
	url        string
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == insideCommand {
		insideMain(os.Args[2:]) // never returns
	}
	os.Exit(run())
}

func parseOptions() (*options, error) {
	o := &options{}
	home, _ := os.UserHomeDir()
	state := os.Getenv("XDG_DATA_HOME")
	if state == "" {
		state = filepath.Join(home, ".local", "share")
	}
	var execMode bool
	flag.StringVar(&o.browserDir, "tor-browser", "", "path of an unpacked Tor Browser (default: the installed version, \"current\" in the data folder)")
	flag.StringVar(&o.stateDir, "state", filepath.Join(state, "purili-browser"), "folder for the browser profile and Tor's data")
	flag.StringVar(&o.torPath, "tor", "", "tor program (default: the one in Tor Browser)")
	flag.StringVar(&o.bwrapPath, "bwrap", "", "bubblewrap program (default: found in PATH)")
	flag.StringVar(&o.extraTorrc, "extra-torrc", "", "file with extra Tor settings, such as bridges")
	flag.StringVar(&o.downloads, "downloads", filepath.Join(home, "Downloads", "Purili Browser"), "the one folder of yours that the browser can use")
	flag.StringVar(&o.statusProg, "status-helper", "", "program that shows how connecting goes")
	o.helpers = map[string]*string{
		"handoff":   flag.String("handoff-helper", "", "program that handles \"open this site without Tor\""),
		"downloads": flag.String("downloads-helper", "", "program that opens and cleans downloads"),
		"update":    flag.String("update-helper", "", "program that installs updates"),
	}
	flag.DurationVar(&o.torTimeout, "tor-timeout", 3*time.Minute, "how long to wait for Tor to connect")
	flag.BoolVar(&o.check, "check", false, "only check that the wall works on this computer")
	flag.BoolVar(&o.noDialog, "no-dialog", false, "print errors without opening a window")
	flag.BoolVar(&execMode, "exec", false, "run the command after -- behind the wall instead of the browser")
	flag.Usage = func() {
		fmt.Fprintf(os.Stderr, "Usage:\n  purili-wall --tor-browser DIR [address]\n  purili-wall --check\n  purili-wall --exec -- COMMAND...\n\n")
		flag.PrintDefaults()
	}
	flag.Parse()
	rest := flag.Args()
	switch {
	case o.check:
	case execMode:
		if len(rest) == 0 {
			return nil, errors.New("--exec needs a command after --")
		}
		o.command = rest
	case len(rest) > 1:
		return nil, errors.New("give at most one address")
	case len(rest) == 1:
		if rest[0] == "" || rest[0][0] == '-' {
			return nil, errors.New("the address can't start with a dash")
		}
		o.url = rest[0]
	}
	if o.browserDir == "" && !o.check && !execMode {
		dir, err := holdCurrentVersion(o.stateDir)
		if err != nil {
			return nil, err
		}
		o.browserDir = dir
	}
	if o.browserDir != "" {
		dir, err := findBrowserDir(o.browserDir)
		if err != nil {
			return nil, err
		}
		o.browserDir = dir
	}
	for _, p := range []*string{&o.stateDir, &o.downloads} {
		abs, err := filepath.Abs(*p)
		if err != nil {
			return nil, err
		}
		*p = abs
	}
	return o, nil
}

func run() int {
	o, err := parseOptions()
	if err != nil {
		fmt.Fprintln(os.Stderr, "purili-wall:", err)
		return exitUsage
	}
	if os.Geteuid() == 0 {
		refuse(o, "Purili Browser must not be started as the administrator (root).", "Start it from your normal account.")
		return exitNoWall
	}
	if !o.check && o.command == nil {
		useProgramsBeside(o)
		o.status = startStatusWindow(o.statusProg)
	}
	// Anything the parent process left open, such as a socket on the normal
	// network, must not reach the browser.
	if err := closeInheritedOnExec(); err != nil {
		refuse(o, wallTitle, err.Error())
		return exitNoWall
	}
	if err := findBwrap(o); err != nil {
		refuse(o, wallTitle, explainWallFailure(o, err.Error()))
		return exitNoWall
	}

	rt, err := newRuntime()
	if err != nil {
		refuse(o, wallTitle, err.Error())
		return exitNoWall
	}
	defer os.RemoveAll(rt.root)

	// Test the wall before Tor starts, so a computer that can't have one says
	// so at once and makes no connection at all.
	if out, err := checkWall(o, rt); err != nil {
		refuse(o, wallTitle, explainWallFailure(o, out))
		return exitNoWall
	}
	if o.check {
		fmt.Println("The network wall works on this computer.")
		return 0
	}

	if err := os.MkdirAll(o.stateDir, 0o700); err != nil {
		refuse(o, "Purili Browser can't use its data folder.", err.Error())
		return exitUsage
	}
	unlock, err := lockState(o.stateDir)
	if err != nil {
		refuse(o, "Purili Browser is already open.", err.Error())
		return exitUsage
	}
	defer unlock()

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)

	t, err := startTor(o, rt)
	if err != nil {
		refuse(o, "Tor could not start.", err.Error())
		return exitNoTor
	}
	defer t.stop()
	if err := t.waitConnected(o.torTimeout, stop, o.status); err == errCancelled {
		return 0
	} else if err != nil {
		refuse(o, "Could not connect to Tor.", err.Error())
		return exitNoTor
	}
	filter, err := startControlFilter(rt)
	if err != nil {
		refuse(o, "Tor could not start.", err.Error())
		return exitNoTor
	}
	defer filter.Close()

	if err := prepareProfile(o); err != nil {
		refuse(o, "Purili Browser can't make its profile.", err.Error())
		return exitUsage
	}
	if err := os.MkdirAll(o.downloads, 0o700); err != nil {
		refuse(o, "Purili Browser can't use its downloads folder.", err.Error())
		return exitUsage
	}
	defer startHelpers(o, rt)()

	cmd, err := wallCommand(o, rt, false)
	if err != nil {
		refuse(o, wallTitle, err.Error())
		return exitNoWall
	}
	if err := cmd.Start(); err != nil {
		refuse(o, wallTitle, explainWallFailure(o, err.Error()))
		return exitNoWall
	}
	o.status.show(status{State: "connected"})
	o.status = nil
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()

	select {
	case err := <-done:
		var ee *exec.ExitError
		if errors.As(err, &ee) {
			if ee.ExitCode() == exitNoWall {
				refuse(o, wallTitle, explainWallFailure(o, "the last check before starting the browser failed"))
			}
			return ee.ExitCode()
		}
		if err != nil {
			fmt.Fprintln(os.Stderr, "purili-wall:", err)
			return 1
		}
		return 0
	case <-stop:
		cmd.Process.Kill()
		<-done
		return 0
	case <-t.exited:
		// Fail closed: without Tor the browser has no way out anyway.
		cmd.Process.Kill()
		<-done
		refuse(o, "Tor stopped, so Purili Browser was closed.", "Nothing was sent outside Tor. Open Purili Browser again to reconnect.")
		return exitStopped
	}
}
