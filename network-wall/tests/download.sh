#!/bin/bash
# Downloads a file through Tor with a Purili build and opens it, so that the
# request crosses the wall to the downloads helper. Run run.sh first.
# usage: download.sh PURILI_WALL WORKDIR PURILI_BUILD_DIR DOWNLOADS_SOURCE
set -u -o pipefail
wall=$1 work=$2 tb=$3; here=$(cd "$(dirname "$0")" && pwd); user=walltest; uid=$(id -u $user); out=$work/download; mkdir -p "$out"
copy=$work/purili-copy; helper=$work/helper
if [ ! -d "$copy" ]; then cp -a "$tb" "$copy"; chmod -R a+rX "$copy"
  # Only this test copy can be remote controlled.
  f=$(find "$copy" -maxdepth 4 -name firefox -type f | head -1); sed -i 's/firefox.real" "\$@"/firefox.real" -marionette -remote-allow-system-access "$@"/' "$f"; grep -q marionette "$f" || exit 1; fi
rm -rf "$helper"; cp -r "$4" "$helper"; chmod -R a+rX "$helper"; 
# PYTHON: a Python that has the GTK 4 bindings, if /usr/bin/python3 doesn't.
printf '#!/bin/sh\nexec %s %s\n' "${PYTHON:-/usr/bin/python3}" "$helper/outside/purili_downloads.py" > "$helper/start"; chmod 755 "$helper/start"
ip addr replace 10.77.0.1/32 dev lo; ip addr replace 10.77.0.2/32 dev lo
/usr/bin/python3 -I "$here/services.py" 10.77.0.1 10.77.0.2 > "$out/contacts.log" 2>&1 & svc=$!
as() { runuser -u $user -- env -i HOME=/home/$user PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/run/user/$uid "$@"; }
as sh -c 'rm -f ~/.Xauthority; c=$(mcookie); xauth add $(hostname)/unix:77 . $c' 2>/dev/null
as Xvfb :77 -noreset -screen 0 1280x900x24 -auth /home/$user/.Xauthority >/dev/null 2>&1 & x=$!
rm -rf /home/$user/dl "/home/$user/Downloads/Purili Browser/through-the-wall.html"; sleep 1
as env DISPLAY=:77 PURILI_WALL_DEBUG=1 "$wall" --no-dialog --state /home/$user/dl --extra-torrc "$work/client.torrc" --downloads-helper "$helper/start" --tor-browser "$copy" > "$out/launcher.log" 2>&1 & l=$!
trap 'pkill -TERM -u $user -f "^$wall"; sleep 1; kill $svc $x 2>/dev/null; pkill -u $user -f "Xvfb :7[67]"' EXIT
pid=; for _ in $(seq 60); do pid=$(pgrep -u $user -x 'firefox.real|firefox-bin|MainThread' | head -1); [ -n "$pid" ] && break; sleep .5; done
[ -n "$pid" ] || { echo "browser did not start"; tail -20 "$out/launcher.log"; exit 1; }
timeout 100 "$here/drive.py" $pid "$out" "$(cat "$work/tor/hs/site/hostname")" yes | tee "$out/result.txt"; rc=$?
window=$(pgrep -u $user -af open_window.py)
as env DISPLAY=:77 import -window root png:- > "$out/screen.png"
ls -l "/home/$user/Downloads/Purili Browser"; echo "warning window: ${window:-none}"
grep -q 'saved [1-9]' "$out/result.txt" && [ -n "$window" ] && [ -s "/home/$user/Downloads/Purili Browser/through-the-wall.html" ] && echo PASS || { echo FAIL; tail -20 "$out/launcher.log"; exit 1; }
