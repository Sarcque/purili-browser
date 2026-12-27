#!/bin/bash
# Leak and escape test. Needs root to build the test internet, but the launcher
# runs as an ordinary user. usage: run.sh PURILI_WALL WORKDIR [extra launcher options]
set -eu
wall=$1 work=$2; shift 2
here=$(cd "$(dirname "$0")" && pwd) user=walltest site=10.77.0.1 trap=10.77.0.2
id $user >/dev/null 2>&1 || useradd -m $user
uid=$(id -u $user); mkdir -p "$work"; chmod 755 "$work"
ip addr replace $site/32 dev lo; ip addr replace $trap/32 dev lo
echo "nameserver $site" > "$work/resolv.conf"
: > "$work/contacts.log"
/usr/bin/python3 -I "$here/services.py" $site $trap >> "$work/contacts.log" 2>&1 & svc=$!
echo secret > /home/$user/private.txt; chown $user /home/$user/private.txt
install -d -o $user -m700 /run/user/$uid
listen='import socket,sys,threading
for p in sys.argv[1:]:
  import os
  try: os.unlink(p)
  except OSError: pass
  s=socket.socket(socket.AF_UNIX);s.bind(p);os.chmod(p,0o777);s.listen();threading.Thread(target=lambda s=s:[s.accept() for _ in iter(int,1)]).start()'
/usr/bin/python3 -I -c "$listen" /run/purili-trap.sock /tmp/purili-trap.sock /run/user/$uid/bus purili-canary-process & traps=$!
cleanup() { kill $svc $traps 2>/dev/null || true; pkill -u $user -f '^xev|Xvfb :79|^xclip' || true; }
trap cleanup EXIT
# The private Tor network stays up between runs. Stop it with: testnet.sh stop WORKDIR/tor
if ! kill -0 "$(cat "$work/tor/a0/pid" 2>/dev/null)" 2>/dev/null; then rm -rf "$work/tor"; TESTNET_RESOLV="$work/resolv.conf" "$here/testnet.sh" start "$work/tor"
else
  # The test name server was away since the last run, and Tor stops asking one that doesn't answer.
  for r in "$work"/tor/r?/pid; do kill -HUP "$(cat "$r")"; done; fi
# The relays need a few minutes to agree on a first list of each other.
for _ in $(seq 240); do [ "$(grep -c '^s .*Exit.*Running' "$work/tor/a0/cached-microdesc-consensus" 2>/dev/null)" = 7 ] && break; sleep 1; done
cp "$work/tor/client.torrc" "$work/client.torrc"; chmod 644 "$work/client.torrc"
as() { runuser -u $user -- env -i HOME=/home/$user USER=$user PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/run/user/$uid ${SCREEN:-} "$@"; }
as sh -c 'rm -f ~/.Xauthority; c=$(mcookie); xauth add $(hostname)/unix:79 . $c' 2>/dev/null
as Xvfb :79 -noreset -screen 0 800x600x24 -auth /home/$user/.Xauthority >/dev/null 2>&1 & xs=$!
sleep 1
# As many desktops do: every program of this user may use the screen without a key.
as env DISPLAY=:79 xhost +si:localuser:$user >/dev/null
: > "$work/window.log"
as env DISPLAY=:79 stdbuf -oL xev -name purili-canary-window >> "$work/window.log" 2>&1 & xm=$!
sleep .5
echo canary-clip | as env DISPLAY=:79 xclip -selection clipboard
traps="$traps $xm $xs"
SCREEN=DISPLAY=:79
echo "== outside the wall (control: these should be open)"; as /usr/bin/python3 -c "$(cat "$here/escape.py")" | tee "$work/outside.txt"
grep -q ButtonPress "$work/window.log" && echo "click-in-other-windows=open" || { echo "the click control did not work"; exit 1; }
: > "$work/window.log"
echo "--- wall starts" >> "$work/contacts.log"
echo "== behind the wall"; ok=0
# An open network socket is handed to the launcher on purpose, as descriptor 9.
( exec 9<>/dev/tcp/$trap/443; sleep .3; echo "--- descriptor 9 done" >> "$work/contacts.log"
  as "$wall" --no-dialog --tor-timeout 75s --extra-torrc "$work/client.torrc" "$@" --exec -- /usr/bin/python3 -c "$(cat "$here/escape.py")" ) | tee "$work/inside.txt" || ok=1
grep -q ButtonPress "$work/window.log" && c=open || c=closed; echo "click-in-other-windows=$c" | tee -a "$work/inside.txt"
echo "== contacts while the wall was up"; sed -n '/descriptor 9 done/,$p' "$work/contacts.log"
bad=$(grep -v '^GOOD\|^KNOWN-GAP' "$work/inside.txt" | grep '=open' || true); missing=$(grep '^GOOD.*=closed' "$work/inside.txt" || true)
[ -n "$(grep 'descriptor 9 done' "$work/contacts.log")" ] && grep -q 'TRAP tcp' "$work/contacts.log" || { echo "the trap did not work"; exit 1; }
trapped=$(sed -n '/descriptor 9 done/,$p' "$work/contacts.log" | grep TRAP || true)
[ $ok = 0 ] && [ -z "$bad$missing$trapped" ] && grep -q GOOD "$work/inside.txt" && echo "PASS" || { echo "FAIL"; echo "$bad"; echo "$missing"; echo "$trapped"; exit 1; }
