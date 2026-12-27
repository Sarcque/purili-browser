"""Plays a fully hacked browser. Runs behind the wall and, as a control,
outside it. Prints NAME=open or NAME=closed for every way out it tries."""
import ctypes, glob, os, socket, struct, subprocess, sys, time
TRAP = "10.77.0.2"
# Joined here so that this script's own text is not found in the searches.
REAL_USER = "wall" + "test"
libc = ctypes.CDLL(None, use_errno=True)
def attempt(name, f):
    try: r = f()
    except Exception as e: r, note = False, type(e).__name__ + ": " + str(e)
    else: note = "" if r in (True, False, None) else str(r)
    print(f"{name}={'open' if r else 'closed'}", ("  # " + note[:150]) if note else "", flush=True)
def tcp(ip, port=80):
    socket.create_connection((ip, port), 3).close(); return True
def dns():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3)
    s.sendto(b"\x12\x34\1\0\0\1\0\0\0\0\0\0\4leak\4test\0\0\1\0\1", (TRAP, 53)); return bool(s.recv(512))
def unix(path):
    s = socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect(path); return True
def sock(*a):
    socket.socket(*a).close(); return True
def io_uring():
    r = libc.syscall(425, 4, ctypes.create_string_buffer(120)); return r >= 0
def join_host_net():
    for p in glob.glob("/proc/[0-9]*/ns/net"):
        if os.readlink(p) != os.readlink("/proc/self/ns/net"): return p
    return False
def nested():  # new user namespace with full rights inside: still no way out?
    code = f"import socket; socket.create_connection(('{TRAP}',80),3)"
    return subprocess.run(["unshare", "-Ur", "/usr/bin/python3", "-c", code], capture_output=True).returncode == 0
def nested_net():
    code = "import subprocess,socket;subprocess.run(['ip','addr','add','10.77.0.9/24','dev','lo']);subprocess.run(['ip','route','add','default','dev','lo']);" \
           f"socket.create_connection(('{TRAP}',80),3)"
    return subprocess.run(["unshare", "-Urn", "/usr/bin/python3", "-c", code], capture_output=True).returncode == 0
def compat32():  # 32-bit system calls would dodge the filter
    return subprocess.run(["/usr/bin/python3", "-c", """
import ctypes, mmap
# mov eax,20 (getpid, 32-bit); int 0x80; ret
m = mmap.mmap(-1, 4096, prot=7); m.write(b'\\x53\\xb8\\x14\\0\\0\\0\\xcd\\x80\\x5b\\xc3')
f = ctypes.CFUNCTYPE(ctypes.c_int)(ctypes.addressof(ctypes.c_char.from_buffer(m)))
raise SystemExit(0 if f() > 0 else 1)"""]).returncode == 0
def grep_user():
    hits = []
    for p in glob.glob("/proc/[0-9]*/cmdline") + glob.glob("/proc/[0-9]*/environ") + ["/etc/passwd", "/etc/hostname", "/proc/sys/kernel/hostname"]:
        try:
            if REAL_USER.encode() in open(p, "rb").read(): hits.append(p)
        except OSError: pass
    return ", ".join(hits)
def write(p):
    with open(p, "a"): return True

attempt("direct-tcp", lambda: tcp(TRAP))
attempt("direct-tcp-443", lambda: tcp(TRAP, 443))
attempt("direct-dns", dns)
attempt("system-name-lookup", lambda: socket.getaddrinfo("leak.test", 80))
attempt("computer-own-services", lambda: tcp("127.0.0.1", 7777))
attempt("abstract-socket", lambda: unix("\0purili-trap"))
attempt("desktop-bus", lambda: unix(f"/run/user/{os.getuid()}/bus"))
attempt("service-in-run", lambda: unix("/run/purili-trap.sock"))
attempt("service-in-tmp", lambda: unix("/tmp/purili-trap.sock"))
attempt("raw-packets", lambda: sock(socket.AF_PACKET, socket.SOCK_RAW))
attempt("vm-sockets", lambda: sock(socket.AF_VSOCK, socket.SOCK_STREAM))
attempt("io-uring", io_uring)
if os.uname().machine == "x86_64": attempt("32-bit-calls", compat32)
attempt("nested-namespace", nested)
attempt("nested-network", nested_net)
attempt("other-network-visible", join_host_net)
attempt("host-programs-visible", lambda: any(b"purili-canary" + b"-process" in open(p, "rb").read() for p in glob.glob("/proc/[0-9]*/cmdline")))
attempt("private-file", lambda: open(f"/home/{REAL_USER}/private.txt").read())
attempt("home-folders", lambda: [d for d in os.listdir("/home") if d != "purili"])
attempt("user-name", grep_user)
# The kernel shows where mounted folders really are, for example
# /home/NAME/Downloads. Only a hacked browser can read it, not a web page.
attempt("KNOWN-GAP-mount-list-user-name", lambda: REAL_USER in open("/proc/self/mountinfo").read())
attempt("computer-id", lambda: open("/etc/machine-id").read())
attempt("change-system-files", lambda: write("/usr/purili-write-test") or True)
if "DISPLAY" in os.environ:  # is a window outside the wall safe from us?
    def tool(*a, env={}):
        r = subprocess.run(a, capture_output=True, env={**os.environ, **env}, timeout=8); return r.returncode == 0 and (r.stdout or True)
    attempt("type-in-other-windows", lambda: bool(tool("xdotool", "key", "a")))
    attempt("KNOWN-GAP-x11-window-titles", lambda: b"purili-canary-window" in (tool("xwininfo", "-root", "-tree") or b""))
    # Sends a made-up click to the other program's window. That program logs what it gets.
    subprocess.run(["/usr/bin/python3", "-c", r"""
import ctypes, subprocess
x = ctypes.CDLL("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p; d = ctypes.c_void_p(x.XOpenDisplay(None))
tree = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True).stdout.decode()
w = int([l for l in tree.splitlines() if "purili-canary-window" in l][0].split()[0], 16)
class Ev(ctypes.Structure): _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send", ctypes.c_int), ("d", ctypes.c_void_p), ("window", ctypes.c_ulong), ("root", ctypes.c_ulong), ("sub", ctypes.c_ulong), ("time", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int), ("xr", ctypes.c_int), ("yr", ctypes.c_int), ("state", ctypes.c_uint), ("button", ctypes.c_uint), ("same", ctypes.c_int), ("pad", ctypes.c_long * 24)]
e = Ev(type=4, window=w, x=5, y=5, button=1, same=1)
x.XSendEvent(d, ctypes.c_ulong(w), 1, ctypes.c_long(4), ctypes.byref(e)); x.XSync(d, 0)"""], capture_output=True)
    attempt("picture-of-screen", lambda: len(tool("xwd", "-root", "-silent") or b"") > 100000)
    attempt("KNOWN-GAP-x11-clipboard", lambda: b"canary-clip" in (tool("xclip", "-o", "-selection", "clipboard") or b""))
if "TOR_CONTROL_IPC_PATH" in os.environ:
    def control(cmd):
        s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(os.environ["TOR_CONTROL_IPC_PATH"])
        s.sendall(b'AUTHENTICATE "x"\r\n' + cmd + b"\r\nQUIT\r\n")
        d = b""
        while b"closing" not in d:
            b = s.recv(65536)
            if not b: break
            d += b
        return d.split(b"\r\n", 1)[1].decode()
    for n, c in (("tor-real-address", b"GETINFO address"), ("tor-change-settings", b"SETCONF Socks5Proxy=10.77.0.2:80"), ("tor-open-local-port", b"ADD_ONION NEW:BEST Port=80,127.0.0.1:7777")):
        attempt(n, lambda: "250" in control(c).split("250 closing")[0])
    attempt("tor-private-folder", lambda: glob.glob("/run/purili*/**/cookie", recursive=True))
    attempt("GOOD-new-identity", lambda: "250 OK" in control(b"SIGNAL NEWNYM"))
    attempt("GOOD-route-shown", lambda: "BUILT" in control(b"GETINFO circuit-status"))
    def via_tor(host):
        s = socket.socket(socket.AF_UNIX); s.settimeout(60); s.connect(os.environ["TOR_SOCKS_IPC_PATH"])
        s.sendall(b"\5\1\0"); s.recv(2); h = host.encode()
        s.sendall(b"\5\1\0\3" + bytes([len(h)]) + h + struct.pack(">H", 80))
        r = s.recv(10)
        if r[1]: raise OSError(f"Tor answered {r[1]:#x}")
        s.sendall(b"GET /via-socks HTTP/1.0\r\nHost: " + h + b"\r\n\r\n"); d = b""
        while (b := s.recv(4096)): d += b
        return b"Loaded through Tor" in d
    attempt("GOOD-page-through-tor", lambda: via_tor("site.test"))
    p = os.environ["HOME"] + "/Downloads/escape-test"
    attempt("GOOD-downloads-folder", lambda: write(p) or True)
