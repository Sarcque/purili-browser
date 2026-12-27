#!/bin/bash
# The launcher must refuse to open the browser when the wall is missing or
# broken, and must not even start Tor. usage: refuse.sh PURILI_WALL
# Needs root, to switch to an ordinary user.
set -u
wall=$1 user=walltest d=$(mktemp -d); chmod 755 $d; fail=0
as() { runuser -u $user -- env -i HOME=/home/$user PATH=$d/path:/usr/bin:/bin "$@"; }
mkdir $d/path
expect() { # name, launcher options
  local name=$1; shift
  rm -f $d/started
  out=$(as "$wall" --no-dialog --state $d/none --tor $d/fake-tor "$@" --exec -- /usr/bin/true 2>&1); rc=$?
  if [ $rc = 97 ] && [ ! -e $d/started ]; then echo "ok   $name"; else echo "FAIL $name (code $rc)"; fail=1; fi
  echo "$out" | sed -n '/./{s/^/       /p}' | head -8
}
printf '#!/bin/sh\ntouch %s/started\n' $d > $d/fake-tor
printf '#!/bin/sh\nexit 0\n' > $d/does-nothing
printf '#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done; shift 2; exec %s "$@"\n' "$wall" > $d/no-wall
cat > $d/open-network <<'P'
#!/usr/bin/python3
import os, sys
a = os.read(4, 1 << 20).split(b"\0")[:-1]
a.remove(b"--unshare-net")
r, w = os.pipe(); os.write(w, b"\0".join(a) + b"\0"); os.close(w); os.dup2(r, 4)
os.execv("/usr/bin/bwrap", ["bwrap"] + sys.argv[1:])
P
cat > $d/no-filter <<'P'
#!/usr/bin/python3
import os, sys
a = os.read(4, 1 << 20).split(b"\0")[:-1]
i = a.index(b"--seccomp"); del a[i:i+2]
r, w = os.pipe(); os.write(w, b"\0".join(a) + b"\0"); os.close(w); os.dup2(r, 4)
os.execv("/usr/bin/bwrap", ["bwrap"] + sys.argv[1:])
P
chmod 755 $d/fake-tor $d/does-nothing $d/no-wall $d/open-network $d/no-filter; chmod 777 $d
expect "bubblewrap missing" --bwrap $d/not-there
expect "bubblewrap does nothing" --bwrap $d/does-nothing
expect "bubblewrap builds no wall" --bwrap $d/no-wall
expect "network left open" --bwrap $d/open-network
expect "call filter left out" --bwrap $d/no-filter
trap 'rm -rf $d' EXIT
# A system that forbids user namespaces: a sandbox around everything that does so.
cat > $d/launcher <<P
#!/bin/sh
exec /usr/bin/bwrap --unshare-user --disable-userns --dev-bind / / -- $wall "\$@"
P
chmod 755 $d/launcher; real=$wall; wall=$d/launcher
expect "system forbids user namespaces"
wall=$real
if "$wall" --no-dialog --exec -- /usr/bin/true >/dev/null 2>&1; [ $? = 97 ]; then echo "ok   started as root"; else echo "FAIL started as root"; fail=1; fi
exit $fail
