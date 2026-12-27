#!/bin/bash
# Starts a complete Tor network on this computer, for tests without internet:
# three directory authorities, three relays, one onion service and one client.
# usage: private-tor.sh DIR WEB_SOCKET
# Afterwards DIR/onion holds the address and DIR/client/socks is the client.
set -euo pipefail
dir=$(realpath -m "$1"); web=$(realpath -m "$2")
mkdir -p "$dir"; cd "$dir"
auths=(a1 a2 a3); relays=(r1 r2 r3)
base=17000

common() {
  cat <<EOF
TestingTorNetwork 1
DataDirectory $dir/$1
Log notice file $dir/$1.log
PidFile $dir/$1.pid
RunAsDaemon 1
AssumeReachable 1
AddressDisableIPv6 1
$(cat "$dir/authorities")
EOF
}

: > authorities
: > empty.conf
n=0
for a in "${auths[@]}"; do
  or=$((base + n)); http=$((base + 100 + n)); n=$((n + 1))
  mkdir -p -m 700 "$a/keys"
  echo throwaway | tor-gencert --create-identity-key -m 1 -a "127.0.0.1:$http" \
    -i "$a/keys/authority_identity_key" -s "$a/keys/authority_signing_key" \
    -c "$a/keys/authority_certificate" --passphrase-fd 0 2>/dev/null
  id=$(awk '/^fingerprint /{print $2}' "$a/keys/authority_certificate")
  fp=$(tor --list-fingerprint --quiet -f empty.conf --DataDirectory "$dir/$a" --ORPort $or --Nickname "$a" \
       --TestingTorNetwork 1 --DirAuthority "x orport=1 no-v2 v3ident=$id 127.0.0.1:1 $(printf '0%.0s' {1..40})" \
       | tail -1 | cut -d' ' -f2- | tr -d ' ')
  echo "DirAuthority $a orport=$or no-v2 v3ident=$id 127.0.0.1:$http $fp" >> authorities
done

n=0
for r in "${auths[@]}" "${relays[@]}"; do
  or=$((base + n)); http=$((base + 100 + n)); n=$((n + 1))
  mkdir -p -m 700 "$r"
  { common "$r"; echo "Nickname $r"; echo "Address 127.0.0.1"; echo "ORPort 127.0.0.1:$or"; echo "SocksPort 0"
    echo "ExitRelay 0"; echo "ContactInfo test@example.invalid"
    if [[ $r == a* ]]; then
      cat <<EOF
DirPort 127.0.0.1:$http
AuthoritativeDirectory 1
V3AuthoritativeDirectory 1
TestingDirAuthVoteGuard *
TestingDirAuthVoteHSDir *
V3AuthNIntervalsValid 2
EOF
    fi; } > "$r.conf"
  tor -f "$r.conf" --quiet
done

mkdir -p -m 700 service client
{ common service; echo "SocksPort 0"; echo "HiddenServiceDir $dir/service/hs"
  echo "HiddenServicePort 80 unix:$web"; } > service.conf
{ common client; echo "SocksPort unix:$dir/client/socks"; } > client.conf
tor -f service.conf --quiet; tor -f client.conf --quiet
for _ in $(seq 120); do
  if grep -q 'Bootstrapped 100%' client.log 2>/dev/null && [[ -s service/hs/hostname ]]; then
    cp service/hs/hostname onion; exit 0
  fi
  sleep 1
done
echo "the private Tor network didn't start; see $dir/*.log" >&2
exit 1
