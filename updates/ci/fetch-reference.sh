#!/bin/bash
# Gets the original Tor Browser that a build is based on, and the program that
# drives it in tests, both verified against the Tor Project's signature.
# usage: fetch-reference.sh STAGED OUT
set -euo pipefail
updates=$(realpath "$(dirname "$0")/.."); staged=$(realpath "$1"); mkdir -p "$2"; out=$(realpath "$2")
upstream=$(jq -r .tor_browser_version "$staged/request.json"); platform=$(jq -r .platform "$staged/request.json")
(cd "$updates" && go run ./cmd/purili-watch --fetch "$upstream" --work "$out")
ln -sf "tor-browser-$platform-$upstream.tar.xz" "$out/tor-browser.tar.xz"
tar -xJf "$out/geckodriver-$platform-$upstream.tar.xz" -C "$out" --no-same-owner
[[ -x $out/geckodriver ]] || mv "$out"/geckodriver*/geckodriver "$out/geckodriver"
