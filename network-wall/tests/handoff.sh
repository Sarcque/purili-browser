#!/bin/bash
# A hacked browser asks the Tor-off helper to open a site. Only the question may
# appear; nothing may open or be contacted. Run run.sh first.
# usage: [PYTHON=...] handoff.sh PURILI_WALL WORKDIR TOR_BROWSER_DIR HANDOFF_SOURCE
set -u
wall=$1 work=$2 tb=$3; here=$(cd "$(dirname "$0")" && pwd); user=walltest uid=$(id -u walltest) out=$2/handoff-out; mkdir -p "$out"
rm -rf "$work/handoff"; cp -r "$4" "$work/handoff"; chmod -R a+rX "$work/handoff"
printf '#!/bin/sh\nexec %s %s\n' "${PYTHON:-/usr/bin/python3}" "$work/handoff/purili_handoff.py" > "$work/handoff/start"; chmod 755 "$work/handoff/start"
ip addr replace 10.77.0.1/32 dev lo; ip addr replace 10.77.0.2/32 dev lo
/usr/bin/python3 -I "$here/services.py" 10.77.0.1 10.77.0.2 > "$out/contacts.log" 2>&1 & svc=$!
as() { runuser -u $user -- env -i HOME=/home/$user PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/run/user/$uid DISPLAY=:76 "$@"; }
as sh -c 'c=$(mcookie); xauth add $(hostname)/unix:76 . $c' 2>/dev/null
as Xvfb :76 -noreset -screen 0 1000x700x24 -auth /home/$user/.Xauthority >/dev/null 2>&1 & x=$!
trap 'kill $svc $x 2>/dev/null; pkill -u $user -f "Xvfb :7[67]"' EXIT; sleep 1
as "$wall" --no-dialog --state /home/$user/ho --extra-torrc "$work/client.torrc" --tor-browser "$tb" --handoff-helper "$work/handoff/start" --exec -- /usr/bin/python3 -c '
import os, socket, subprocess, time
def ask(b):
    s = socket.socket(socket.AF_UNIX); s.settimeout(4); s.connect(os.environ["PURILI_HANDOFF_SOCKET"]); s.sendall(b)
    try: return s.recv(200)
    except OSError as e: return type(e).__name__
print("folder shows only:", os.listdir(os.path.dirname(os.environ["PURILI_HANDOFF_SOCKET"])))
for b in (b"{\"open\": \"file:///etc/passwd\"}\n", b"{\"open\": \"--help\"}\n", b"{\"open\": \"a.test/secret?x=1\"}\n", b"x" * 100000 + b"\n", b"{\"open\": \"abc.onion\"}\n"):
    print("bad request", b[:40], "->", ask(b))
print("STAGE bad-done", flush=True); time.sleep(3)
print("good request ->", ask(b"{\"open\": \"10.77.0.2\"}\n"), "/ second ->", ask(b"{\"open\": \"site.test\"}\n"), flush=True)
time.sleep(1); print("fake key press ->", subprocess.run(["xdotool", "key", "Tab", "Return"], capture_output=True).returncode, flush=True)
time.sleep(5); print("STAGE end", flush=True)' > "$out/log" 2>&1 & l=$!
for _ in $(seq 80); do grep -q 'STAGE bad-done' "$out/log" && break; sleep .5; done
sleep 1; early=$(pgrep -u $user -f purili_confirm.py | wc -l)
sleep 7; dialogs=$(pgrep -u $user -f purili_confirm.py | wc -l); as import -window root png:- > "$out/screen.png"
browsers=$(pgrep -u $user -f firefox.real | wc -l); wait $l; sleep 1
left=$(pgrep -u $user -f purili_handoff.py | wc -l)
cat "$out/log"; echo "dialogs after bad requests: $early, after a good one: $dialogs; browsers opened: $browsers; helper left behind: $left"
grep TRAP "$out/contacts.log"
[ $early = 0 ] && [ $dialogs = 1 ] && [ $browsers = 0 ] && [ $left = 0 ] && ! grep -q TRAP "$out/contacts.log" && echo PASS || { echo FAIL; exit 1; }
