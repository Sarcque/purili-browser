#!/bin/bash
# Refuses a release that websites can tell apart from Tor Browser, or in which a
# part of the window doesn't work. Runs look/tools/check.sh against the official
# Tor Browser of the same version, downloaded and verified here.
# usage: look.sh TREE WORK      TREE is an unpacked Purili build
set -euo pipefail
updates=$(realpath "$(dirname "$0")/.."); tree=$(realpath "$1"); mkdir -p "$2"; work=$(realpath "$2")
version=$(jq -r .version "$tree/Browser/tbb_version.json"); [[ $version =~ ^[0-9]+(\.[0-9]+)+$ ]]
cd "$work"
for name in tor-browser geckodriver; do
  file=$name-linux-x86_64-$version.tar.xz
  for f in "$file" "$file.asc"; do
    [[ -s $f ]] || curl -fsS --retry 3 -o "$f" "https://dist.torproject.org/torbrowser/$version/$f"
  done
  gpgv --keyring "$updates/trust/torbrowser.gpg" "$file.asc" "$file"
done
mkdir -p driver; tar -xJf "geckodriver-linux-x86_64-$version.tar.xz" -C driver
GECKODRIVER=$(find "$work/driver" -name geckodriver -type f | head -1); export GECKODRIVER
"$updates/../look/tools/check.sh" "$tree" "$work/tor-browser-linux-x86_64-$version.tar.xz"
