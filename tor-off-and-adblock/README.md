# Tor-off window and ad blocker

Phase 3 of the plan: sites without Tor open in a second, separate browser copy with an orange frame, and
uBlock Origin is on there and off by default in Tor windows. Tested on Tor Browser 16.0.4 with uBlock Origin 1.78.2.

## How a site leaves Tor

    Tor window --"example.org"--> handoff program --asks the person--> orange window
    (behind the network wall)     (outside both browsers)              (new, empty profile)

- The Tor window sends only a host name (and a port if unusual). `purili_address.py` checks it again outside the
  browser and refuses full links, `.onion` names and addresses on this computer.
- The question is asked outside the browser, so a hacked Tor window can't answer it. Three refusals within a minute
  pause further questions.
- The orange window can't send anything back, and can't see the Tor window's profile or sockets.
- Its files live in a temporary folder that is erased when it closes, or at the next start after a crash.
- Closing the Tor window ends the launcher, which also closes the orange window.

## Ad blocking

- In Tor windows uBlock Origin isn't installed until the switch is used, and is removed when it is switched off.
- Everyone has the same nine lists, packed inside uBlock Origin. They change only with a new Purili release.
  uBlock Origin itself is not allowed to go online.
- Name lookups by uBlock Origin are off in Tor windows. Tor Browser's own block on lookups and the network wall are
  behind that as second and third protection.
- uBlock Origin's own button is hidden in Tor windows, because it stores the sites it is switched off for.

## Files

| Path | What |
| --- | --- |
| `browser/` | Code inside the browser, picked up by `look/build.py` through `purili.manifest` |
| `handoff/` | Runs outside: `purili_handoff.py` is the wall's `--handoff-helper` |
| `vendor/ublock-origin.xpi` | Mozilla's signed package, unchanged. Goes to `Browser/purili/`. GPL-3.0 |
| `prototype/`, `install.sh` | Adds all this to an unmodified Tor Browser, without building it |
| `tests/` | See below |

Needs Python 3 with GTK 3, and bubblewrap.

## Tests

    python3 tests/test_handoff.py
    unshare --user --map-root-user --net --mount --pid --fork --mount-proc \
        python3 tests/run_browser_tests.py TOR_BROWSER vendor/ublock-origin.xpi RESULTS --part PART
    # behind the real network wall, on a private Tor network (root, and a user called "tester"):
    unshare --net --mount --pid --fork --mount-proc \
        python3 tests/run_browser_tests.py ... --part PART --wall PATH/network-wall/purili-wall

PART is `adblock`, `handoff` or `closing`. The tests use pretend sites on a closed network and record every packet.
They have not been run against the real Tor network or real websites.

## Known gaps

- A site can link both visits by login, timing or address, as the confirmation says.
- The clipboard and the downloads folder are shared between both kinds of window.
- A site can tell that ads are blocked. This is why it is off by default with Tor.
- The block lists get old between Purili releases, so releases must be regular.
- The orange window's own colours and buttons here are placeholders for the Purili look.
