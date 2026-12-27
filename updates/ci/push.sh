#!/bin/bash
# Commits and pushes the "updates" branch, then waits until users can see it.
# usage: push.sh STATE MESSAGE
set -euo pipefail
cd "$1"
git add -A
git diff --cached --quiet && exit 0
git -c user.name="Purili updates" -c user.email="updates@users.noreply.github.com" commit -qm "$2"
git push -q origin HEAD:updates
[[ -n ${GITHUB_ACTIONS:-} && -f metadata/timestamp.json ]] || exit 0
# GitHub doesn't update its pages by itself after a push from a workflow.
gh api -X POST "repos/$GITHUB_REPOSITORY/pages/builds" >/dev/null
for _ in $(seq 60); do
  curl -fsS "$PURILI_METADATA_URL/timestamp.json" 2>/dev/null | cmp -s - metadata/timestamp.json && exit 0
  sleep 15
done
echo "GitHub Pages still shows the old lists after 15 minutes" >&2
exit 1
