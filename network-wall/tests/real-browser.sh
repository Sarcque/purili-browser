#!/bin/bash
# Runs a real Tor Browser behind the wall on the private Tor network and drives
# it. Run run.sh first. usage: real-browser.sh PURILI_WALL WORKDIR TOR_BROWSER_DIR
set -u -o pipefail
wall=$1 work=$2 tb=$3; here=$(cd "$(dirname "$0")" && pwd); user=walltest; uid=$(id -u $user); out=$work/real; mkdir -p "$out"
copy=$work/tb-copy
if [ ! -d "$copy" ]; then cp -a "$tb" "$copy"; chmod -R a+rX "$copy"
  # Only this test copy can be remote controlled.
  f=$(find "$copy" -maxdepth 4 -name firefox -type f | head -1); sed -i 's/firefox.real" "\$@"/firefox.real" -marionette -remote-allow-system-access "$@"/' "$f"; grep -q marionette "$f" || exit 1; fi
ip addr replace 10.77.0.1/32 dev lo; ip addr replace 10.77.0.2/32 dev lo
/usr/bin/python3 -I "$here/services.py" 10.77.0.1 10.77.0.2 > "$out/contacts.log" 2>&1 & svc=$!
as() { runuser -u $user -- env -i HOME=/home/$user PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/run/user/$uid "$@"; }
as sh -c 'rm -f ~/.Xauthority; c=$(mcookie); xauth add $(hostname)/unix:77 . $c' 2>/dev/null
as Xvfb :77 -noreset -screen 0 1280x900x24 -auth /home/$user/.Xauthority >/dev/null 2>&1 & x=$!
rm -rf /home/$user/real; sleep 1
as env DISPLAY=:77 PURILI_WALL_DEBUG=1 "$wall" --no-dialog --state /home/$user/real --extra-torrc "$work/client.torrc" --tor-browser "$copy" > "$out/launcher.log" 2>&1 & l=$!
trap 'pkill -TERM -u $user -f "^$wall"; sleep 1; kill $svc $x 2>/dev/null; pkill -u $user -f "Xvfb :7[67]"' EXIT
pid=; for _ in $(seq 60); do pid=$(pgrep -u $user -x 'firefox.real|firefox-bin|MainThread' | head -1); [ -n "$pid" ] && break; sleep .5; done
[ -n "$pid" ] || { echo "browser did not start"; tail -20 "$out/launcher.log"; exit 1; }
timeout 100 "$here/drive.py" $pid "$out" "$(cat "$work/tor/hs/site/hostname")" | tee "$out/result.txt"; rc=$?
as env DISPLAY=:77 import -window root /tmp/purili-screen.png 2>/dev/null && mv /tmp/purili-screen.png "$out/screen.png"
sleep 1; echo "-- contacts"; cat "$out/contacts.log"
echo "-- requests to Tor that the filter refused"; grep filter "$out/launcher.log" | sort | uniq -c
grep -q 'onion page through Tor: Purili wall test' "$out/result.txt" && ! grep -q TRAP "$out/contacts.log" && ! grep -qE 'CONNECTED|RESOLVED' "$out/result.txt" && echo PASS || { echo FAIL; exit 1; }
echo "-- control: the same browser without the wall"
kill $(pgrep -u $user -f "^$wall"); wait $l
rm -rf /home/$user/ctl; as mkdir -p /home/$user/ctl
as HOME=/home/$user/ctl TOR_SKIP_LAUNCH=1 "$copy"/Browser/firefox --headless -profile /home/$user/ctl >/dev/null 2>&1 & c=$!
timeout 40 "$here/drive.py" 0 "$out"; pkill -u $user firefox.real
sleep 1; grep TRAP "$out/contacts.log" || echo "(nothing reached the trap: the control proves nothing)"
