#!/bin/bash
# When Tor stops, the browser must be closed. Run run.sh first, for its Tor network.
# usage: tor-dies.sh PURILI_WALL WORKDIR
set -u
run="runuser -u walltest -- env -i HOME=/home/walltest PATH=/usr/bin:/bin"
$run "$1" --no-dialog --state /home/walltest/die --extra-torrc "$2/client.torrc" --exec -- /usr/bin/sleep 777 2>"$2/die.txt" & p=$!
for _ in $(seq 60); do pgrep -u walltest -x sleep >/dev/null && break; sleep .5; done
pgrep -u walltest -x sleep >/dev/null || { echo "FAIL browser stand-in never started"; cat "$2/die.txt"; exit 1; }
pkill -9 -u walltest -x tor; wait $p; rc=$?; sleep .5
[ $rc = 99 ] && ! pgrep -u walltest -x sleep >/dev/null && echo "ok   browser closed when Tor stopped" || { echo "FAIL code $rc"; exit 1; }
