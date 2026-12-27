package main

import (
	"bufio"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
)

type torProcess struct {
	cmd    *exec.Cmd
	rt     *runtime
	exited chan struct{}
}

func (rt *runtime) torControl() string  { return filepath.Join(rt.private, "control.sock") }
func (rt *runtime) updateSocks() string { return filepath.Join(rt.private, "update-socks.sock") }
func (rt *runtime) torCookie() string   { return filepath.Join(rt.private, "cookie") }

// startTor runs Tor outside the wall. It listens on no network port at all.
func startTor(o *options, rt *runtime) (*torProcess, error) {
	tor := o.torPath
	bundled := filepath.Join(o.browserDir, "TorBrowser", "Tor", "tor")
	if tor == "" && o.browserDir != "" && exists(bundled) {
		tor = bundled
	}
	if tor == "" {
		p, err := exec.LookPath("tor")
		if err != nil {
			return nil, errors.New("No tor program was found.")
		}
		tor = p
	}
	data := filepath.Join(o.stateDir, "tor-data")
	if err := os.MkdirAll(data, 0o700); err != nil {
		return nil, err
	}
	q := func(s string) string { return `"` + strings.NewReplacer(`\`, `\\`, `"`, `\"`).Replace(s) + `"` }
	conf := []string{
		"DataDirectory " + q(data),
		"SocksPort " + "unix:" + q(filepath.Join(rt.shared, "socks.sock")) + " ExtendedErrors IPv6Traffic PreferIPv6 KeepAliveIsolateSOCKSAuth",
		// A door of its own for the updater, so its traffic never shares a route
		// with browsing. It is not visible inside the wall.
		"SocksPort " + "unix:" + q(rt.updateSocks()) + " IsolateDestAddr",
		"ControlPort " + "unix:" + q(rt.torControl()),
		"CookieAuthentication 1",
		"CookieAuthFile " + q(rt.torCookie()),
		fmt.Sprintf("__OwningControllerProcess %d", os.Getpid()),
		"ClientOnly 1", "AvoidDiskWrites 1", "SafeLogging 1", "DormantCanceledByStartup 1",
		"Log notice stdout",
	}
	if o.browserDir != "" {
		// Used for the country names in the route panel. The place differs by version.
		for opt, name := range map[string]string{"GeoIPFile": "geoip", "GeoIPv6File": "geoip6"} {
			for _, dir := range []string{"TorBrowser/Tor", "TorBrowser/Data/Tor"} {
				if p := filepath.Join(o.browserDir, dir, name); exists(p) {
					conf = append(conf, opt+" "+q(p))
					break
				}
			}
		}
	}
	workDir := data
	if tor == bundled {
		// The programs that make bridges work. Their paths are relative to here.
		workDir = o.browserDir
		defaults, _ := os.ReadFile(bundled + "rc-defaults")
		for _, line := range strings.Split(string(defaults), "\n") {
			if strings.HasPrefix(line, "ClientTransportPlugin ") {
				conf = append(conf, line)
			}
		}
	}
	if o.extraTorrc != "" {
		extra, err := os.ReadFile(o.extraTorrc)
		if err != nil {
			return nil, err
		}
		conf = append(conf, string(extra))
	}
	torrc := filepath.Join(rt.private, "torrc")
	if err := os.WriteFile(torrc, []byte(strings.Join(conf, "\n")+"\n"), 0o600); err != nil {
		return nil, err
	}
	cmd := exec.Command(tor, "--defaults-torrc", os.DevNull, "-f", torrc)
	cmd.Dir = workDir
	cmd.Env = []string{"HOME=" + data, "PATH=/usr/bin:/bin"}
	if tor == bundled {
		cmd.Env = append(cmd.Env, "LD_LIBRARY_PATH="+filepath.Dir(bundled))
	}
	log, err := os.OpenFile(filepath.Join(o.stateDir, "tor.log"), os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o600)
	if err != nil {
		return nil, err
	}
	defer log.Close()
	cmd.Stdout, cmd.Stderr = log, log
	// Its own process group, so Ctrl+C reaches the launcher first.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	t := &torProcess{cmd: cmd, rt: rt, exited: make(chan struct{})}
	go func() { cmd.Wait(); close(t.exited) }()
	return t, nil
}

func (t *torProcess) stop() {
	t.cmd.Process.Signal(syscall.SIGTERM)
	select {
	case <-t.exited:
	case <-time.After(5 * time.Second):
		t.cmd.Process.Kill()
		<-t.exited
	}
}

var bootstrapRE = regexp.MustCompile(`PROGRESS=(\d+).*SUMMARY="([^"]*)"`)

var errCancelled = errors.New("cancelled")

func (t *torProcess) waitConnected(limit time.Duration, stop <-chan os.Signal, w *statusWindow) error {
	deadline := time.After(limit)
	last := ""
	var c *torControl
	for {
		if c == nil {
			c, _ = dialTor(t.rt)
		}
		if c != nil {
			reply, err := c.ask("GETINFO status/bootstrap-phase")
			if err != nil {
				c.Close()
				c = nil
			} else if m := bootstrapRE.FindStringSubmatch(reply); m != nil {
				if s := "Connecting to Tor: " + m[1] + "% " + m[2]; s != last {
					fmt.Fprintln(os.Stderr, s)
					last = s
					percent, _ := strconv.Atoi(m[1])
					w.show(status{State: "connecting", Percent: percent, Text: m[2]})
				}
				if m[1] == "100" {
					c.Close()
					return nil
				}
			}
		}
		select {
		case <-t.exited:
			return errors.New("Tor stopped while starting. Its log is in the data folder, in tor.log.")
		case <-stop:
			return errCancelled
		case <-w.cancelled():
			return errCancelled
		case <-deadline:
			return errors.New("It took too long. Check your internet connection. If your network blocks Tor, you need a bridge.\n\n" + last)
		case <-time.After(250 * time.Millisecond):
		}
	}
}

// torControl is a logged-in connection to Tor's real control socket.
type torControl struct {
	net.Conn
	r *bufio.Reader
}

func dialTor(rt *runtime) (*torControl, error) {
	conn, err := net.Dial("unix", rt.torControl())
	if err != nil {
		return nil, err
	}
	c := &torControl{conn, bufio.NewReader(conn)}
	cookie, err := os.ReadFile(rt.torCookie())
	if err == nil {
		_, err = c.ask("AUTHENTICATE " + hex.EncodeToString(cookie))
	}
	if err != nil {
		conn.Close()
		return nil, err
	}
	return c, nil
}

// ask is for use before any events are switched on.
func (c *torControl) ask(line string) (string, error) {
	if _, err := io.WriteString(c, line+"\r\n"); err != nil {
		return "", err
	}
	reply, err := readReply(c.r)
	if err == nil && !strings.HasPrefix(reply, "250") {
		err = errors.New(strings.TrimSpace(reply))
	}
	return reply, err
}

// readReply reads one whole reply or event, including any data block.
func readReply(r *bufio.Reader) (string, error) {
	var b strings.Builder
	inData := false
	for {
		line, err := r.ReadString('\n')
		if err != nil {
			return "", err
		}
		b.WriteString(line)
		if inData {
			inData = strings.TrimRight(line, "\r\n") != "."
			continue
		}
		if len(line) < 4 {
			return "", errors.New("bad reply from Tor")
		}
		switch line[3] {
		case ' ':
			return b.String(), nil
		case '+':
			inData = true
		}
	}
}
