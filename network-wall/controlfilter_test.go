package main

import (
	"bufio"
	"io"
	"net"
	"strings"
	"testing"
)

func TestDecideRefuses(t *testing.T) {
	for _, line := range []string{
		"", " ", "GETINFO address", "GETINFO address/v4", "GETINFO version address", "getinfo ADDRESS", "GETINFO",
		"GETINFO config-text", "GETINFO entry-guards", "GETINFO ns/id/abc", "GETINFO ip-to-country/x",
		"GETCONF DataDirectory", "GETCONF Bridge Log", "SETCONF UseBridges=1", "RESETCONF Bridge", "+LOADCONF", "LOADCONF",
		"SIGNAL SHUTDOWN", "SIGNAL NEWNYM SHUTDOWN", "ADD_ONION NEW:BEST Port=80,127.0.0.1:22", "EXTENDCIRCUIT 0",
		"ATTACHSTREAM 1 2", "RESOLVE example.com", "TAKEOWNERSHIP", "DROPGUARDS", "SAVECONF",
		"SIGNAL NEWNYM\rGETINFO address", "SIGNAL\x00NEWNYM", "GETINFO\tversion", "GETINFO versi\u00f6n",
	} {
		if d := decide(line); d.forward != "" || !strings.HasPrefix(d.reply, "5") {
			t.Errorf("%q was not refused: %+v", line, d)
		}
	}
}

func TestDecideAllows(t *testing.T) {
	for line, want := range map[string]string{
		"SIGNAL NEWNYM":                 "SIGNAL NEWNYM",
		"signal newnym":                 "SIGNAL NEWNYM",
		"GETINFO circuit-status":        "GETINFO circuit-status",
		"SETEVENTS CIRC ADDRMAP INFO":   "SETEVENTS CIRC",
		"SETEVENTS":                     "SETEVENTS",
		"GETINFO ip-to-country/1.2.3.4": "GETINFO ip-to-country/1.2.3.4",
	} {
		if d := decide(line); d.forward != want {
			t.Errorf("%q: got %+v", line, d)
		}
	}
	if d := decide("GETINFO net/listeners/socks"); d.forward != "" || !strings.Contains(d.reply, inSocks) {
		t.Errorf("socks listener: %+v", d)
	}
}

// Events that arrive between a request and its reply must not be mistaken for
// the reply, and events the browser may not see must be dropped.
func TestRelayKeepsRepliesAndEventsApart(t *testing.T) {
	browser, b := net.Pipe()
	tor, tt := net.Pipe()
	go func() { relayControl(b, tt, bufio.NewReader(tt)); b.Close() }()
	go func() {
		r := bufio.NewReader(tor)
		line, _ := r.ReadString('\n')
		if line != "GETINFO circuit-status\r\n" {
			t.Errorf("Tor got %q", line)
		}
		io.WriteString(tor, "650 STATUS_SERVER NOTICE EXTERNAL_ADDRESS ADDRESS=203.0.113.9\r\n")
		io.WriteString(tor, "650 CIRC 1 BUILT\r\n")
		io.WriteString(tor, "250+circuit-status=\r\n650 not an event\r\n.\r\n250 OK\r\n")
	}()
	go io.WriteString(browser, "SETCONF Bridge=1.2.3.4:5\r\nGETINFO circuit-status\r\nQUIT\r\n")
	got, _ := io.ReadAll(browser)
	want := "510 Command filtered\r\n650 CIRC 1 BUILT\r\n250+circuit-status=\r\n650 not an event\r\n.\r\n250 OK\r\n250 closing connection\r\n"
	if string(got) != want {
		t.Errorf("got %q", got)
	}
}
