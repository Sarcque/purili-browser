package main

import (
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"strings"
	"syscall"
)

const (
	insideCommand = "inside-the-wall"
	wallOK        = "purili-wall-ok"
)

// insideMain is the first program behind the wall. It checks the wall from
// within and then starts the browser in it, so what was checked is what is used.
func insideMain(args []string) {
	if len(args) < 1 {
		os.Exit(exitUsage)
	}
	if err := inspect(args[0]); err != nil {
		fmt.Fprintln(os.Stderr, "wall check failed:", err)
		os.Exit(exitNoWall)
	}
	if len(args) == 1 {
		fmt.Println(wallOK)
		os.Exit(0)
	}
	os.Exit(supervise(args[1:]))
}

// supervise runs the browser and stays until it and everything it started are
// gone. When Firefox restarts itself, it starts a new copy and the first one
// ends, which must not take the wall down.
func supervise(args []string) int {
	program, err := exec.LookPath(args[0])
	if err != nil {
		fmt.Fprintln(os.Stderr, "purili-wall:", err)
		return 1
	}
	// Processes left without a parent come to us instead of bubblewrap.
	const setChildSubreaper = 36
	if _, _, e := syscall.RawSyscall(syscall.SYS_PRCTL, setChildSubreaper, 1, 0); e != 0 {
		fmt.Fprintln(os.Stderr, "purili-wall:", e)
		return 1
	}
	first, err := syscall.ForkExec(program, args, &syscall.ProcAttr{Env: os.Environ(), Files: []uintptr{0, 1, 2}})
	if err != nil {
		fmt.Fprintln(os.Stderr, "purili-wall: can't start", args[0]+":", err)
		return 1
	}
	code := 0
	for {
		var st syscall.WaitStatus
		pid, err := syscall.Wait4(-1, &st, 0, nil)
		if err == syscall.EINTR {
			continue
		}
		if err != nil {
			return code // nobody left
		}
		if pid == first {
			if code = st.ExitStatus(); st.Signaled() {
				code = 128 + int(st.Signal())
			}
		}
	}
}

func inspect(hostNet string) error {
	here, err := os.Readlink("/proc/self/ns/net")
	if err != nil {
		return err
	}
	if !strings.HasPrefix(hostNet, "net:[") || here == hostNet {
		return errors.New("the browser part is still on the normal network")
	}
	ifs, err := net.Interfaces()
	if err != nil {
		return err
	}
	for _, i := range ifs {
		// Some kernels add inactive tunnel devices to every namespace.
		if i.Flags&net.FlagLoopback == 0 && i.Flags&net.FlagUp != 0 {
			return fmt.Errorf("a network connection (%s) is visible", i.Name)
		}
	}
	// Connecting a UDP socket looks up a route but sends nothing, so this is
	// safe even if the wall is missing. The addresses are reserved for examples.
	for _, t := range []struct {
		family int
		addr   syscall.Sockaddr
	}{
		{syscall.AF_INET, &syscall.SockaddrInet4{Port: 9, Addr: [4]byte{192, 0, 2, 1}}},
		{syscall.AF_INET6, &syscall.SockaddrInet6{Port: 9, Addr: [16]byte{0x20, 0x01, 0x0d, 0xb8, 15: 1}}},
	} {
		fd, err := syscall.Socket(t.family, syscall.SOCK_DGRAM|syscall.SOCK_CLOEXEC, 0)
		if err == syscall.EAFNOSUPPORT {
			continue
		} else if err != nil {
			return err
		}
		err = syscall.Connect(fd, t.addr)
		syscall.Close(fd)
		if err == nil {
			return errors.New("there is a route to the internet")
		}
	}
	// Kernel filter: a socket type that skips network namespaces must fail.
	if fd, err := syscall.Socket(afVsock, syscall.SOCK_STREAM, 0); err != syscall.EPERM {
		if err == nil {
			syscall.Close(fd)
		}
		return errors.New("the system call filter is not active")
	}
	for _, p := range []string{"/run/systemd", "/run/dbus", "/run/nscd", "/var/run/nscd", "/run/avahi-daemon"} {
		if exists(p) {
			return fmt.Errorf("a system service (%s) is visible", p)
		}
	}
	entries, err := os.ReadDir("/proc/self/fd")
	if err != nil {
		return err
	}
	for _, e := range entries {
		if to, err := os.Readlink("/proc/self/fd/" + e.Name()); err == nil && strings.HasPrefix(to, "socket:") {
			return errors.New("an open connection leaked into the browser part")
		}
	}
	return nil
}
