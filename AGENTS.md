# Working on Purili Browser

Purili turns an official Tor Browser for Linux into a new browser, without compiling Firefox. `README.md` has the overview, `TESTING.md` has the test commands, results and next steps, and each folder has its own README. Read the folder's README before changing it.

## Build

Needs Go 1.27, Python 3 with Pillow 13.0.0, and a Tor Browser 16.0.4 archive whose signature you have checked (`gpgv --keyring updates/trust/torbrowser.gpg FILE.asc FILE`). Never commit the archive.

    PURILI_PROTOTYPE=1 updates/build/purili-build.sh /path/tor-browser-linux-x86_64-16.0.4.tar.xz "$PWD/build"
    build/programs/purili-wall --tor-browser build     # not as root

`build/` must not exist yet. It is ignored by git.

## Quick checks, before every commit

    (cd network-wall && go vet ./... && go test ./...)
    (cd updates && go vet ./... && go test ./...)
    /usr/bin/python3 tor-off-and-adblock/tests/test_handoff.py
    (cd downloads && /usr/bin/python3 -m unittest discover tests)

After a change to anything in the browser window, also run `look/tools/check.sh`. After a change to `network-wall` or a helper, also run its tests as root on a disposable machine. See `TESTING.md`.

## Rules that must not be broken

1. **The wall fails closed.** The Tor browser has no network of its own. If the wall can't be set up or checked, or Tor stops, the browser must not run. Never add a "continue anyway".
2. **Treat the browser as hacked.** Anything it sends to a helper is untrusted. Confirmations are drawn outside the wall. Keep the filter on Tor's control socket.
3. **Websites must see the same as in Tor Browser.** Don't mark Purili's files `contentaccessible`, add `policies.json`, or change the page area or files that websites can load. Ad blocking stays off by default with Tor.
4. **Sites without Tor stay apart**, in the orange window with its own profile. Orange always means that Tor is off.
5. **No private keys, tokens or personal details in the repository.** It is public. `updates/trust/root.json` stays empty until the owner creates the live keys.
6. **Updates stay switched off.** Don't set `PURILI_UPDATES`, run `updates/ci/setup.sh`, or publish a release unless the owner asks for exactly that.
7. **Never use `look/build.py --accept-upstream` without reviewing the changed Tor Browser files**, and never in a workflow.
8. **Don't claim more than was tested.** Not "undetectable" or "safer than Tor Browser". Always say that the Tor Project doesn't make or endorse Purili, and don't use its logo.
9. Keep `LICENSE` and `THIRD_PARTY.md` right when you add or update a part made by others.
