# Test list

State on 27 December 2026, with Tor Browser 16.0.4. Earlier runs used an Ubuntu 24.04 x86-64 machine without a screen. The latest rerun used Linux Mint 21.3 x86-64 with X11 virtual displays. "Test Tor network" means a private one, not the real one.

## Latest rerun: revision 368abdf

These are measured results from 27 December 2026, not completion of the full manual checklist. Go was 1.27.5; the build and Selenium environment used Python 3.12.16 and the hash-pinned requirements, including Pillow 13.0.0. The Python helper unit tests used the host's Python 3.10.12 with GTK bindings. The Tor Browser archive and Tor Project geckodriver signatures were verified.

| Check | Result |
| --- | --- |
| `network-wall` and `updates`: `go vet ./...` and `go test ./...` | Pass |
| Handoff and download Python unit tests | 14/14 and 9/9 pass; handoff tests also emit resource warnings about unclosed test sockets |
| `shellcheck --severity=error updates/*/*.sh network-wall/tests/*.sh look/tools/check.sh` | Pass |
| `look/tools/check.sh BUILD ARCHIVE`: window behaviour | 34/34 pass, with a pretend Tor connection |
| Same command: fingerprint comparison, ad blocking off | **Fail** in 3/20 situations: first start at 1200×800, 1536×864 and 1920×1080 gives a page 100 pixels taller than Tor Browser; screen height, available height and size values differ. The other 17 situations match the measured values |
| `page-tools/tests/try_browser.py BUILD` | 39/39 pass |
| `downloads/tests/try_browser.py BUILD` | 10/10 pass |
| `tor-off-and-adblock/tests/run_browser_tests.py ... --part adblock`, `handoff`, `closing` | 24/24, 27/27 and 9/9 pass in isolated user/network/mount/PID namespaces, using pretend sites and SOCKS, without `--wall` |
| Complete build's `programs/purili-wall --check --no-dialog` on the host | Pass |
| Basic real-Tor connection and normal window close | Pass: see details below |
| Two fresh complete builds from the same verified archive and pinned toolchain | Identical directory contents |

For the real-Tor check, a disposable copy of the complete build ran through `purili-wall` on a private X11 virtual display, with a separate profile and downloads directory. Test-only startup instrumentation requested `https://check.torproject.org/api/ip` from the browser and recorded only the HTTP success and `IsTor` booleans. Both were true. Sending the normal window-manager close shortcut ended the launcher with code 0; none of the tracked launcher descendants remained running. No orange window was open during this particular check. This confirms basic real-Tor use and clean shutdown on this host; it does not cover every desktop feature or prove the absence of leaks.

Three additional local supervisor regression cases passed: normal process exit, propagation of an error exit code, and waiting for a replacement browser during restart. These process-level tests supplement, rather than replace, the window-close check.

The first screenshot/media attempt stopped when the locally extracted window manager could not load its libraries. After correcting that test environment, all 39 checks passed. No browser code was changed to obtain that pass. The fingerprint failure above is unresolved.

Not rerun here: the root-only private-Tor wall/escape suites, the update rehearsal and live updater integration. Root-only wall tests need a disposable machine; this desktop has no passwordless sudo or accessible Docker daemon. The update rehearsal also needs nginx and software-token tools that are absent. GitHub's Checks run for `368abdf` failed; a later workflow-only change on the repository's default branch adjusts sandbox permissions, but its result has not been verified. AppArmor approval on a recent Ubuntu installation, Wayland, ARM64, bridges, independent review and the complete real-desktop checklist remain open. Automatic updates remain off.

## Test coverage, including earlier runs

| What | Result | Run again |
| --- | --- | --- |
| Go and Python unit tests | Pass | `AGENTS.md`, "Quick checks" |
| Websites see the same as in Tor Browser, ad blocking off | Earlier pass superseded by latest failure in 3/20 first-start cases; see above | `look/tools/check.sh BUILD ARCHIVE` |
| Window, start page, security levels, route panel, Start fresh | 34 of 34 | Same command |
| Escape attempts from behind the wall, on the test Tor network | Pass; known gaps are in `network-wall/README.md` | `network-wall/tests/run.sh WALL /tmp/work` |
| Refuses without a wall; closes when Tor stops | Pass | `refuse.sh WALL`, `tor-dies.sh WALL /tmp/work` |
| Plain Tor Browser behind the wall | Pass | `real-browser.sh WALL /tmp/work TOR_BROWSER` |
| Complete build started like an installed copy: Connect window, helpers, download warning | Pass | `installed.sh /tmp/work BUILD` |
| Restart into Safer, route panel, Start fresh, behind the wall | Pass | `purili.sh WALL /tmp/work BUILD look/connect-window` |
| A hacked browser asks to leave Tor: only the question appears | Pass | `handoff.sh WALL /tmp/work TOR_BROWSER tor-off-and-adblock/handoff` |
| Ad blocker, orange window, closing | 24, 27 and 9 checks, all pass | `tor-off-and-adblock/README.md`, "Tests" |
| Screenshots and saving media | 39 checks pass | `page-tools/tests/try_browser.py BUILD FOLDER` |
| Downloads in the browser | 10 checks pass | `downloads/tests/try_browser.py BUILD` |
| Same input gives the same build | Identical | Build twice and compare |

The wall tests are in `network-wall/tests`. `WALL` is `BUILD/programs/purili-wall`. Run them as root on a disposable machine, `run.sh` first, one at a time: they add a user and network addresses. The files must be readable by other users, so don't put them under `/root`. The new network needs a few minutes. If `run.sh` can't load a page the first time, run it again. `check.sh` needs the Tor Project's `geckodriver`; its first lines list the rest.

The ad blocker, orange window, page tools and downloads browser suites have now been rerun on `368abdf`, as recorded above. The root-only `refuse.sh`, `tor-dies.sh`, `real-browser.sh` and `handoff.sh` results still predate the last changes to the launcher's restart handling and to search; rerun those on a disposable machine.

## Not tested, or not passed

- [ ] The complete checklist below on a normal Linux desktop with the real Tor network. Basic real-Tor connectivity and shutdown now have recorded automated results on Linux Mint/X11, but the complete manual checklist is still open.
- [ ] Fix and rerun the fingerprint comparison: the latest first-start cases differ from Tor Browser at three screen sizes.
- [ ] Rehearsal of releases and updates on the combined build: `updates/test/private-tor.sh`, then `updates/test/rehearsal.sh`. The last try stopped because the test Tor network didn't start in time. It passed on an earlier build.
- [ ] Get `checks.yml` to pass on GitHub. Its run for `368abdf` failed; the latest default-branch workflow change has not been verified here. Release workflows remain unverified.
- [ ] The updater together with the launcher.
- [ ] Ubuntu 23.10 or later with AppArmor and `network-wall/packaging/apparmor-purili-browser`. The profile covers only the launcher's own `bwrap`. The orange window and the download cleaner start the system's `bwrap`, which GitHub's Ubuntu 24.04 blocked in the first run of `checks.yml`, so they need approval too.
- [ ] Wayland, ARM64, bridges, languages other than English.
- [ ] Fingerprint at Safest, and with ad blocking on.
- [ ] An independent security review.

## By hand, on a real desktop

- [ ] The Connect window shows progress and closes; Cancel stops it.
- [ ] With the internet off, it says what went wrong and no browser opens.
- [ ] https://check.torproject.org says that you use Tor.
- [ ] The route panel shows three relays with countries. "New route" changes them.
- [ ] Safer and Safest survive the restart. Search works at Safest.
- [ ] Start fresh closes tabs and signs you out.
- [ ] A site opens in the orange window only after the question outside the browser, and shows your real address there.
- [ ] Ad blocking switches on, stays on after a restart, and switches off.
- [ ] A download shows the warning. A cleaned photo has no location.
- [ ] Screenshots and "Save from this page" work on an ordinary site.
- [ ] Closing the Tor window closes everything, including an open orange window, on the real desktop. The automated real-Tor check with no orange window passed with no processes left behind.

## Next, in this order

1. Asked for by the owner after the Linux Mint run:
   - Show the extensions button and uBlock Origin's icon in regular browsing. This was read as the orange window without Tor; ask the owner if that is unclear.
   - Show visibly that trackers are being blocked, instead of hiding it.

   An extra icon in Tor windows is fine only if the page area, and everything else that websites can measure, still matches Tor Browser: run `look/tools/check.sh`. uBlock Origin's own button is hidden there on purpose, because it stores the sites it is switched off for (`tor-off-and-adblock/README.md`).
2. Do the hand checks above, and write down the system and what fails.
3. Test on recent Ubuntu with AppArmor, and Wayland. Don't pass Purili on to others before 2 and 3 are done.
4. Get the update rehearsal and the GitHub checks to pass.
5. Bridges in the Connect window, for networks that block Tor. The launcher already takes `--extra-torrc FILE`.
6. Sound, through a safe go-between.
7. An installer, and a way to check the first copy.
8. Going live with updates: `updates/README.md`, "Setting up, once". Only on the owner's request.
9. Small: the route panel has black corners on X11 without a compositor.
