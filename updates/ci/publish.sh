#!/bin/bash
# Signs (automatic mode) or takes a signed list (manual mode), uploads the
# archive as a GitHub release, then switches users over by pushing metadata.
# usage: publish.sh STATE A [B]
#   STATE  checkout of the "updates" branch
#   A, B   staged results of two separate builds; B only in automatic mode
# Keys come in as file paths: PURILI_ONLINE_KEY, and PURILI_RELEASE_KEY in
# automatic mode. In manual mode PURILI_APPROVED is the signed list and
# PURILI_NEW_ROOT an optional new root file.
set -euo pipefail
updates=$(realpath "$(dirname "$0")/.."); state=$(realpath "$1"); a=$(realpath "$2")
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
(cd "$updates" && go build -o "$tmp/purili-release" ./cmd/purili-release)
rel=$tmp/purili-release
approved=${PURILI_APPROVED:-}
if [[ -z $approved ]]; then
  approved=$tmp/targets.json
  "$rel" approve --request "$a/request.json" --compare "$(realpath "$3")/request.json" --repo "$state" \
    --release-key "file:$PURILI_RELEASE_KEY" --out "$approved"
fi
root=(); [[ -z ${PURILI_NEW_ROOT:-} ]] || root=(--root "$PURILI_NEW_ROOT")
"$rel" publish --repo "$state" "${root[@]}" --approved "$approved" --staged "$a" --online-key "file:$PURILI_ONLINE_KEY"

version=$(jq -r .version "$a/request.json"); upstream=${version%-*}
asset=$(cd "$state/files" && ls); [[ $(wc -l <<< "$asset") == 1 ]]
# The archive must be downloadable before users hear about it. A second run
# after a failure finds the release already there.
live=$(gh release view "v$version" --json isDraft,assets --jq 'select(.isDraft | not) | .assets[].name' 2>/dev/null || true)
if [[ $live != "$asset" ]]; then
  # A leftover of a failed run was never announced to anyone, so it can go.
  gh release delete "v$version" --cleanup-tag --yes 2>/dev/null || true
  gh release create "v$version" --draft --title "Purili Browser $version" \
    --notes "Based on Tor Browser $upstream. Purili installs this by itself."
  gh release upload "v$version" "$state/files/$asset"
  gh release edit "v$version" --draft=false
fi
rm -r "$state/files"
cp "$a/watch.json" "$state/"
"$updates/ci/push.sh" "$state" "Release $version"
