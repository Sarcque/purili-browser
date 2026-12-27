#!/bin/bash
# Check a built Purili folder before it is released.
#
#   check.sh PURILI_FOLDER TOR_BROWSER_ARCHIVE
#
# TOR_BROWSER_ARCHIVE is the official archive that Purili was built from; its
# signature must have been checked already. Exits non-zero if websites can tell
# the two browsers apart, or if a part of Purili does not work.
#
# Needs no screen and no network. On Ubuntu 24.04 it needs these packages:
#   xvfb openbox picom imagemagick libgtk-3-0t64 libdbus-glib-1-2 libasound2t64
# the Python package selenium (tested with 4.55.0), and the geckodriver that the
# Tor Project publishes and signs with each release, as GECKODRIVER or on PATH.
set -euo pipefail
[ $# = 2 ] || { sed -n '2,/^set/{/^set/d;s/^# \{0,1\}//;p}' "$0"; exit 2; }
purili=$(realpath "$1"); archive=$(realpath "$2"); tools=$(dirname "$(realpath "$0")")
export GECKODRIVER=${GECKODRIVER:-$(command -v geckodriver || true)}
missing=()
for program in Xvfb openbox picom import python3; do command -v $program >/dev/null || missing+=($program); done
[ -x "$GECKODRIVER" ] || missing+=(geckodriver)
python3 -c 'import selenium' 2>/dev/null || missing+=(selenium)
[ ${#missing[@]} = 0 ] || { echo "check.sh: missing ${missing[*]}" >&2; exit 2; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
export TMPDIR=$work
mkdir "$work/stock" "$work/purili"
tar -xJf "$archive" -C "$work/stock"
# Work on a copy, because a browser writes into its own folder when it runs.
cp -a "$purili" "$work/purili/browser"
export JOBS=${JOBS:-$(($(nproc) + 2))}
status=0
python3 "$tools/fingerprint.py" "$work/stock/tor-browser" "$work/purili/browser" || status=1
python3 "$tools/behaviour.py" "$work/purili/browser" "${SCREENSHOTS:-$work/screenshots}" || status=1
exit $status
