#!/usr/bin/env python3
"""Turn an official Tor Browser for Linux download into Purili Browser.

  build.py --archive tor-browser-linux-x86_64-VERSION.tar.xz --out DIR

Check the archive's signature first: this script downloads nothing and does not
check signatures. The same input always gives byte-identical output. It stops
with an error if a Tor Browser file that Purili depends on has changed.
"""
import argparse, base64, glob, hashlib, io, json, re, shutil, sys, tarfile, zipfile
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
EPOCH = (2010, 1, 1, 0, 0, 0)
BROWSER = "chrome/browser/content/browser/"
# Files that ours replace or drive. When one changes, compare it with ours,
# update ours if needed, then record it with --accept-upstream.
WATCHED = {
    "app": [BROWSER + "abouttor/aboutTor.html", BROWSER + "abouttor/aboutTor.js",
            BROWSER + "torconnect/aboutTorConnect.html", BROWSER + "torconnect/aboutTorConnect.js",
            BROWSER + "torconnect/aboutTorConnect.css", BROWSER + "newidentity.js",
            BROWSER + "torCircuitPanel.js", BROWSER + "aboutDialog.xhtml"],
    "gre": ["moz-src/browser/components/abouttor/AboutTorChild.sys.mjs",
            "moz-src/browser/components/abouttor/AboutTorParent.sys.mjs",
            "moz-src/browser/components/torconnect/TorConnectParent.sys.mjs",
            "moz-src/toolkit/components/securitylevel/SecurityLevel.sys.mjs",
            "chrome/toolkit/content/global/search/base-browser-search-engines.json"],
}

PART_FILES = {".mjs", ".js", ".css", ".html", ".svg", ".png", ".ftl", ".json", ".woff2"}


def fail(message):
    sys.exit(f"build.py: {message}")


def read_jar(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}


def write_jar(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, EPOCH)
            info.create_system, info.external_attr = 3, 0o644 << 16
            z.writestr(info, files[name])


def replace_once(files, name, old, new):
    text = files[name].decode()
    if text.count(old) != 1:
        fail(f"expected exactly one {old!r} in {name}, found {text.count(old)}")
    files[name] = text.replace(old, new).encode()


def ring(size):
    """The Purili ring logo, at the size of the image that it replaces."""
    s = size * 8
    im = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(im)
    k = s / 180
    d.rounded_rectangle((0, 0, s - 1, s - 1), 38 * k, "#F3F2EE")
    d.ellipse([v * k for v in (31, 31, 149, 149)], "#314328")
    d.ellipse([v * k for v in (51, 51, 129, 129)], "#F3F2EE")
    out = io.BytesIO()
    im.resize((size, size), Image.LANCZOS).save(out, "PNG")
    return out.getvalue()


def rebrand(app, gre):
    for name in list(app):
        if name.endswith("branding/brand.ftl"):
            t = app[name].decode()
            t = re.sub(r"(?m)^(-brand-[a-z-]+name = ).*$", r"\1Purili Browser", t)
            t = re.sub(r"(?m)^(-vendor-short-name = ).*$", r"\1Purili", t)
            app[name] = t.encode()
        elif name.endswith("branding/brand.properties"):
            app[name] = re.sub(r"(?m)^(brand\w+=).*$", r"\1Purili Browser", app[name].decode()).encode()
    branding = "chrome/browser/content/branding/"
    # Websites can load these images, so keep every size exactly as it was.
    for name in [n for n in app if n.startswith(branding) and n.endswith(".png")]:
        w, h = Image.open(io.BytesIO(app[name])).size
        if w != h:
            fail(f"{name} is no longer square")
        app[name] = ring(w)
    logo = (HERE / "brand/logo.svg").read_text()
    for name in ("about-logo.svg", "about-logo-small.svg"):
        if b'width="48" height="48"' not in app[branding + name]:
            fail(f"{name} has a new size")
        app[branding + name] = logo.replace('width="180" height="180" viewBox', 'width="48" height="48" viewBox').encode()
    wordmark = branding + "about-wordmark.svg"
    if b'width="252" height="45"' not in app[wordmark]:
        fail("about-wordmark.svg has a new size")
    app[wordmark] = (HERE / "brand/wordmark.svg").read_bytes()
    replace_once(app, branding + "aboutDialog.css", "#20123a", "#26331f")
    replace_once(app, branding + "aboutDialog.css", "hsla(235, 43%, 10%, 0.5)", "#182113")
    # Say whose browser this is, and that the Tor Project doesn't endorse it.
    about = BROWSER + "aboutDialog.xhtml"
    replace_once(app, about, 'data-l10n-id="about-dialog-tor-project"', 'data-l10n-id="purili-about"')
    replace_once(app, about, '<html:link rel="localization" href="toolkit/global/tor-browser.ftl"/>',
                 '<html:link rel="localization" href="toolkit/global/tor-browser.ftl"/>\n    <html:link rel="localization" href="browser/purili.ftl"/>')
    # Tor Browser's updater is off, and its help pages and donations aren't ours.
    replace_once(app, about, 'data-l10n-id="update-policy-disabled"', 'data-l10n-id="purili-about-updates"')
    script = '<script src="chrome://browser/content/aboutDialog.js"/>'
    replace_once(app, about, script, script + '\n  <script src="chrome://purili/content/about.js"/>')
    for part in ('id="aboutDialogHelpLink"', 'id="submit-feedback"', 'id="helpDesc"'):
        replace_once(app, about, part, part + ' style="display: none"')
    for link in ("about-dialog-questions-link", "about-dialog-grow-tor-network-link"):
        replace_once(app, about, f'data-l10n-id="{link}"', f'data-l10n-id="{link}" style="display: none"')
    # Tor Browser's own strings name the browser. Its manual keeps its name.
    for name in list(gre):
        ours = re.fullmatch(r"localization/[^/]+/toolkit/global/(tor|base)-browser\.ftl", name) or \
            re.fullmatch(r"chrome/torbutton/locale/[^/]+/\w+\.properties", name)
        if ours:
            lines = gre[name].decode().split("\n")
            manual = False
            for i, line in enumerate(lines):
                if line and not line[0].isspace():
                    manual = "manual" in line.split("=")[0]
                if not manual:
                    lines[i] = line.replace("Tor Browser", "Purili Browser")
            gre[name] = "\n".join(lines).encode()


def disable_updater(app, gre):
    """Turn Tor Browser's updater off, which would replace Purili.

    A policies.json file would be the usual way, but websites can detect one:
    any policy also switches navigator.serial off.
    """
    allowed = 'Services.policies && !Services.policies.isAllowed("appUpdate")'
    replace_once(gre, "modules/UpdateServiceStub.sys.mjs", f"({allowed}) ||", "true ||")
    # Hides the update settings. Websites can load the settings page's own
    # files, so those stay as they were.
    replace_once(gre, "modules/UpdateService.sys.mjs", 'Services.policies && !Services.policies.isAllowed("autoAppUpdateChecking")', "true")


def inline_page(name):
    """Put a page's own styles, font and script inside the page.

    about:tor and about:torconnect have no more rights than a website when they
    load files, and websites must not be able to load anything of Purili's.
    """
    folder = HERE / "chrome"
    page = (folder / name).read_text()
    hashes = []

    def style(text):
        def data(m):
            return "data:font/woff2;base64," + base64.b64encode((folder / m[1]).read_bytes()).decode()
        return re.sub(r"chrome://purili/content/([\w-]+\.woff2)", data, text)

    def put(m):
        text = (folder / m[1]).read_text()
        kind = "style" if m[1].endswith(".css") else "script"
        text = "\n" + (style(text) if kind == "style" else text)
        if f"</{kind}" in text or "chrome://purili" in text:
            fail(f"{m[1]} can't be put inside {name}")
        hashes.append((kind, base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()))
        return f"<{kind}>{text}</{kind}>"

    page = re.sub(r"<!-- inline ([\w.-]+) -->", put, page)
    old = "default-src chrome:; object-src 'none'"
    if page.count(old) != 1:
        fail(f"{name} has no content security policy")
    allow = {k: " ".join(f"'sha256-{h}'" for kind, h in hashes if kind == k) for k in ("style", "script")}
    return page.replace(old, f"{old}; font-src data:; style-src chrome: {allow['style']}; script-src chrome: {allow['script']}").encode()


def search_engines(gre):
    base = "chrome/toolkit/content/global/search/"
    engines = json.loads(gre[base + "base-browser-search-engines.json"])
    icons = json.loads(gre[base + "base-browser-search-engine-icons.json"])
    everywhere = {"environment": {"allRegionsAndLocales": True}}
    engines.insert(0, {
        "base": {"aliases": ["purili"], "classification": "general", "name": "Purili", "urls": {
            "search": {"base": "https://puri.li/search", "params": [], "searchTermParamName": "q"}}},
        "id": "5c0f7e53-6a0b-4f0e-9b52-0d1f3f1c7a11", "identifier": "purili",
        "recordType": "engine", "variants": [everywhere]})
    seen = set()
    for record in engines:
        if record["recordType"] == "defaultEngines":
            record["globalDefault"] = record["globalDefaultPrivate"] = "purili"
            seen.add("default")
        elif record["recordType"] == "engineOrders":
            for order in record["orders"]:
                order["order"].insert(0, "purili")
            seen.add("order")
    if seen != {"default", "order"}:
        fail("the search engine list has a new structure")
    icons["purili"] = [{"url": "chrome://branding/content/icon32.png", "imageSize": 32}]
    return json.dumps(engines, indent=1).encode(), json.dumps(icons, indent=1).encode()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--archive", required=True)
    p.add_argument("--out", required=True, help="new or empty folder")
    p.add_argument("--accept-upstream", action="store_true", help="record the watched Tor Browser files as reviewed")
    p.add_argument("--without-parts", action="store_true", help="leave out the other purili-browser/*/browser folders")
    a = p.parse_args()
    out = Path(a.out).resolve()
    if out.exists() and any(out.iterdir()):
        fail(f"{out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    with tarfile.open(a.archive) as t:
        t.extractall(out, filter="tar")
    root = out / "tor-browser"
    if not root.is_dir():
        fail("the archive has no tor-browser folder")
    root = root.rename(out / "purili-browser")
    b = root / "Browser"
    app, gre = read_jar(b / "browser/omni.ja"), read_jar(b / "omni.ja")

    lock = HERE / "upstream.json"
    now = {f"{jar}:{n}": hashlib.sha256({"app": app, "gre": gre}[jar].get(n, b"")).hexdigest()
           for jar, names in WATCHED.items() for n in names}
    if a.accept_upstream:
        lock.write_text(json.dumps(now, indent=1) + "\n")
    changed = [n for n, h in now.items() if json.loads(lock.read_text()).get(n) != h]
    if changed:
        fail("Tor Browser changed files that Purili depends on. Review them, then use --accept-upstream:\n  " + "\n  ".join(changed))

    engines, icons = search_engines(gre)
    rebrand(app, gre)
    disable_updater(app, gre)
    target = "chrome/browser/content/purili/"
    for f in sorted((HERE / "chrome").iterdir()):
        app[target + f.name] = f.read_bytes()
    for page in ("start.html", "connect.html"):
        app[target + page] = inline_page(page)
    for name in ("start.js", "start.css", "connect.js", "connect.css"):
        del app[target + name]
    app["localization/en-US/browser/purili.ftl"] = app.pop(target + "purili.ftl")
    app[target + "search-engines.json"], app[target + "search-engine-icons.json"] = engines, icons
    app["defaults/preferences/purili.js"] = (HERE / "prefs.js").read_bytes()
    manifest = [(HERE / "purili.manifest").read_text()]
    parts = [] if a.without_parts else sorted(glob.glob(str(HERE.parent / "*/browser/purili.manifest")))
    for part in map(Path, parts):
        name = part.parent.parent.name
        for f in sorted(part.parent.rglob("*")):
            if f.is_file() and f != part:
                if f.suffix not in PART_FILES:
                    fail(f"{f} is not a kind of file that belongs in the browser")
                app[f"{target}{name}/{f.relative_to(part.parent).as_posix()}"] = f.read_bytes()
        manifest.append(part.read_text())
        print("included", name)
    added = "\n".join(manifest)
    if re.search(r"(?m)^[^#]*contentaccessible", added):
        fail("contentaccessible would let websites detect Purili")
    app["chrome/chrome.manifest"] += b"\n" + added.encode() + b"\n"
    write_jar(b / "browser/omni.ja", app)
    write_jar(b / "omni.ja", gre)

    # The browser installs uBlock Origin from disk, and checks its signature.
    ublock = HERE.parent / "tor-off-and-adblock/vendor/ublock-origin.xpi"
    if ublock.exists() and not a.without_parts:
        (b / "purili").mkdir()
        shutil.copyfile(ublock, b / "purili/ublock-origin.xpi")
        print("included ublock-origin.xpi")

    for f in (b / "browser/chrome/icons/default").glob("default*.png"):
        f.write_bytes(ring(Image.open(f).size[0]))
    shutil.copy(HERE / "brand/logo.svg", b / "browser/chrome/icons/default/about-logo.svg")
    # Tor Browser's updater must not be able to run at all.
    for name in ("updater", "updater.ini", "update-settings.ini"):
        (b / name).unlink()
    start = b / "start-tor-browser"
    start.write_text(start.read_text().replace("Tor Browser", "Purili Browser"))
    for desktop in (root / "start-tor-browser.desktop", b / "start-tor-browser.desktop"):
        if desktop.exists() and not desktop.is_symlink():
            # The window class is compiled into the program, so it keeps its name.
            desktop.write_text("".join(
                line if line.startswith("StartupWMClass=") else line.replace("Tor Browser", "Purili Browser")
                for line in desktop.read_text().splitlines(True)))
    print("built", root)


if __name__ == "__main__":
    main()
