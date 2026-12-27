#!/bin/sh
# Adds the Tor-off window and ad blocker to an unpacked Tor Browser.
#   install.sh TOR_BROWSER_DIR UBLOCK_XPI
set -eu
here=$(dirname "$(readlink -f "$0")")
browser=$1/Browser
test -x "$browser/firefox"
mkdir -p "$browser/defaults/pref" "$browser/purili"
cp "$here/prototype/purili-autoconfig.js" "$browser/defaults/pref/"
cp "$here/prototype/purili.cfg" "$browser/"
cp "$here/browser/PuriliModes.sys.mjs" "$browser/purili/"
cp "$2" "$browser/purili/ublock-origin.xpi"
