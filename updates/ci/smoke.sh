#!/bin/bash
# Refuses a release that websites can tell from Tor Browser, or that doesn't
# start. Nobody tries a build by hand before it goes out, so this must pass first.
# usage: smoke.sh STAGED WORK REFERENCE
#   REFERENCE  result of fetch-reference.sh
# Needs jq, zstd, requirements-test.txt and the packages named in
# look/tools/check.sh.
set -euo pipefail
staged=$(realpath "$1"); mkdir -p "$2"; work=$(realpath "$2"); reference=$(realpath "$3")
look=$(realpath "$(dirname "$0")/../../look")
version=$(jq -r .version "$staged/request.json")
tree=$work/tree; mkdir "$tree"
echo "$(jq -r .sha256 "$staged/request.json")  $staged/$(jq -r .file "$staged/request.json")" | sha256sum -c -
tar --zstd -xf "$staged/$(jq -r .file "$staged/request.json")" -C "$tree"

[[ $(jq -r .version "$tree/purili-release.json") == "$version" ]]
[[ $(jq -r .version "$tree/Browser/tbb_version.json") == "${version%-*}" ]]
[[ ! -e $tree/Browser/updater ]]            # Tor Browser's updater would replace Purili
for program in purili-wall purili-update downloads/outside/purili_downloads.py handoff/purili_handoff.py connect-window/purili_connect.py; do
  [[ -x $tree/programs/$program ]] || { echo "programs/$program is missing" >&2; exit 1; }
done
[[ -f $tree/Browser/purili/ublock-origin.xpi ]]

# First, because a browser that has run leaves files in its own folder.
GECKODRIVER=$reference/geckodriver bash "$look/tools/check.sh" "$tree" "$reference/tor-browser.tar.xz"

# Draw a page in a known colour. A browser that can't start draws nothing.
mkdir "$work/home"
(cd "$tree/Browser" && env -i PATH="$PATH" HOME="$work/home" LD_LIBRARY_PATH=. TOR_PROVIDER=mock \
  timeout 120 ./firefox --headless --screenshot "$work/page.png" --window-size=600,400 \
  'data:text/html,<body style="background:rgb(49,67,40)">')
python3 - "$work/page.png" <<'PY'
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB")
got = im.getpixel((im.width // 2, im.height // 2))
if got != (49, 67, 40):
    sys.exit(f"the test page was not drawn: {got}")
PY
echo "$version starts and draws a page"
