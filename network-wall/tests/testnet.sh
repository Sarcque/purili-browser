#!/bin/bash
# A private Tor network on this machine, for testing where the real one can't
# be reached. Everything listens on 127.0.0.1. Real Tor code, fake relays.
# usage: testnet.sh start|stop DIR
set -eu
cmd=$1 dir=$2
case $cmd in
stop)
  for p in "$dir"/*/pid; do [ -f "$p" ] && kill "$(cat "$p")" 2>/dev/null; done; exit 0 ;;
start) ;;
*) exit 2 ;;
esac
umask 077; mkdir -p "$dir"; cd "$dir"
auths="a0 a1 a2" relays="r0 r1 r2 r3" n=0
: > authorities
common() { # name number
  cat <<T
TestingTorNetwork 1
DataDirectory $dir/$1
Nickname $1
PidFile $dir/$1/pid
Log notice file $dir/$1/log
Address 127.0.0.1
ORPort 127.0.0.1:$((5100+$2))
SocksPort 0
ShutdownWaitLength 0
AssumeReachable 1
RunAsDaemon 1
ExitPolicyRejectPrivate 0
ContactInfo none@invalid
T
}
for a in $auths; do
  mkdir -p $a/keys
  echo pw | tor-gencert --create-identity-key -m 12 -a 127.0.0.1:$((7100+n)) -i $a/keys/authority_identity_key \
    -s $a/keys/authority_signing_key -c $a/keys/authority_certificate --passphrase-fd 0 2>/dev/null
  common $a $n > $a/torrc
  cat >> $a/torrc <<T
DirPort 127.0.0.1:$((7100+n))
AuthoritativeDirectory 1
V3AuthoritativeDirectory 1
ExitPolicy reject *:*
TestingDirAuthVoteExit *
TestingDirAuthVoteHSDir *
TestingDirAuthVoteGuard *
TestingMinExitFlagThreshold 0
TestingV3AuthInitialVotingInterval 20
TestingV3AuthInitialVoteDelay 4
TestingV3AuthInitialDistDelay 4
V3AuthVotingInterval 300
V3AuthVoteDelay 4
V3AuthDistDelay 4
T
  fp=$(tor --quiet -f $a/torrc --list-fingerprint --DirAuthority "x orport=1 v3ident=$(printf 'A%.0s' {1..40}) 127.0.0.1:1 $(printf 'A%.0s' {1..40})" | tail -1 | cut -d' ' -f2- | tr -d ' ')
  v3=$(grep -m1 '^fingerprint' $a/keys/authority_certificate | cut -d' ' -f2)
  echo "DirAuthority $a orport=$((5100+n)) no-v2 v3ident=$v3 127.0.0.1:$((7100+n)) $fp" >> authorities
  n=$((n+1))
done
for r in $relays; do
  mkdir -p $r; common $r $n > $r/torrc
  printf 'ExitRelay 1\nExitPolicy accept *:*\n' >> $r/torrc
  [ -n "${TESTNET_RESOLV:-}" ] && echo "ServerDNSResolvConfFile $TESTNET_RESOLV
ServerDNSDetectHijacking 0
ServerDNSTestAddresses" >> $r/torrc
  n=$((n+1))
done
for x in $auths $relays; do cat authorities >> $x/torrc; tor --quiet --defaults-torrc /dev/null -f $x/torrc; done
{ echo "TestingTorNetwork 1"; echo "ClientRejectInternalAddresses 0"; cat authorities; } > client.torrc
# An onion site that shows the test website.
mkdir -p hs/site; common hs $n | grep -v '^ORPort\|^AssumeReachable\|^ExitPolicy' > hs/torrc
printf 'HiddenServiceDir %s\nHiddenServicePort 80 10.77.0.1:80\n' "$dir/hs/site" >> hs/torrc
cat authorities >> hs/torrc; tor --quiet --defaults-torrc /dev/null -f hs/torrc
