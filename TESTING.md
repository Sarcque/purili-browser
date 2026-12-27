# Test list

State on 27 December 2026, with Tor Browser 16.0.4, on one Ubuntu 24.04 x86-64 machine without a screen. "Test Tor network" means a private one on that machine, not the real one.

## Passed

| What | Result | Run again |
| --- | --- | --- |
| Go and Python unit tests | Pass | `AGENTS.md`, "Quick checks" |
| Websites see the same as in Tor Browser, ad blocking off | No difference in 20 situations | `look/tools/check.sh BUILD ARCHIVE` |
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

The ad blocker, orange window, page tools and downloads rows, and `refuse.sh`, `tor-dies.sh`, `real-browser.sh` and `handoff.sh`, ran shortly before the last changes to the launcher's restart handling and to search. Run them again first.

## Not tested, or not passed

- [ ] The complete checklist below on a normal Linux desktop with the real Tor network. The owner made a first successful run on Linux Mint, where most things seemed to work. Which checks were done wasn't recorded, so all of them are still open.
- [ ] Rehearsal of releases and updates on the combined build: `updates/test/private-tor.sh`, then `updates/test/rehearsal.sh`. The last try stopped because the test Tor network didn't start in time. It passed on an earlier build.
- [ ] The workflows on GitHub, including `checks.yml`.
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
- [ ] Closing the Tor window closes everything.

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
