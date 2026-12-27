package main

import (
	"encoding/binary"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"time"
)

// On X11, any normal program can read the keyboard, type into other windows
// and take pictures of the whole screen. A hacked browser could use a terminal
// that way, or approve the "open without Tor" question. X11 has a restricted
// kind of key against this ("untrusted", as in ssh -X). The browser talks to a
// go-between that always presents the restricted key, because many desktops
// let every program of the same user in without any key.

func restrictedKey(rt *runtime, display string) (name, key string, err error) {
	file := filepath.Join(rt.private, "x11-key")
	cmd := exec.Command("xauth", "-q", "-f", file, "generate", ":"+display, ".", "untrusted", "timeout", "0")
	if out, err := cmd.CombinedOutput(); err != nil {
		return "", "", errors.New("no restricted key for this screen: " + err.Error() + " " + string(out))
	}
	b, err := os.ReadFile(file)
	if err != nil {
		return "", "", errors.New("no restricted key for this screen")
	}
	if name, key = firstKey(b); key == "" {
		return "", "", errors.New("no restricted key for this screen")
	}
	return name, key, nil
}

// firstKey reads the first entry of an Xauthority file: family, address,
// screen number, name and key.
func firstKey(b []byte) (name, key string) {
	if len(b) < 2 {
		return "", ""
	}
	b = b[2:]
	var f [4]string
	for i := range f {
		if len(b) < 2 {
			return "", ""
		}
		n := int(binary.BigEndian.Uint16(b))
		if len(b) < 2+n {
			return "", ""
		}
		f[i], b = string(b[2:2+n]), b[2+n:]
	}
	return f[2], f[3]
}

func startX11Relay(rt *runtime, display, server string) (string, error) {
	name, key, err := restrictedKey(rt, display)
	if err != nil {
		return "", err
	}
	dir := filepath.Join(rt.root, "x11")
	if err := os.Mkdir(dir, 0o700); err != nil {
		return "", err
	}
	sock := filepath.Join(dir, "s")
	l, err := net.Listen("unix", sock)
	if err != nil {
		return "", err
	}
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			go relayX11(c, server, name, key)
		}
	}()
	return sock, nil
}

// x11Hello replaces the key in a client's first message.
func x11Hello(r io.Reader, name, key string) ([]byte, error) {
	head := make([]byte, 12)
	if _, err := io.ReadFull(r, head); err != nil {
		return nil, err
	}
	var order binary.ByteOrder
	switch head[0] {
	case 'l':
		order = binary.LittleEndian
	case 'B':
		order = binary.BigEndian
	default:
		return nil, errors.New("not X11")
	}
	pad := func(n int) int { return (n + 3) &^ 3 }
	theirs := pad(int(order.Uint16(head[6:]))) + pad(int(order.Uint16(head[8:])))
	if _, err := io.CopyN(io.Discard, r, int64(theirs)); err != nil {
		return nil, err
	}
	order.PutUint16(head[6:], uint16(len(name)))
	order.PutUint16(head[8:], uint16(len(key)))
	out := append(head, make([]byte, pad(len(name))+pad(len(key)))...)
	copy(out[12:], name)
	copy(out[12+pad(len(name)):], key)
	return out, nil
}

func relayX11(browser net.Conn, server, name, key string) {
	defer browser.Close()
	browser.SetReadDeadline(time.Now().Add(10 * time.Second))
	hello, err := x11Hello(browser, name, key)
	if err != nil {
		return
	}
	browser.SetReadDeadline(time.Time{})
	screen, err := net.Dial("unix", server)
	if err != nil {
		return
	}
	defer screen.Close()
	if _, err := screen.Write(hello); err != nil {
		return
	}
	go func() { io.Copy(browser, screen); browser.Close() }()
	io.Copy(screen, browser)
}
