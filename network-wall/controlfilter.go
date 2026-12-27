package main

import (
	"bufio"
	"io"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
)

// The browser asks Tor for a new identity and for the route it shows. Full
// control of Tor would break the wall: "GETINFO address" returns the real IP
// address, and "SETCONF" can make Tor connect anywhere. So only the requests
// below get through, and every other one is refused.
var (
	infoAllowed = regexp.MustCompile(`^(version|circuit-status|stream-status|status/circuit-established|status/bootstrap-phase|network-liveness|ns/id/\$?[0-9A-Fa-f]{40}|ip-to-country/[0-9A-Fa-f.:]{2,45})$`)
	// Answered here, because the real answers show private details such as bridges.
	infoFixed   = map[string]string{"net/listeners/socks": `"unix:` + inSocks + `"`}
	confFixed   = map[string]string{"bridge": "Bridge", "usebridges": "UseBridges=0", "disablenetwork": "DisableNetwork=0"}
	eventsKnown = map[string]bool{"CIRC": true, "STREAM": true}
)

const maxControlLine = 4096

type decision struct {
	forward string // send this to Tor
	reply   string // or answer this ourselves
	quit    bool
}

func decide(line string) decision {
	deny := decision{reply: "510 Command filtered\r\n"}
	for _, c := range []byte(line) {
		if c < ' ' || c > '~' {
			return deny
		}
	}
	f := strings.Fields(line)
	if len(f) == 0 {
		return deny
	}
	args := f[1:]
	switch strings.ToUpper(f[0]) {
	case "PROTOCOLINFO":
		return decision{reply: "250-PROTOCOLINFO 1\r\n250-AUTH METHODS=NULL,HASHEDPASSWORD\r\n250-VERSION Tor=\"0.4.8.0\"\r\n250 OK\r\n"}
	case "AUTHENTICATE":
		return decision{reply: "250 OK\r\n"}
	case "QUIT":
		return decision{reply: "250 closing connection\r\n", quit: true}
	case "SIGNAL":
		if len(args) == 1 && strings.EqualFold(args[0], "NEWNYM") {
			return decision{forward: "SIGNAL NEWNYM"}
		}
	case "GETINFO":
		if len(args) == 1 {
			if v, ok := infoFixed[args[0]]; ok {
				return decision{reply: "250-" + args[0] + "=" + v + "\r\n250 OK\r\n"}
			}
		}
		for _, a := range args {
			if !infoAllowed.MatchString(a) {
				return decision{reply: "552 Unrecognized key\r\n"}
			}
		}
		if len(args) > 0 {
			return decision{forward: "GETINFO " + strings.Join(args, " ")}
		}
	case "GETCONF":
		if len(args) == 1 {
			if v, ok := confFixed[strings.ToLower(args[0])]; ok {
				return decision{reply: "250 " + v + "\r\n"}
			}
		}
		return decision{reply: "552 Unrecognized configuration key\r\n"}
	case "SETEVENTS":
		// Unknown events are left out, not refused, so the known ones still work.
		cmd := "SETEVENTS"
		for _, a := range args {
			if a = strings.ToUpper(a); eventsKnown[a] {
				cmd += " " + a
			}
		}
		return decision{forward: cmd}
	}
	return deny
}

func startControlFilter(rt *runtime) (net.Listener, error) {
	l, err := net.Listen("unix", filepath.Join(rt.shared, "control.sock"))
	if err != nil {
		return nil, err
	}
	slots := make(chan struct{}, 16)
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			select {
			case slots <- struct{}{}:
				go func() { defer func() { <-slots }(); serveControl(c, rt) }()
			default:
				c.Close()
			}
		}
	}()
	return l, nil
}

func serveControl(browser net.Conn, rt *runtime) {
	defer browser.Close()
	tor, err := dialTor(rt)
	if err != nil {
		return
	}
	defer tor.Close()
	relayControl(browser, tor, tor.r)
}

// relayControl handles one request at a time, so replies keep their order.
func relayControl(browser net.Conn, tor io.ReadWriter, torReader *bufio.Reader) {
	var mu sync.Mutex
	send := func(s string) error { mu.Lock(); defer mu.Unlock(); _, err := io.WriteString(browser, s); return err }
	replies := make(chan string)
	done := make(chan struct{})
	defer close(done)
	go func() {
		defer browser.Close()
		defer close(replies)
		for {
			r, err := readReply(torReader)
			if err != nil {
				return
			}
			if r[0] == '6' {
				if f := strings.Fields(r[4:]); len(f) > 0 && eventsKnown[f[0]] {
					send(r)
				}
				continue
			}
			select {
			case replies <- r:
			case <-done:
				return
			}
		}
	}()
	in := bufio.NewReaderSize(browser, maxControlLine)
	for {
		raw, err := in.ReadSlice('\n')
		if err != nil {
			return // includes a line that is too long
		}
		line := strings.TrimSuffix(strings.TrimSuffix(string(raw), "\n"), "\r")
		d := decide(line)
		out := d.reply
		if d.forward != "" {
			if _, err := io.WriteString(tor, d.forward+"\r\n"); err != nil {
				return
			}
			r, ok := <-replies
			if !ok {
				return
			}
			out = r
		} else if strings.HasPrefix(out, "5") && os.Getenv("PURILI_WALL_DEBUG") != "" {
			os.Stderr.WriteString("control filter refused: " + strings.ToValidUTF8(line, "?") + "\n")
		}
		if send(out) != nil || d.quit {
			return
		}
	}
}
