"""Uses the page tools in a built Purili Browser and checks what a website could notice.

  try_browser.py /path/to/purili-browser [folder for pictures]

Needs Xvfb, openbox, picom, xdotool, ImageMagick, ffmpeg, openssl and Pillow. No real network is used.
"""
import sys
import time
from pathlib import Path

from PIL import Image

import website
from browser import Browser

failed = 0


def check(name, good, detail=""):
    global failed
    failed += not good
    print("ok  " if good else "FAIL", name, "" if good else f"\n     {detail}")


def main():
    pictures = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    b = Browser(sys.argv[1], website.start())

    def snap(name):
        if pictures:
            time.sleep(0.6)
            b.picture(pictures / f"{name}.png")

    def noticed():
        return set(b.page("const s = window.seen.slice(); window.seen.length = 0; return s;"))

    def new_requests(since):
        return website.requests[since:]

    def menu(choice):
        b.run("$('#purili-tools-button').doCommand(); await until(() => $('#purili-tools-panel').state === 'open');"
              "$('#purili-tools-' + args[0]).click();", choice)

    def shut():
        b.run("$('#purili-tools-panel').hidePopup(); await sleep(300);")

    menu_events = {"event:blur", "event:focus"}  # as with any browser menu
    done = "await until(() => $('.purili-media h1')?.dataset.l10nId === 'purili-media-done');"
    try:
        b.go("https://almanac.test/")
        time.sleep(3)
        first = {(r["host"], r["path"]): r for r in website.requests}
        route = {tuple(r["route"]) for r in website.requests}
        check("the page itself uses one route", len(route) == 1, route)
        noticed()
        start = len(website.requests)

        # Screenshots
        view = b.page("return [innerWidth, innerHeight, document.documentElement.scrollHeight, document.documentElement.clientWidth]")
        for which, height in (("visible", view[1]), ("whole", view[2])):
            menu(which)
            b.run("await until(() => $('.purili-shot'));")
            snap(f"screenshot-{which}")
            b.run("$('.purili-tools .primary').click(); await until(() => $('.purili-tools .status').dataset.l10nId === 'purili-shot-saved');")
            newest = max(b.downloads.glob("*.png"), key=lambda p: p.stat().st_mtime_ns)
            size = Image.open(newest).size
            check(f"screenshot, {which}: right size", size == (view[3] * 2, height * 2), (size, view))
            if pictures and which == "whole":
                (pictures / "whole-page-file.png").write_bytes(newest.read_bytes())
            shut()
        check("names without a date", {p.name for p in b.downloads.iterdir()} == {"Screenshot of almanac.test.png", "Screenshot of almanac.test-1.png"},
              list(b.downloads.iterdir()))
        with Image.open(b.downloads / "Screenshot of almanac.test.png") as im:
            check("nothing hidden in the picture", not im.info, im.info)
        seen = noticed()
        check("the page notices only a menu", seen <= menu_events, seen - menu_events)
        check("the site is asked for nothing", not new_requests(start), new_requests(start))
        menu("whole")
        b.run("await until(() => $('.purili-shot')); [...document.querySelectorAll('.purili-tools button')].at(-1).click();"
              "await until(() => $('.purili-tools .status').dataset.l10nId === 'purili-shot-copied');"
              "if (!Services.clipboard.hasDataMatchingFlavors(['image/png'], Services.clipboard.kGlobalClipboard)) throw new Error('empty');")
        check("copy puts a picture on the clipboard", True)
        shut()

        # An area, with Firefox's tool
        noticed()
        menu("area")
        b.run("await until(() => $('.screenshotsPagePanel:not([hidden])')); await sleep(500);")
        b.mouse("mousemove", 100, 400, "mousedown", 1, "mousemove", 200, 500, "mousemove", 500, 700, "mouseup", 1)
        time.sleep(1)
        snap("area")
        seen = noticed()
        print("     while choosing an area, the page notices:", seen or "nothing")
        check("choosing an area sends the page no mouse or key events", seen <= menu_events | {"event:resize"}, seen)
        before = set(b.downloads.iterdir())
        b.run("""const { ScreenshotsUtils } = ChromeUtils.importESModule('moz-src:///browser/components/screenshots/ScreenshotsUtils.sys.mjs');
          await ScreenshotsUtils.downloadScreenshotFromRegion('Title', {left: 10, top: 10, right: 110, bottom: 60, devicePixelRatio: 1}, gBrowser.selectedBrowser);
          ScreenshotsUtils.exit(gBrowser.selectedBrowser); await sleep(300);""")
        new = {p.name for p in set(b.downloads.iterdir()) - before}
        check("an area is saved without a date in its name", len(new) == 1 and new.pop().startswith("Screenshot of almanac.test"), new)

        # Media
        noticed()
        start = len(website.requests)
        menu("media")
        b.run("await until(() => $('.purili-grid')); await sleep(1000);")
        snap("media")
        cards = b.run("return [...document.querySelectorAll('.purili-grid label')].filter(l => !l.hidden).map(l => l.title)")
        check("finds images in frames, styles and hidden trees", {"framed", "bg", "shadow", "far", "clip", "sound", "lazy"} <= set(cards), cards)
        check("the same picture is listed once", cards.count("one") == 1, cards)
        note = b.run("return [...document.querySelectorAll('.purili-media .note')].map(n => n.textContent)")
        check("says how many need a request", note[0].startswith("One file has"), note)
        check("says that a stream can't be saved", "streamed" in note[1], note)
        check("looking asks the site for nothing", not new_requests(start), new_requests(start))
        b.run("$('.purili-media .primary').click();" + done)
        asked = [r["path"] for r in new_requests(start)]
        check("saving asks only for what wasn't loaded", asked == ["/lazy.jpg"], asked)
        folder = b.downloads / "Saved from almanac.test"
        saved = {p.name for p in folder.iterdir()}
        check("everything is there", len(saved) == len(cards), (saved, cards))
        same = all((folder / p).read_bytes() == website.FILES["/" + p][1]
                   for p in ("one.jpg", "two.png", "three.webp", "fresh.png", "far.jpg", "cors.png", "clip.webm", "sound.ogg", "lazy.jpg"))
        check("the files are exact copies", same)
        listed = b.run("""const { Downloads } = ChromeUtils.importESModule('resource://gre/modules/Downloads.sys.mjs');
          return (await (await Downloads.getList(Downloads.ALL)).getAll()).filter(d => d.succeeded).length""")
        check("all are in the downloads list", listed == len(saved) + 3, listed)
        seen = noticed()
        check("the page notices only a menu", seen <= menu_events, seen - menu_events)
        b.run("$('.purili-media .primary').click(); await until(() => !$('.purili-dialog'));")

        # Nothing in the cache, and everything chosen
        b.run("Services.cache2.clear(); await sleep(500);")
        start = len(website.requests)
        menu("media")
        b.run("await until(() => $('.purili-grid'));"
              "for (const i of document.querySelectorAll('.purili-filters label:not(.all) input')) if (!i.checked) i.click();"
              "$('.purili-media .primary').click();" + done)
        snap("done")
        again = new_requests(start)
        check("requests use the page's own route", {tuple(r["route"]) for r in again} == route, again)
        odd = {}
        for r in again:
            old = first.get((r["host"], r["path"]))
            if old:
                a, z = old["headers"], r["headers"]
                diff = {k: (a.get(k), z.get(k)) for k in {*a, *z} if a.get(k) != z.get(k)}
                if diff:
                    odd[r["path"]] = diff
        print("     differences from the page's own requests:", odd or "none")
        check("requests look like the page's own", not [p for p, d in odd.items() if set(d) - {"Priority"}], odd)
        second = b.downloads / "Saved from almanac.test (2)"
        names = {p.name for p in second.iterdir()} if second.exists() else [p.name for p in b.downloads.iterdir()]
        check("a program or error page is never saved as a picture", "linked.jpg" in names and not {"evil.jpg", "gone.png", "evil.sh"} & set(names), names)
        check("nothing half-finished is left", not list(b.downloads.rglob("*.part")))
        b.run("$('.purili-media .primary').click(); await until(() => !$('.purili-dialog'));")

        # Thumbnails that open a bigger picture
        b.go("https://almanac.test/gallery")
        time.sleep(1)
        noticed()
        start = len(website.requests)
        menu("media")
        b.run("await until(() => $('.purili-grid')); await sleep(800);")
        snap("gallery")
        look = ("return [...document.querySelectorAll('.purili-grid label')].filter(l => !l.hidden)"
                ".map(l => [l.title, l.querySelector('.detail').textContent])")
        cards = b.run(look)
        big = sorted(name for name, detail in cards if detail == "Full size")
        check("thumbnails are swapped for their full size", big == ["a", "b", "gone", "h", "page"], cards)
        check("each picture is offered once", sorted(name for name, _ in cards) == ["a", "b", "e", "f", "g", "gone", "h", "j", "page"], cards)
        check("checking the links asks the site for nothing", not new_requests(start), new_requests(start))
        b.run("$('#purili-media-full').click(); await sleep(300);")
        off = b.run(look)
        check("the switch goes back to thumbnails", "Full size" not in [d for _, d in off] and len(off) == 11, off)
        b.run("$('#purili-media-full').click(); await sleep(300);")
        check("and forward again", b.run(look) == cards)
        b.run("$('.purili-media .primary').click();" + done)
        snap("gallery-done")
        asked = sorted(r["path"] for r in new_requests(start))
        check("only the full-size pictures are requested",
              asked == ["/full/a.jpg", "/full/b.jpg", "/full/gone.jpg", "/full/h.jpg", "/full/page.jpg"], asked)
        folder = b.downloads / "Saved from almanac.test (3)"
        sizes = {p.name: Image.open(p).size for p in folder.iterdir()}
        small = (240, 160)
        check("full sizes are saved, and thumbnails where there is none",
              sizes == {**{f"{n}.jpg": (1800, 1200) for n in "abhj"}, **{f"{n}.jpg": small for n in "cdefg"}}, sizes)
        check("the result says so", b.run("return $('.purili-media .note').textContent").startswith("2 full-size images"))
        check("no link was clicked", noticed() <= {"event:focusin"})
        b.run("$('.purili-media .primary').click(); await until(() => !$('.purili-dialog'));")

        # Closing while saving
        b.go("https://almanac.test/")
        time.sleep(1)
        b.run("Services.cache2.clear(); await sleep(300);")
        website.slow = 0.5
        menu("media")
        b.run("await until(() => $('.purili-grid')); $('.purili-media .primary').click(); await sleep(400); $('.purili-dialog').close(); await sleep(1500);")
        count = len(website.requests)
        time.sleep(2)
        website.slow = 0
        check("closing stops all requests", len(website.requests) == count)
        check("and leaves nothing half-finished", not list(b.downloads.rglob("*.part")), list(b.downloads.rglob("*.part")))

        # What a website can reach
        b.go("https://almanac.test/frame")
        found = b.page("return await new Promise(r => { const i = new Image(); i.onload = () => r('loaded'); i.onerror = () => r('blocked');"
                       "i.src = 'chrome://purili/content/page-tools/icon-save.svg'; })")
        check("a page can't load the tools' files", found == "blocked", found)
        b.go("about:tor")
        b.run("$('#purili-tools-button').doCommand(); await until(() => $('#purili-tools-panel').state === 'open');")
        check("no media on built-in pages", b.run("return $('#purili-tools-media').disabled"))

        # "Start fresh" while saving. Last, because it closes the window under test.
        b.go("https://almanac.test/")
        time.sleep(2)
        b.run("Services.cache2.clear(); Services.prefs.setBoolPref('browser.new_identity.confirm_newnym', false); await sleep(300);")
        website.slow = 1
        menu("media")
        b.run("await until(() => $('.purili-grid')); $('.purili-media .primary').click(); setTimeout(() => NewIdentityButton.onCommand(), 300);")
        time.sleep(4)
        count = len(website.requests)
        time.sleep(4)
        website.slow = 0
        late = [r["path"] for r in website.requests[count:]]
        check("Start fresh stops all requests", not late, late)
        check("Start fresh leaves nothing half-finished", not list(b.downloads.rglob("*.part")), list(b.downloads.rglob("*.part")))
    finally:
        log = b.log.read_text(errors="replace").splitlines()
        print("\n".join(line for line in log if "page-tools" in line or "Purili couldn't" in line))
        print("files and browser log:", b.home)
        b.close()
    sys.exit(1 if failed else 0)


main()
