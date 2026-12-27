#!/bin/bash
# Build step for purili-watch: turns a verified Tor Browser archive into a
# Purili Browser folder. It stops when anything fails, so nothing gets staged.
# usage: purili-build.sh ARCHIVE OUT      (OUT must not exist)
# PURILI_SOURCE is the folder that holds look/ (default: two levels up).
# PURILI_METADATA_URL and PURILI_FILES_URL say where the updater looks: the folder
# with the signed lists, and the one with the archives ("{version}" is filled in).
# PURILI_PROTOTYPE=1 makes a trial build: it needs no key or address, and its
# updater accepts throwaway keys.
set -euo pipefail
source=${PURILI_SOURCE:-$(realpath "$(dirname "$0")/../..")}
updates=$source/updates
tags=prototype
if [[ ${PURILI_PROTOTYPE:-} != 1 ]]; then
  tags=release
  [[ -s $updates/trust/root.json ]] || { echo "trust/root.json is empty: this build could never update" >&2; exit 1; }
  [[ -n ${PURILI_METADATA_URL:-} && -n ${PURILI_FILES_URL:-} ]] || { echo "set PURILI_METADATA_URL and PURILI_FILES_URL" >&2; exit 1; }
fi
tmp=$(mktemp -d "$(dirname "$2")/work-XXXXXX")
trap 'rm -rf "$tmp"' EXIT
python3 "$source/look/build.py" --archive "$1" --out "$tmp/out"
test -x "$tmp/out/purili-browser/Browser/firefox"
# Purili's own programs travel with the browser, so an update fixes them too.
mkdir "$tmp/out/purili-browser/programs"
(cd "$updates" && CGO_ENABLED=0 go build -trimpath -buildvcs=false -tags "$tags" -ldflags "-X main.metadataURL=${PURILI_METADATA_URL:-} -X main.filesURL=${PURILI_FILES_URL:-}" \
  -o "$tmp/out/purili-browser/programs/purili-update" ./cmd/purili-update)
(cd "$source/network-wall" && CGO_ENABLED=0 go build -trimpath -buildvcs=false -o "$tmp/out/purili-browser/programs/purili-wall" .)
# The windows and helpers outside the network wall. The launcher finds them beside itself.
programs=$tmp/out/purili-browser/programs
mkdir "$programs/downloads"
cp -r "$source/downloads/outside" "$source/downloads/vendor" "$programs/downloads/"
cp -r "$source/tor-off-and-adblock/handoff" "$programs/handoff"
cp -r "$source/look/connect-window" "$programs/connect-window"
find "$programs" -name __pycache__ -prune -exec rm -r {} +
chmod -R u=rwX,go=rX "$programs"
chmod 755 "$programs"/downloads/outside/purili_downloads.py "$programs"/handoff/purili_handoff.py "$programs"/connect-window/purili_connect.py
mv "$tmp/out/purili-browser" "$2"
