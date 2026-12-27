# The Purili Browser look

Turns the official Tor Browser for Linux (x86_64) into Purili Browser: the Connect screen, start page, toolbar, route panel, Start fresh, and the question about the security level at first start. Nothing is compiled. The browser engine stays the Tor Project's own program, and only the files that draw the window change.

## Build

    python3 build.py --archive tor-browser-linux-x86_64-VERSION.tar.xz --out EMPTY_FOLDER

Needs Python 3 and Pillow. It takes about 11 seconds. Check the archive's signature first, because the script does not. Two builds from the same input are byte-identical when they use the same Pillow version. The other `purili-browser/*/browser` folders are included automatically.

## Check

    tools/check.sh EMPTY_FOLDER/purili-browser tor-browser-linux-x86_64-VERSION.tar.xz

It runs two tests and exits non-zero if either fails:

- `tools/fingerprint.py` compares what a website can learn in Tor Browser and in Purili. It covers 20 situations: ten screen sizes, first start, second and maximised windows, and the security level Safer.
- `tools/behaviour.py` clicks through the browser.

Both use a pretend Tor. They don't cover real relays in the route panel, bridges, the security level Safest (where a website can't run scripts to compare), languages other than English, Wayland, or ad blocking switched on. A pass means that these tests found no difference, not that none exists.

## Rules that keep Purili undetectable

- Purili's files are in `chrome://purili/`, which websites can't load. Never mark that package `contentaccessible`.
- Images that websites can load keep their exact size.
- The toolbars are as tall as in Tor Browser, and the frame only uses space that Tor Browser's size rounding leaves over (`PageFrame` in `chrome/PuriliWindow.sys.mjs`).
- Don't add `distribution/policies.json`. Any policy switches off `navigator.serial`, which websites can see.

## When Tor Browser updates

Build with the new archive. `build.py` stops if a Tor Browser file that Purili depends on has changed. Compare that file with ours, update ours, and run again with `--accept-upstream` to record it. Then run `tools/check.sh`. Don't add `--accept-upstream` to an automatic build, because it would skip that review.

## What a real release still needs

- **Signing and updates.** Tor Browser's updater is off, so a release needs its own. See `../updates`.
- **Names inside the program.** The window class and some program details still say Tor Browser. Changing them needs a full compile of Tor Browser, which takes a large build machine.
- **Translations.** Purili's own texts are in English only.
- **Other systems.** Only Linux x86_64 is covered.
- **An independent review** of the changes, before anyone relies on them for their safety.

## Search at the Safest level

puri.li/search needs scripts, which Safest turns off. There, `PuriliResultsParent.sys.mjs` asks Purili's public API (no key) over the same Tor route as the page, and `PuriliResultsChild.sys.mjs` shows the answer as plain text and links on the same address. If puri.li/search ever shows results without scripts, remove both files, `results.css` and their registration in `PuriliWindow.sys.mjs`.

## Connect window

`connect-window/purili_connect.py` is the Connect screen for the launcher in `../network-wall`, which starts Tor before the browser. It needs Python 3 with GTK 4 (`python3-gi python3-gi-cairo gir1.2-gtk-4.0`).

The font is Hanken Grotesk, under the SIL Open Font License (`OFL.txt`). Purili Browser is based on Tor Browser and isn't made or endorsed by the Tor Project.
