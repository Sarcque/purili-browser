#!/bin/bash
# Daily: repeats "this is still the newest".
# usage: refresh.sh STATE      with PURILI_ONLINE_KEY as a file path
set -euo pipefail
updates=$(realpath "$(dirname "$0")/.."); state=$(realpath "$1")
[[ -f $state/metadata/timestamp.json ]] || { echo "nothing is published yet"; exit 0; }
(cd "$updates" && go run ./cmd/purili-release refresh --repo "$state" --online-key "file:$PURILI_ONLINE_KEY")
# Old snapshots serve nobody after their 7 days.
find "$state/metadata" -name "*.snapshot.json" | sort -V | head -n -10 | xargs -r rm
"$updates/ci/push.sh" "$state" "Still the newest"
