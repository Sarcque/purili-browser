#!/bin/bash
# Runs the updater from a new build against the live download address, through
# Tor. An updater that can't update would leave users stuck for good.
# usage: check-updater.sh TREE SOCKS INSTALLED STATE
#   pretends that version INSTALLED is installed and expects STATE, and that the
#   build's own version is the one made ready
set -euo pipefail
tree=$(realpath "$1"); socks=$2; installed=$3; want=$4
home=$(mktemp -d); trap 'rm -rf "$home"' EXIT
mkdir -p "$home/versions/$installed"
jq --arg v "$installed" '.version = $v' "$tree/purili-release.json" > "$home/versions/$installed/purili-release.json"
ln -s "versions/$installed" "$home/current"
read -ra extra <<< "${PURILI_UPDATE_FLAGS:-}"   # only for rehearsals
version=$(jq -r .version "$tree/purili-release.json"); [[ $want == ready ]] || version=null
for _ in $(seq "${PURILI_TRIES:-15}"); do
  "$tree/programs/purili-update" check --home "$home" --socks "$socks" "${extra[@]}" || true
  got=$(jq -r '"\(.state) \(.ready)"' "$home/update/public/status.json" 2>/dev/null || echo none)
  [[ $got != "$want $version" ]] || { echo "updater works: $got"; exit 0; }
  sleep "${PURILI_RETRY_SECONDS:-20}"
done
echo "updater says $got, expected $want $version" >&2
exit 1
