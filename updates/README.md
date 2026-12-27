# Purili updates

Follows Tor Browser releases, builds Purili on each one, and delivers it to users through Tor, without anyone's help.
GitHub does the work; no server is needed. No private key is stored here. The updater refuses to work until the live
keys exist (`trust/root.json` is empty).

    every hour   build     two machines verify Tor Browser and build Purili; no key
                 test      starts it, compares it with Tor Browser, and asks the live address for updates
                 publish   compares both builds, signs, uploads a GitHub release, updates the signed lists
                 confirm   updates like a user would, through Tor
    every day    refresh   signs "this is still the newest"
    every month  root      extends the root file when it expires soon
    user         purili-update, outside the browser's sandbox, checks, downloads and installs

If a step fails, nothing is released and an issue is opened, which GitHub emails. Signing follows The Update Framework
(TUF), through its Go library `go-tuf`.

## What is checked

**On the build machine.** The Tor Project's version file only says that something may be new. The program then
requires a valid signature by Tor Browser's key (`EF6E 286D DA85 EA2A 4BA7 DE68 4E2C 6E87 9329 8290`) on the
checksum list, and the new version's file name in that list. A signature on the archive alone doesn't prove its
version, so an old release could be passed off as new.

**Before signing.** A second machine must have built exactly the same file (`--compare`). The version must be higher
than the one already released.

**On the user's computer.**

| Attack | Defence |
| --- | --- |
| Changed or forged browser | Release key signature, length and SHA-256 |
| Download location changed, but not the repository | The release key signature |
| Older version offered | Signed counters, plus the highest version ever seen and the installed version |
| Someone hides a new release | The "still the newest" note expires after 7 days, and the user is told |
| Archive mislabelled | The version inside must match the signed one |
| Hacked browser blocks or fakes updates | The updater and its files are outside the sandbox |
| Update reveals who the user is | Only through Tor, on its own circuit, with the same request for everyone. HTTPS hides it from the last relay. |

It can't help if someone takes over the GitHub repository (next section), or if the user's computer is already infected.

## Automatic keys

| Key | GitHub environment | Used | A thief could |
| --- | --- | --- | --- |
| Root | `purili-root` | Monthly check; replaces the other keys | Take over updates for good |
| Release | `purili-release` | Every release | Send a harmful browser to every user |
| Online | `purili-release`, `purili-online` | Daily | Hide new releases, not fake them |

They are GitHub secrets that only workflows on the `main` branch can use, each in its own environment. GitHub never
shows a secret again, not even to the owner. But whoever can change `main` can change the workflows, so **whoever
controls the GitHub account, or GitHub itself, controls what every user runs**. The browser can't notice this.
Therefore:

- Sign in to GitHub with a passkey or two-factor authentication, and give nobody else write access.
- Protect `main`, and keep the actions pinned to exact commits, as they are.
- If the repository is deleted, the keys are gone and users must reinstall by hand.

## Setting up, once

The workflows are included but **switched off**: every job waits for the repository variable `PURILI_UPDATES` to be `on`.

1. The GitHub repository must be **public**, because users download without an account.
2. In a clean checkout, with `gh` signed in as the owner: `updates/ci/setup.sh OWNER/REPO`. It makes the keys, stores
   them as secrets, starts the `updates` branch and turns on GitHub Pages. The keys exist on that computer only in
   memory, while it runs.
3. Commit `updates/trust/root.json` to `main`.
4. Set the repository variable `PURILI_UPDATES` to `on`. The next hourly run makes the first release.

To release a change in Purili itself, start the workflow "Purili updates" by hand with `purili_change` ticked. If a
release breaks something, fix it and do the same. Users can't go back to an older version, by design.

When an issue says that Tor Browser's signing key runs out, refresh `trust/torbrowser.gpg` from the Tor Project and
compare the fingerprint with https://support.torproject.org/tbb/how-to-verify-signature. When it says that a build
failed, Tor Browser probably changed a file that Purili builds on; `look/build.py` names it. Review that file before recording it with
`--accept-upstream`. The workflows must never use that flag, because nobody would have looked.

## Moving to hardware keys

Installed browsers follow by themselves, because the automatic root key vouches for the new ones. Use three tokens
that support PIV, such as the YubiKey 5: one to carry with a release key, two locked away in different places with a
root key and a spare release key each. First change the PIN, PUK and management key (`ykman piv access --help`), then:

    # token 1, carried: release key
    ykman piv keys generate --algorithm ECCP256 --touch-policy ALWAYS 9c release1.pub.pem
    ykman piv certificates generate --subject "CN=Purili release 1" 9c release1.pub.pem
    # tokens 2 and 3, locked away: root key in 9c, spare release key in 9a
    ykman piv keys generate --algorithm ECCP256 --touch-policy ALWAYS 9c root2.pub.pem
    ykman piv certificates generate --subject "CN=Purili root 2" 9c root2.pub.pem
    ykman piv keys generate --algorithm ECCP256 --pin-policy ALWAYS --touch-policy ALWAYS 9a release2.pub.pem
    ykman piv certificates generate --subject "CN=Purili release 2" 9a release2.pub.pem

A token signs through a command, given as `cmd:PUBLIC.pem:COMMAND` (`--id 2` is slot 9c, `--id 1` is slot 9a; the PIN
is read from the variable `PIN`):

    openssl dgst -sha256 -binary | pkcs11-tool --module libykcs11.so --login --pin env:PIN --id 2 \
      --sign --mechanism ECDSA --signature-format openssl

This was rehearsed with a software token. **It has not been tried on a real YubiKey.** Then, with a checkout of the
`updates` branch in `state`:

1. Set the repository variable `PURILI_APPROVAL` to `manual`, and start "Purili updates" with `purili_change`.
2. Make the new root file. The online key stays; its public part is in the current root file.

       purili-release root --repo state --root-pub root2.pub.pem --root-pub root3.pub.pem \
         --release-pub release1.pub.pem --release-pub release2.pub.pem --release-pub release3.pub.pem \
         --online-pub online.pub.pem --sign "cmd:root2.pub.pem:…" --out half.json

3. Start the workflow "Purili root key" with the contents of `half.json`. It adds the automatic key's signature.
   Download the result, `root.json`.
4. Approve the build as below, with `--root root.json`, and give `root.json` to the publishing workflow as `new_root`.
5. Delete the secrets `ROOT_KEY` and `RELEASE_KEY`, and commit the new root file to `updates/trust/root.json`.

A thief of the old keys can still fool a copy of Purili that has not updated since before the move.

### Approving by hand

With `PURILI_APPROVAL=manual`, each tested build opens an issue instead of going out.

    gh run download RUN_ID --name staged-a --dir a
    gh run download RUN_ID --name staged-b --dir b
    purili-release approve --request a/request.json --compare b/request.json --repo state \
      --release-key "cmd:release1.pub.pem:…" --out targets.json

Then start "Purili publish an approved release" with the run number and the contents of `targets.json`. `approve`
warns 90 days before the root file expires; without the automatic root key it must be replaced by hand in time.

## Own server instead of GitHub

`server/` and `systemd/` hold an onion service, and timers for `purili-watch` and `refresh`. The updater accepts
GitHub's addresses and `.onion` addresses, so a normal update can move users from one to the other.

## On the user's computer

In `~/.local/share/purili-browser` (`PURILI_STATE_DIR`):

    versions/16.0.4-1/          an installed copy, with purili-release.json and programs/ in it
    versions/16.0.4-1.lock      held (shared) by the launcher while that copy runs
    current                     link to the copy used at the next start
    update/                     trust data and downloads; never visible to the browser
    update/public/status.json   what the browser window may show

The launcher runs `purili-update run --socks unix:PATH`. It checks at start and then every 3 to 9 hours. An update is
installed beside the running copy and used at the next start.

`state` in `status.json`:

| Value | Meaning |
| --- | --- |
| `up_to_date` | Nothing newer, confirmed by the server |
| `ready` | `ready` holds the version that the next start will use |
| `cannot_check` | Server not reached; tried again |
| `stale` | The server can't prove that this is the newest version |
| `refused` | Wrong signature, older version or wrong content; nothing was installed |

`last_confirmed` is when the server last proved what is newest. Warn the user when it is more than a week ago.

## Build and test

Needs Go 1.27, `gpg` and `gpgv`; for the browser build also Python 3 with Pillow.

    go test ./...
    go build ./cmd/...
    test/private-tor.sh DIR/tor DIR/srv/web.sock    # a whole Tor network on this computer
    test/rehearsal.sh DIR SOURCE                    # releases, updates and the move to hardware keys

`build/purili-build.sh` is the build step for `purili-watch`. It needs `PURILI_METADATA_URL`,
`PURILI_FILES_URL` and a filled `trust/root.json`, or `PURILI_PROTOTYPE=1` for a trial. Trial builds of the updater
accept throwaway keys; normal builds refuse them.

## Not done yet

- The automatic test (`look/tools/check.sh`) uses a pretend Tor, and doesn't cover the Safest level's fingerprint, Wayland, or ad
  blocking switched on. It has not run on a GitHub machine yet.
- The first installation: how users get and verify the very first copy.
- ARM64: the programs support it, but only x86-64 was tested.
- Smaller downloads. Every update is the whole browser, about 180 MB.
- A run on GitHub itself, on the real Tor network, and with real hardware tokens. GitHub may slow down or block some
  Tor relays; the updater then tries again later on another circuit.
