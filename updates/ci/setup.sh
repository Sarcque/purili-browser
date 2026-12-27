#!/bin/bash
# One time: makes the automatic keys, stores them as GitHub secrets and prepares
# the repository. The keys exist on this computer only while this runs.
# usage: setup.sh OWNER/REPO      from a clean checkout, with "gh" signed in
set -euo pipefail
repo=$1; updates=$(realpath "$(dirname "$0")/.."); cd "$updates"
[[ ! -s trust/root.json ]] || { echo "trust/root.json exists: this repository is already set up" >&2; exit 1; }
[[ $(gh api "repos/$repo" --jq .private) == false ]] || { echo "$repo must be public: users download without an account" >&2; exit 1; }
umask 077
tmp=$(mktemp -d -p "${XDG_RUNTIME_DIR:-/dev/shm}"); trap 'rm -rf "$tmp"' EXIT
go build -o "$tmp/purili-release" ./cmd/purili-release
"$tmp/purili-release" keys --out "$tmp/keys"
throwaway=(); [[ ${PURILI_PROTOTYPE:-} != 1 ]] || throwaway=(--throwaway)
k=$tmp/keys
"$tmp/purili-release" root "${throwaway[@]}" --root-pub "$k/root.pub.pem" --release-pub "$k/release.pub.pem" \
  --online-pub "$k/online.pub.pem" --sign "file:$k/root.pem" --out "$tmp/root.json"

# Each key gets an environment of its own that only the main branch can use.
for name in root release online; do
  gh api -X PUT "repos/$repo/environments/purili-$name" --input - >/dev/null <<< \
    '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}'
  gh api -X POST "repos/$repo/environments/purili-$name/deployment-branch-policies" -f name=main >/dev/null
  gh secret set "${name^^}_KEY" --repo "$repo" --env "purili-$name" < "$k/$name.pem"
done
# Publishing a release needs the online key as well.
gh secret set ONLINE_KEY --repo "$repo" --env purili-release < "$k/online.pem"

# The "updates" branch is what GitHub Pages shows to the updater.
git worktree add -q --orphan -b updates "$tmp/state"
touch "$tmp/state/.nojekyll"
"$tmp/purili-release" publish --repo "$tmp/state" --root "$tmp/root.json"
rmdir "$tmp/state/files"
ci/push.sh "$tmp/state" "First root file"
git worktree remove --force "$tmp/state"
gh api -X POST "repos/$repo/pages" -f 'source[branch]=updates' -f 'source[path]=/' >/dev/null

install -m 644 "$tmp/root.json" trust/root.json
echo "Done. Commit updates/trust/root.json to main; it holds only public keys."
