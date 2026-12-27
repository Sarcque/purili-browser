#!/bin/bash
# Rehearses the automatic releases on this computer: the scripts are the ones
# GitHub runs, with a stand-in for the "gh" command, a local git server and a
# private Tor network. Then it moves an installed copy to hardware keys.
# usage: rehearsal.sh DIR SOURCE
#   DIR     holds tor/ from private-tor.sh, whose web socket was DIR/srv/web.sock
#   SOURCE  folder with look/, network-wall/, updates/ and the other parts
# Needs nginx, softhsm2, opensc, and all that ci/smoke.sh needs. DIR/cache/VERSION may hold Tor
# Browser files that were downloaded before.
set -euo pipefail
T=$(realpath "$1"); source=$(realpath "$2")
say() { printf '\n== %s\n' "$*"; }
rm -rf "$T/r"; mkdir -p "$T/r/bin" "$T/r/secrets" "$T/r/releases" "$T/r/pages"; cd "$T/r"
export R=$T/r PATH=$T/r/bin:$PATH PURILI_PROTOTYPE=1 PURILI_RETRY_SECONDS=2
onion=http://$(cat "$T/tor/onion"); socks=unix:$T/tor/client/socks
export PURILI_METADATA_URL=$onion/metadata PURILI_FILES_URL="$onion/releases/v{version}" PURILI_NOTICES=$R/notices

cat > bin/gh <<'GH'
#!/bin/bash
# Stand-in for GitHub: secrets and releases are folders.
set -euo pipefail
case "$1 $2" in
  "api repos/"*) echo false ;;
  "api -X") [[ " $* " != *" --input "* ]] || cat >/dev/null ;;
  "secret set") mkdir -p "$R/secrets/$7"; cat > "$R/secrets/$7/$3" ;;
  "release view") cd "$R/releases/$3" 2>/dev/null && ls ;;
  "release create") mkdir "$R/drafts-$3" ;;
  "release upload") cp "$4" "$R/drafts-$3/" ;;
  "release edit") mv "$R/drafts-$3" "$R/releases/$3" ;;
  "release delete") rm -rf "$R/drafts-$3" "$R/releases/$3" ;;
  *) echo "gh $*?" >&2; exit 1 ;;
esac
GH
chmod +x bin/gh

[[ ! -f $T/srv/nginx.pid ]] || { kill "$(cat "$T/srv/nginx.pid")" 2>/dev/null && sleep 1; } || true
rm -f "$T/srv/web.sock"
sed "s#/run/purili-updates/#$T/srv/#; s#/var/log/nginx/#$T/srv/#; s#root /srv/purili-updates;#root $R/pages;#; s#location /files/ .*#location /releases/ { root $R; }#" \
  "$source/updates/server/nginx.conf" > nginx.conf
nginx -c "$R/nginx.conf" -g "$([[ $EUID == 0 ]] && echo 'user root;')"
trap 'kill $(cat "$T/srv/nginx.pid")' EXIT

say "set up: automatic keys go into the secrets"
git init -q --bare server.git
cat > server.git/hooks/post-receive <<HOOK
#!/bin/sh
git --work-tree="$R/pages" checkout -qf updates
HOOK
chmod +x server.git/hooks/post-receive
git init -q -b main repo; cp -r "$source"/* repo/; chmod +x repo/updates/{ci,build}/*.sh
: > repo/updates/trust/root.json
git -C repo add -A; git -C repo -c user.name=t -c user.email=t@example.invalid commit -qm source
git -C repo remote add origin "$R/server.git"
(cd repo && updates/ci/setup.sh o/r)
(cd repo && ! updates/ci/setup.sh o/r 2>/dev/null)     # never twice
find secrets -type f | sort
[[ -z $(grep -rl "PRIVATE KEY-----" repo --include='*.json' --include='*.pem' || true) ]]
ci=$R/repo/updates/ci
git clone -q -b updates server.git state

release() { # release NAME [flags]: the build, test and publish jobs
  local n=$1; shift
  for m in a b; do
    mkdir -p "$n/$m/inputs"; [[ ! -d $T/cache ]] || cp -r "$T/cache/." "$n/$m/inputs/"
    "$ci/build.sh" state "$n/$m" "$@" > "$n/$m.log" 2>&1 & wait_for+=("$!")
  done
  for p in "${wait_for[@]}"; do wait "$p" || { tail "$n"/*.log; exit 1; }; done; wait_for=()
  mkdir -p "$n/reference"; [[ ! -d $T/cache ]] || cp "$T"/cache/*/* "$n/reference/"
  "$ci/fetch-reference.sh" "$n/a/staged" "$n/reference"
  "$ci/smoke.sh" "$n/a/staged" "$n/smoke" "$n/reference"
}
wait_for=()
export PURILI_RELEASE_KEY PURILI_ONLINE_KEY
PURILI_RELEASE_KEY=$R/secrets/purili-release/RELEASE_KEY; PURILI_ONLINE_KEY=$R/secrets/purili-release/ONLINE_KEY
publish() { "$ci/publish.sh" state "$1/a/staged" "$1/b/staged"; }

say "first automatic release"
release one
publish one
"$ci/check-updater.sh" one/smoke/tree "$socks" 1.0-1 ready

say "nothing new: no build"
"$ci/build.sh" state idle; [[ ! -d idle/staged ]]

say "daily note"
"$ci/refresh.sh" state

say "two machines disagree: no release"
cp -r one/b bad; jq '.sha256 = ("0" * 64)' one/b/staged/request.json > bad/staged/request.json
"$ci/publish.sh" state one/a/staged bad/staged && exit 1
[[ -z $(git -C state status --porcelain) ]]

say "a user has the first release; now move to hardware keys"
first=$(jq -r .version one/a/staged/request.json)
home=$R/home; mkdir -p "$home/versions"; cp -r one/smoke/tree "$home/versions/$first"; ln -s "versions/$first" "$home/current"
user() { "$home/current/programs/purili-update" check --home "$home" --socks "$socks"; }
user
export SOFTHSM2_CONF=$R/softhsm.conf PIN=123456; mkdir token; echo "directories.tokendir = $R/token" > softhsm.conf
lib=/usr/lib/softhsm/libsofthsm2.so
softhsm2-util --init-token --free --label hw --pin $PIN --so-pin 12345678 >/dev/null
for id in 01 02; do
  pkcs11-tool --module $lib --token-label hw --login --pin env:PIN --keypairgen --key-type EC:prime256v1 --id $id >/dev/null 2>&1
  pkcs11-tool --module $lib --token-label hw --read-object --type pubkey --id $id 2>/dev/null | openssl ec -pubin -inform DER -out hw$id.pub.pem 2>/dev/null
done
token() { echo "cmd:hw$1.pub.pem:openssl dgst -sha256 -binary | pkcs11-tool --module $lib --token-label hw --login --pin env:PIN --id $1 --sign --mechanism ECDSA --signature-format openssl 2>/dev/null"; }
(cd repo/updates && go build -o "$R/bin/" ./cmd/purili-release)
openssl pkey -in secrets/purili-online/ONLINE_KEY -pubout -out online.pub.pem
purili-release root --throwaway --repo state --root-pub hw01.pub.pem --release-pub hw02.pub.pem --online-pub online.pub.pem --sign "$(token 01)" --out half.json
purili-release cosign --repo state --root half.json --sign file:secrets/purili-root/ROOT_KEY --out new-root.json

release two --next-revision
purili-release approve --request two/a/staged/request.json --compare two/b/staged/request.json --repo state --root new-root.json --release-key "$(token 02)" --out approved.json
PURILI_APPROVED=$R/approved.json PURILI_NEW_ROOT=$R/new-root.json PURILI_ONLINE_KEY=$R/secrets/purili-online/ONLINE_KEY "$ci/publish.sh" state two/a/staged
user
[[ $(readlink "$home/current") == versions/${first%-*}-2 ]]

say "the old automatic keys no longer work"
jq '.version = "99.0-1" | .tor_browser_version = "99.0" | .file = "purili-browser-\(.platform)-99.0-1.tar.zst"' two/a/staged/request.json > newer.json
purili-release approve --single-build --request newer.json --repo state --release-key file:secrets/purili-release/RELEASE_KEY --out x.json && exit 1
user
say "all steps passed"
