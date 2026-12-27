package main

import (
	"bytes"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// Paths inside the wall.
const (
	inHome    = "/home/purili"
	inApp     = "/app/Browser"
	inTorDir  = "/run/purili"
	inSocks   = inTorDir + "/socks.sock"
	inControl = inTorDir + "/control.sock"
	inWall    = "/run/purili-wall"
	inHelpers = "/run/purili-helpers"
	inUpdate  = "/run/purili-update"
	inDisplay = "/run/user/purili"
)

// runtime holds this run's sockets. Only shared/ is visible inside the wall.
type runtime struct {
	root, shared, private, etc string
	helpers                    map[string]string // name to socket, for helpers that are ready
}

func newRuntime() (*runtime, error) {
	// Tor needs short socket paths, and this must not be on a shared folder.
	base := os.Getenv("XDG_RUNTIME_DIR")
	if st, err := os.Stat(base); base == "" || err != nil || !st.IsDir() {
		base = "/tmp"
	}
	root, err := os.MkdirTemp(base, "purili-")
	if err != nil {
		return nil, err
	}
	rt := &runtime{root, filepath.Join(root, "shared"), filepath.Join(root, "private"), filepath.Join(root, "etc"), map[string]string{}}
	for _, d := range []string{rt.shared, rt.private, rt.etc} {
		if err := os.Mkdir(d, 0o700); err != nil {
			return nil, err
		}
	}
	files := map[string]string{
		// No name server, and no plug-in that would ask a service outside the
		// wall to look a name up.
		"nsswitch.conf": "passwd: files\ngroup: files\nhosts: files\n",
		"resolv.conf":   "",
		"hosts":         "127.0.0.1 localhost\n::1 localhost\n",
		// Hide the real user and computer name.
		"passwd": fmt.Sprintf("purili:x:%d:%d::%s:/bin/false\n", os.Getuid(), os.Getgid(), inHome),
		"group":  fmt.Sprintf("purili:x:%d:\n", os.Getgid()),
	}
	for name, text := range files {
		if err := os.WriteFile(filepath.Join(rt.etc, name), []byte(text), 0o600); err != nil {
			return nil, err
		}
	}
	return rt, nil
}

func findBwrap(o *options) error {
	if o.bwrapPath == "" {
		self, _ := os.Executable()
		bundled := filepath.Join(filepath.Dir(self), "bwrap")
		if st, err := os.Stat(bundled); err == nil && st.Mode()&0o111 != 0 {
			o.bwrapPath = bundled
			return nil
		}
	}
	name := o.bwrapPath
	if name == "" {
		name = "bwrap"
	}
	p, err := exec.LookPath(name)
	if err != nil {
		return errors.New("bubblewrap is not installed")
	}
	o.bwrapPath = p
	return nil
}

// closeInheritedOnExec keeps descriptors we were started with away from
// every program we start.
func closeInheritedOnExec() error {
	entries, err := os.ReadDir("/proc/self/fd")
	if err != nil {
		return err
	}
	for _, e := range entries {
		if fd, err := strconv.Atoi(e.Name()); err == nil && fd > 2 {
			syscall.CloseOnExec(fd)
		}
	}
	return nil
}

func exists(p string) bool { _, err := os.Stat(p); return err == nil }

// wallArgs lists everything the inside can see. What isn't listed isn't there:
// in particular /run and the real /tmp, which hold sockets (D-Bus, systemd,
// name lookup services) that work across network namespaces.
func wallArgs(o *options, rt *runtime) ([]string, error) {
	a := []string{
		"--unshare-user", "--unshare-net", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try",
		"--hostname", "localhost",
		"--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv",
		"--ro-bind", "/usr", "/usr",
	}
	for _, d := range []string{"/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32"} {
		st, err := os.Lstat(d)
		if err != nil {
			continue
		}
		if st.Mode()&os.ModeSymlink != 0 {
			target, err := os.Readlink(d)
			if err != nil {
				return nil, err
			}
			a = append(a, "--symlink", target, d)
		} else {
			a = append(a, "--ro-bind", d, d)
		}
	}
	for _, f := range []string{"/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/alternatives", "/etc/fonts", "/etc/gtk-3.0"} {
		a = append(a, "--ro-bind-try", f, f)
	}
	for _, f := range []string{"nsswitch.conf", "resolv.conf", "hosts", "passwd", "group"} {
		a = append(a, "--ro-bind", filepath.Join(rt.etc, f), "/etc/"+f)
	}
	self, err := os.Executable()
	if err != nil {
		return nil, err
	}
	a = append(a,
		"--proc", "/proc", "--dev", "/dev", "--tmpfs", "/dev/shm",
		"--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/home", "--dir", inHome,
		"--ro-bind", rt.shared, inTorDir,
		"--ro-bind", self, inWall,
	)
	env := map[string]string{
		"PURILI_MODE": "tor",
		"HOME":        inHome, "PATH": "/usr/bin:/bin", "USER": "purili", "LOGNAME": "purili", "TMPDIR": "/tmp",
		"TOR_SKIP_LAUNCH":      "1",
		"TOR_SOCKS_IPC_PATH":   inSocks,
		"TOR_CONTROL_IPC_PATH": inControl,
		// The filter does the real log-in to Tor. The browser never gets the key.
		"TOR_CONTROL_PASSWD": "purili",
		// No desktop services are reachable, so don't look for them.
		"DBUS_SESSION_BUS_ADDRESS": "disabled:", "NO_AT_BRIDGE": "1", "GIO_USE_VFS": "local", "GSETTINGS_BACKEND": "memory",
	}
	for _, k := range []string{"LANG", "LC_ALL", "LC_CTYPE"} {
		if v := os.Getenv(k); v != "" {
			env[k] = v
		}
	}
	// Deliberate openings: single sockets, never the folders around them.
	for name, sock := range rt.helpers {
		in := inHelpers + "/" + name + ".sock"
		a = append(a, "--ro-bind", sock, in)
		env[socketVariable(name)] = in
	}
	return envArgs(a, env), nil
}

func envArgs(a []string, env map[string]string) []string {
	for k, v := range env {
		a = append(a, "--setenv", k, v)
	}
	return a
}

// displayArgs lets the inside reach one screen socket, and nothing else of the desktop.
func displayArgs(rt *runtime) ([]string, error) {
	if w := os.Getenv("WAYLAND_DISPLAY"); w != "" {
		if !filepath.IsAbs(w) {
			w = filepath.Join(os.Getenv("XDG_RUNTIME_DIR"), w)
		}
		if exists(w) {
			return []string{"--dir", inDisplay, "--ro-bind", w, inDisplay + "/wayland-0",
				"--setenv", "XDG_RUNTIME_DIR", inDisplay, "--setenv", "WAYLAND_DISPLAY", "wayland-0",
				"--setenv", "XDG_SESSION_TYPE", "wayland", "--setenv", "MOZ_ENABLE_WAYLAND", "1", "--setenv", "GDK_BACKEND", "wayland"}, nil
		}
	}
	d := os.Getenv("DISPLAY")
	if d == "" {
		return nil, nil
	}
	num := strings.SplitN(strings.TrimPrefix(strings.TrimPrefix(d, "unix"), ":"), ".", 2)[0]
	if _, err := strconv.Atoi(num); err != nil {
		return nil, fmt.Errorf("the screen %q is on another computer, which the wall doesn't allow", d)
	}
	sock := "/tmp/.X11-unix/X" + num
	if !exists(sock) {
		return nil, fmt.Errorf("the screen socket %s is missing", sock)
	}
	relay, err := startX11Relay(rt, num, sock)
	if err != nil {
		return nil, fmt.Errorf("%w\n\nOn X11 desktops, Purili Browser needs the package “xauth” and a screen that supports restricted access. A Wayland desktop session also works", err)
	}
	return []string{"--ro-bind", relay, sock, "--setenv", "DISPLAY", ":" + num, "--setenv", "GDK_BACKEND", "x11"}, nil
}

// wallCommand builds the full command. With checkOnly it runs the checks and exits.
func wallCommand(o *options, rt *runtime, checkOnly bool) (*exec.Cmd, error) {
	args, err := wallArgs(o, rt)
	if err != nil {
		return nil, err
	}
	var program []string
	dir := inHome
	if !checkOnly {
		disp, err := displayArgs(rt)
		if err != nil {
			return nil, err
		}
		args = append(args, disp...)
		args = append(args, "--bind", o.downloads, inHome+"/Downloads")
		if public := filepath.Join(o.stateDir, "update", "public"); exists(public) {
			args = append(args, "--ro-bind", public, inUpdate)
		}
		if o.command != nil {
			program = o.command
		} else {
			extra, prog, err := browserArgs(o)
			if err != nil {
				return nil, err
			}
			args = append(args, extra...)
			program, dir = prog, inApp
		}
	}
	hostNet, err := os.Readlink("/proc/self/ns/net")
	if err != nil {
		return nil, err
	}
	filter, err := seccompFile(rt)
	if err != nil {
		return nil, err
	}
	args = append(args, "--chdir", dir, "--seccomp", "3")
	// Passed as a file, because the browser can read bubblewrap's command line
	// and the arguments contain the person's folder names.
	argFile := filepath.Join(rt.private, "arguments")
	if err := os.WriteFile(argFile, []byte(strings.Join(args, "\x00")+"\x00"), 0o600); err != nil {
		return nil, err
	}
	argFD, err := os.Open(argFile)
	if err != nil {
		return nil, err
	}
	cmd := exec.Command(o.bwrapPath, append([]string{"--args", "4", "--", inWall, insideCommand, hostNet}, program...)...)
	cmd.ExtraFiles = []*os.File{filter, argFD} // become 3 and 4; bubblewrap reads and closes them
	cmd.Env = []string{"PATH=/usr/bin:/bin"}
	// Pipes instead of our own stdout and stderr, which could be sockets.
	cmd.Stdout = struct{ writer }{os.Stdout}
	cmd.Stderr = struct{ writer }{os.Stderr}
	cmd.WaitDelay = 2 * time.Second
	return cmd, nil
}

type writer interface{ Write([]byte) (int, error) }

func checkWall(o *options, rt *runtime) (string, error) {
	cmd, err := wallCommand(o, rt, true)
	if err != nil {
		return err.Error(), err
	}
	var out bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &out
	if err := cmd.Run(); err != nil {
		return strings.TrimSpace(out.String() + "\n" + err.Error()), err
	}
	// A bubblewrap that "succeeds" without running our check proves nothing.
	if !strings.Contains(out.String(), wallOK) {
		return "the check gave no answer", errors.New("no answer")
	}
	return "", nil
}

func lockState(dir string) (func(), error) {
	f, err := os.OpenFile(filepath.Join(dir, "lock"), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, errors.New("Close the other window first.")
	}
	return func() { f.Close() }, nil
}
