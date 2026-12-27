#!/bin/bash
# Starts a complete build the way an installed copy starts: no options, only the
# launcher in the build's own programs folder. The Connect window must appear, all
# helpers must run, and a file must download through Tor.
# Run run.sh first. usage: installed.sh WORKDIR PURILI_BUILD_DIR
set -u -o pipefail
work=$1 build=$2; here=$(cd "$(dirname "$0")" && pwd); user=walltest; uid=$(id -u $user); out=$work/installed; mkdir -p "$out"
state=/home/$user/.local/share/purili-browser; rm -rf "$state"; install -d -o $user "$state" "$state/versions"
copy=$state/versions/0-1; cp -a "$build" "$copy"; echo '{"version":"0.0.1-1","platform":"linux-x86_64"}' > "$copy/purili-release.json"; ln -s versions/0-1 "$state/current"
# Only this test copy can be remote controlled, and it uses the private Tor network.
sed -i 's/firefox.real" "\$@"/firefox.real" -marionette -remote-allow-system-access "$@"/' "$copy/Browser/firefox"; grep -q marionette "$copy/Browser/firefox" || exit 1
chown -R $user "/home/$user/.local"; wall=$copy/programs/purili-wall
as() { runuser -u $user -- env -i HOME=/home/$user PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/run/user/$uid DISPLAY=:77 "$@"; }
/usr/bin/python3 -I "$here/services.py" 10.77.0.1 10.77.0.2 > "$out/contacts.log" 2>&1 & svc=$!
for r in "$work"/tor/r?/pid; do kill -HUP "$(cat "$r")"; done
as sh -c 'rm -f ~/.Xauthority; c=$(mcookie); xauth add $(hostname)/unix:77 . $c' 2>/dev/null
as Xvfb :77 -noreset -screen 0 1440x1000x24 -auth /home/$user/.Xauthority >/dev/null 2>&1 & x=$!
for _ in $(seq 50); do as xdpyinfo >/dev/null 2>&1 && break; sleep .1; done
as openbox >/dev/null 2>&1 & wm=$!
as env PURILI_WALL_DEBUG=1 "$wall" --no-dialog --extra-torrc "$work/client.torrc" > "$out/launcher.log" 2>&1 &
trap 'pkill -TERM -u $user -f "^$wall"; sleep 1; kill $svc $wm $x 2>/dev/null; pkill -u $user -f "Xvfb :77"' EXIT
connect=no pid=
for _ in $(seq 240); do
  if [ $connect = no ] && as xdotool search --onlyvisible --name '^Purili Browser$' >/dev/null 2>&1 && pgrep -u $user -f purili_connect.py >/dev/null; then
    connect=yes; sleep .3; as import -window root png:- > "$out/connecting.png"; fi
  pid=$(pgrep -u $user -x 'firefox.real|firefox-bin|MainThread' | head -1); [ -n "$pid" ] && break; sleep .25
done
[ -n "$pid" ] || { echo "browser did not start"; tail -20 "$out/launcher.log"; exit 1; }
timeout 100 "$here/drive.py" "$pid" "$out" "$(cat "$work/tor/hs/site/hostname")" yes | tee "$out/result.txt"
helpers=0; for h in purili_handoff.py purili_downloads.py; do pgrep -u $user -f "$h" >/dev/null && helpers=$((helpers + 1)) || echo "$h is not running"; done
warning=$(pgrep -u $user -f open_window.py | wc -l); as import -window root png:- > "$out/browser.png"
echo "connect window: $connect; helpers: $helpers of 2; download warning: $warning"; grep -v '^Connecting' "$out/launcher.log" | tail -15
[ $connect = yes ] && [ $helpers = 2 ] && [ "$warning" -ge 1 ] && ! grep -q 'helper is not answering\|did not start\|window failed' "$out/launcher.log" \
  && grep -q 'saved [1-9]' "$out/result.txt" && ! grep -q TRAP "$out/contacts.log" && echo PASS || { echo FAIL; exit 1; }
