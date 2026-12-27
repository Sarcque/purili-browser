#!/bin/bash
# Builds a release if there is something new. Holds no key.
# usage: build.sh STATE WORK [purili-watch flags]
#   STATE  copy of the "updates" branch: metadata/ and watch.json
#   WORK   new folder; WORK/staged holds the result, or nothing if up to date
set -euo pipefail
updates=$(realpath "$(dirname "$0")/.."); state=$(realpath "$1"); mkdir -p "$2"; work=$(realpath "$2"); shift 2
[[ ! -f $state/watch.json ]] || cp "$state/watch.json" "$work/"
cd "$updates"
go run ./cmd/purili-watch --work "$work" --build "$updates/build/purili-build.sh" --notify "$updates/ci/notice.sh" "$@"
if [[ -d $work/staged ]]; then
  mv "$work"/staged/*/* "$work/staged/"
  find "$work/staged" -mindepth 1 -type d -delete
  cp "$work/watch.json" "$work/staged/"
fi
