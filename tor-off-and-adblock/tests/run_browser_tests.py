"""Runs the real browsers against a pretend internet and checks the plan's rules.

  unshare --user --map-root-user --net --mount --pid --fork --mount-proc \\
      python3 run_browser_tests.py TOR_BROWSER_DIR UBLOCK_XPI RESULTS_DIR

TOR_BROWSER_DIR is an unpacked Tor Browser. It is copied, not changed.
Needs: iproute2, openssl, xvfb, openbox, xdotool, imagemagick, bubblewrap, GTK 3.
"""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

from fake_internet import DIRECT, DNS, FakeInternet
from marionette import Marionette

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOR_PORT, ORANGE_PORT = 2829, 2828
REMOTE = ("--marionette", "--remote-allow-system-access")
SECRET = "SECRET-tor-token"
UBLOCK = "uBlock0@raymondhill.net"

LISTS = ["easylist", "easyprivacy", "plowe-0", "ublock-badware", "ublock-filters", "ublock-privacy",
         "ublock-quick-fixes", "ublock-unbreak", "urlhaus-1"]

# Only in the test copy: trust the pretend sites, and keep Marionette from
# switching off the browser's own background traffic, which we want to see.
TEST_CONFIG = """
(() => {
  const branch = Services.prefs.getDefaultBranch("");
  branch.setBoolPref("remote.prefs.recommended", false);
  // Tor Browser keeps no certificate store, which would forget the test CA.
  branch.setBoolPref("security.nocertdb", false);
  const ca = %s;
  Services.obs.addObserver(function trust() {
    Services.obs.removeObserver(trust, "final-ui-startup");
    Components.classes["@mozilla.org/security/x509certdb;1"]
      .getService(Components.interfaces.nsIX509CertDB)
      .addCertFromBase64(ca, "C,,");
  }, "final-ui-startup");
})();
"""


class Suite:
    def __init__(self, options):
        self.results = []
        self.out = options.results
        self.folder = tempfile.mkdtemp(prefix="purili-test-")
        self.net = FakeInternet(self.folder)
        self.tb = os.path.join(self.folder, "tor-browser")
        shutil.copytree(options.browser, self.tb, symlinks=True)
        browser = os.path.join(self.tb, "Browser")
        with zipfile.ZipFile(os.path.join(browser, "browser", "omni.ja")) as jar:
            finished = any(name.endswith("/PuriliModes.sys.mjs") for name in jar.namelist())
        if finished:
            # A Purili build has everything already. Loading it twice would
            # run two ad blocking switches at once. Only the test settings go in.
            assert not options.unsigned, "--unsigned needs an unmodified Tor Browser"
            os.makedirs(os.path.join(browser, "defaults", "pref"), exist_ok=True)
            shutil.copy(os.path.join(ROOT, "prototype", "purili-autoconfig.js"),
                        os.path.join(browser, "defaults", "pref"))
            with open(os.path.join(browser, "purili.cfg"), "w", encoding="utf-8") as file:
                file.write("// Test settings only.\n")
        else:
            subprocess.run([os.path.join(ROOT, "install.sh"), self.tb, options.xpi], check=True)
        with open(os.path.join(self.folder, "ca.pem"), encoding="utf-8") as file:
            ca = "".join(file.read().split("\n")[1:-2])
        config = os.path.join(self.tb, "Browser", "purili.cfg")
        module = os.path.join(self.tb, "Browser", "purili", "PuriliModes.sys.mjs")
        if options.unsigned:
            # A distribution's uBlock Origin package has no Mozilla signature.
            with open(module, encoding="utf-8") as file:
                text = file.read()
            assert "await installFile(file);" in text
            text = text.replace("await installFile(file);", "await AddonManager.installTemporaryAddon(file);")
            with open(module, "w", encoding="utf-8") as file:
                file.write(text)
        with open(config, "a", encoding="utf-8") as file:
            file.write(TEST_CONFIG % json.dumps(ca))

        self.home = os.path.join(self.folder, "home")
        self.runtime = os.path.join(self.folder, "run")
        self.profile = os.path.join(self.folder, "tor-profile")
        for path in (self.home, self.runtime, self.profile):
            os.mkdir(path, 0o700)
        with open(os.path.join(self.profile, "user.js"), "w", encoding="utf-8") as file:
            file.write(f'user_pref("marionette.port", {TOR_PORT});\n')
        os.environ.update(HOME=self.home, XDG_RUNTIME_DIR=self.runtime, LANG="C.UTF-8")
        for name in ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "XAUTHORITY"):
            os.environ.pop(name, None)
        self.log = open(os.path.join(self.out, "browser.log"), "w", encoding="utf-8")
        read, write = os.pipe()
        self.xvfb = subprocess.Popen(["Xvfb", "-displayfd", str(write), "-screen", "0", "1300x900x24",
                                      "-nolisten", "tcp"], stderr=self.log, pass_fds=[write])
        os.environ["DISPLAY"] = ":" + os.read(read, 16).decode().strip()
        self.openbox = subprocess.Popen(["openbox"], stderr=self.log, stdout=self.log)
        time.sleep(1)
        self.launcher = self.tor = self.orange = None

    def hidden(self):
        return [self.profile, *glob.glob(self.runtime + "/purili-broker-*/from-tor")]

    # -- helpers ----------------------------------------------------------

    def check(self, name, passed, detail=""):
        self.results.append({"check": name, "passed": bool(passed), "detail": str(detail)[:600]})
        print(("PASS  " if passed else "FAIL  ") + name + ("" if passed else f"  [{str(detail)[:600]}]"),
              flush=True)

    def picture(self, name):
        subprocess.run(["import", "-window", "root", os.path.join(self.out, name + ".png")], check=False)

    def start_tor_window(self):
        environment = dict(os.environ, TOR_PROVIDER="none", TOR_SOCKS_HOST="127.0.0.1",
                           TOR_SOCKS_PORT="9150")
        self.launcher = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "handoff", "purili_handoff.py"),
             "--browser", os.path.join(self.tb, "Browser"), "--hide", self.profile,
             *("--orange-argument=" + a for a in REMOTE), "--",
             os.path.join(self.tb, "Browser", "firefox"), "--no-remote", "--profile", self.profile,
             *REMOTE], env=environment, stdout=self.log, stderr=self.log)
        self.tor = Marionette(TOR_PORT)

    def dialog(self, wait=15):
        for _ in range(wait * 5):
            found = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "without Tor\\?$"],
                                   capture_output=True, text=True, check=False).stdout.split()
            if found:
                return found[-1]
            time.sleep(0.2)
        return None

    def answer(self, yes):
        window = self.dialog()
        assert window, "no confirmation appeared"
        subprocess.run(["xdotool", "windowactivate", "--sync", window], check=False)
        time.sleep(1.2)
        # "Keep using Tor" has the focus. The other button is one step back.
        keys = ["shift+Tab", "Return"] if yes else ["Return"]
        subprocess.run(["xdotool", "key", "--delay", "150", *keys], check=True)

    def click_tor_off(self):
        """The prototype's own button, or the one in the finished look's route panel."""
        self.tor.chrome(
            "const w = Services.wm.getMostRecentWindow('navigator:browser');"
            "const plain = w.document.getElementById('purili-tor-off');"
            "if (plain) { plain.doCommand(); return; }"
            "const { PuriliWindow } = ChromeUtils.importESModule('chrome://purili/content/PuriliWindow.sys.mjs');"
            "const ui = PuriliWindow.get(w);"
            "ui.toggleRoute();"  # the panel is made when it first opens
            "ui.withoutTorButton.click();")

    def click(self, browser, element):
        browser.chrome("Services.wm.getMostRecentWindow('navigator:browser')"
                       ".document.getElementById(args[0]).doCommand();", element)

    def open_without_tor(self):
        self.click_tor_off()
        self.answer(True)
        self.orange = Marionette(ORANGE_PORT)

    def orange_homes(self):
        return glob.glob(os.path.join(self.runtime, "purili-orange-*"))

    @staticmethod
    def wait_for(condition, seconds=40):
        for _ in range(seconds * 5):
            if value := condition():
                return value
            time.sleep(0.2)
        return None

    @staticmethod
    def label(browser):
        return browser.chrome("return Services.wm.getMostRecentWindow('navigator:browser')"
                              ".document.getElementById('purili-adblock').getAttribute('label');")

    def stop(self):
        for browser in (self.orange, self.tor):
            if browser:
                browser.quit()
        if self.launcher:
            try:
                self.launcher.wait(30)
            except subprocess.TimeoutExpired:
                self.launcher.kill()
        self.openbox.kill()
        self.xvfb.kill()
        shutil.rmtree(self.folder, ignore_errors=True)


def grep(folder, text):
    return subprocess.run(["grep", "-rlaF", text, folder], capture_output=True, text=True,
                          check=False).stdout.split("\n")[:-1]


READ_MARKS = "return window.wrappedJSObject ? window.wrappedJSObject.earlier : window.earlier;"
SET_MARKS = """document.cookie = "mark=" + args[0] + "; max-age=999999; path=/";
localStorage.setItem("mark", args[0]);
await caches.open(args[0]).catch(() => {});
return document.cookie;"""


def tor_window(t):
    net = t.net
    t.start_tor_window()
    t.check("Tor window is marked as Tor", t.tor.chrome(
        "return Services.wm.getMostRecentWindow('navigator:browser')"
        ".document.documentElement.getAttribute('purili-mode');") == "tor")
    t.check("Ad blocker is not installed in Tor windows by default", t.tor.chrome(
        "const {AddonManager} = ChromeUtils.importESModule('resource://gre/modules/AddonManager.sys.mjs');"
        "return !(await AddonManager.getAddonByID(args[0]));", UBLOCK))
    t.tor.go(f"https://shop.example/account?token={SECRET}")
    t.check("Test page loads through Tor", net.seen("tor", "shop.example"))
    t.check("Ads load in Tor windows by default", net.seen("tor", "ads.pubmatic.com"))
    t.tor.page(SET_MARKS, SECRET)
    t.tor.go(f"https://shop.example/basket?token={SECRET}")
    t.check("Cookies work inside the Tor window", t.tor.page(READ_MARKS)["storage"] == SECRET)
    t.picture("tor-window")


def tor_adblock(t):
    net, tor = t.net, t.tor

    def switch(on):
        t.click(tor, "purili-adblock")
        time.sleep(1.5)
        if on:
            t.picture("ad-block-panel")
        tor.chrome("const w = Services.wm.getMostRecentWindow('navigator:browser');"
                   "w.document.getElementById('purili-adblock-tor').click();"
                   "w.document.getElementById('purili-adblock-panel').hidePopup();")
        return t.wait_for(lambda: t.label(tor) == ("Ad block on" if on else "Ad block off"))

    net.clear()
    t.check("One switch turns ad blocking on in Tor windows", switch(True), t.label(tor))
    time.sleep(6)
    settings = tor.chrome(
        "const e = WebExtensionPolicy.getByID(args[0]).extension;"
        "const {ExtensionParent} = ChromeUtils.importESModule('resource://gre/modules/ExtensionParent.sys.mjs');"
        "const b = e.views && [...e.views].find(v => v.viewType == 'background');"
        "return {version: e.version, background: !!b, private: e.privateBrowsingAllowed};", UBLOCK)
    t.check("uBlock Origin runs in Tor windows", settings["background"] and settings["private"], settings)
    t.ublock = settings["version"]
    tor.go("https://shop.example/with-blocking")
    time.sleep(3)
    hosts = set(net.tor_hosts)
    t.check("Ads are blocked in Tor windows once switched on",
            net.seen("tor", "shop.example") and not net.seen("tor", "ads.pubmatic.com"), hosts)
    t.check("The first-party script hidden behind a tracker name still goes through Tor",
            net.seen("tor", "metrics.shop.example"), hosts)
    t.check("Block lists are not downloaded by each user",
            hosts <= {"shop.example", "metrics.shop.example"}, hosts)
    t.check("Ad blocking in Tor windows makes no name lookups", not net.lookups, net.lookups)
    t.check("Ad blocking in Tor windows sends nothing outside Tor", not net.packets, net.packets)

    t.check("uBlock Origin's own button is hidden in Tor windows", tor.chrome(
        "const w = Services.wm.getMostRecentWindow('navigator:browser');"
        "const all = [...w.document.querySelectorAll(`[data-extensionid='${args[0]}']`)];"
        "return all.length > 0 && all.every(e => w.getComputedStyle(e).display === 'none');", UBLOCK))

    # Undo the first protection on purpose. The second one must still hold.
    result = tor.chrome(
        "const uri = Services.io.newURI('https://metrics.shop.example');"
        "try { const r = await new Promise((ok, no) => Services.dns.asyncResolve("
        "'metrics.shop.example', 0, 0, null, {onLookupComplete: (a, b, s) => s ? no(s) : ok('found')},"
        "Services.tm.mainThread, {})); return r; } catch (e) { return 'refused ' + e; }")
    time.sleep(1)
    t.check("Even a direct name lookup in the Tor browser is refused",
            str(result).startswith("refused") and not net.lookups, (result, net.lookups))
    stored = tor.chrome(
        "const {ExtensionStorageIDB: S} = ChromeUtils.importESModule("
        "'resource://gre/modules/ExtensionStorageIDB.sys.mjs');"
        "const db = await S.open(S.getStoragePrincipal(WebExtensionPolicy.getByID(args[0]).extension));"
        "return await db.get(null);", UBLOCK)
    t.check("Everyone gets the same fixed block lists", sorted(stored.get("selectedFilterLists", [])) == LISTS,
            stored.get("selectedFilterLists"))
    settings = dict(tor.chrome(
        "const path = PathUtils.join(Services.dirsvc.get('XREUserNativeManifests', Ci.nsIFile).path,"
        "'managed-storage', args[0] + '.json');"
        "return (await IOUtils.readJSON(path)).data.userSettings;", UBLOCK))
    t.check("Lookups by the ad blocker, list updates and its menu are off in Tor windows",
            [settings.get(k) for k in ("cnameUncloakEnabled", "autoUpdate", "contextMenuEnabled")]
            == ["false"] * 3,
            settings)

    net.clear()
    t.check("The switch turns ad blocking off again", switch(False))
    tor.go("https://shop.example/without-blocking")
    t.wait_for(lambda: net.seen("tor", "ads.pubmatic.com"), 5)
    t.check("Ads load again after switching off", net.seen("tor", "ads.pubmatic.com"))
    t.check("The extension is gone after switching off", tor.chrome(
        "return !WebExtensionPolicy.getByID(args[0]);", UBLOCK))
    t.check("Nothing at all left the Tor window outside Tor", not net.lookups and not net.packets,
            (net.lookups, net.packets))


def tor_adblock_restart(t):
    """Ad blocking left on in Tor windows, over a restart."""
    net = t.net
    t.tor.chrome("Services.prefs.setBoolPref('purili.adblock.tor', true);")
    t.tor.quit()
    t.launcher.wait(30)
    t.start_tor_window()
    t.wait_for(lambda: t.label(t.tor) == "Ad block on")
    net.clear()
    t.tor.go("https://shop.example/")
    time.sleep(2)
    t.check("Ad blocking stays on after a restart", net.seen("tor", "shop.example")
            and not net.seen("tor", "ads.pubmatic.com"), net.tor_hosts)
    t.check("Its Tor settings still apply after a restart", net.seen("tor", "metrics.shop.example"))
    t.check("After a restart it still makes no lookups or direct connections",
            not net.lookups and not net.packets, (net.lookups, net.packets))
    t.tor.quit()
    t.launcher.wait(30)
    t.check("The ad blocker keeps no record of visited sites", not grep(t.profile, "shop.example"),
            grep(t.profile, "shop.example"))
    t.tor = None


def handoff(t):
    net = t.net
    t.tor.go(f"https://shop.example/account?token={SECRET}")
    net.clear()
    t.click_tor_off()
    window = t.dialog()
    time.sleep(1)
    t.picture("confirmation")
    t.check("Turning Tor off asks first", window)
    t.answer(False)
    time.sleep(2)
    t.check("“Keep using Tor” opens nothing", not t.orange_homes() and not net.lookups, t.orange_homes())

    t.open_without_tor()
    t.wait_for(lambda: net.seen("direct", "shop.example"))
    time.sleep(3)
    t.picture("window-without-tor")
    orange, first = t.orange, net.seen("direct", "shop.example")
    t.check("The site opens directly in the window without Tor", first)
    t.check("The recorder does see direct traffic and lookups",
            "shop.example" in net.lookups and ("tcp", DIRECT, 443) in net.packets,
            (net.lookups, net.packets[:5]))
    route, host, path, headers = first[0]
    t.check("Only the site's address carries over", path == "/", path)
    t.check("No cookie or referrer carries over",
            not {"cookie", "referer", "authorization"} & {h.lower() for h in headers}, headers)
    t.check("The site finds no stored data", orange.page(READ_MARKS) == {"cookie": "", "storage": None})
    t.check("The ad blocker works from the first page", not net.seen("direct", "ads.pubmatic.com")
            and "ads.pubmatic.com" not in net.lookups, net.lookups)
    t.check("Trackers hidden behind a site's own name are blocked without Tor",
            not net.seen("direct", "metrics.shop.example"))
    t.check("The window without Tor is orange and says so", orange.chrome(
        "const w = Services.wm.getMostRecentWindow('navigator:browser');"
        "return w.document.documentElement.getAttribute('purili-mode') + '|' +"
        "w.document.getElementById('purili-real-ip').textContent + '|' +"
        "w.getComputedStyle(w.document.getElementById('navigator-toolbox')).backgroundColor;")
        == "without-tor|Sites see your real IP|rgb(255, 154, 92)")
    allowed = {"shop.example", "metrics.shop.example"}
    t.extra = sorted(set(net.lookups) - allowed)
    t.check("The window without Tor contacts nobody but the site", not t.extra, t.extra)
    t.check("Back and history are empty", orange.page("return history.length;") == 1)
    home, = t.orange_homes()
    t.check("No trace of the Tor page in the other copy's files", not grep(home, SECRET), grep(home, SECRET))
    trace = []
    for process in glob.glob("/proc/[0-9]*"):
        try:
            with open(process + "/environ", "rb") as file:
                environ = file.read()
            with open(process + "/cmdline", "rb") as file:
                command = file.read()
        except OSError:
            continue
        if b"PURILI_MODE=without-tor" in environ and (
                b"shop.example" in environ + command or SECRET.encode() in environ + command):
            trace.append(command)
    t.check("The address is not visible in the process list", not trace, trace)
    t.check("The window without Tor can't see the Tor profile or its request socket", orange.chrome(
        "for (const path of args[0]) { if ((await IOUtils.getChildren(path)).length) { return false; } }"
        "return true;", t.hidden()))


def no_way_back(t):
    net, orange, tor = t.net, t.orange, t.tor
    orange.page(SET_MARKS, "ORANGE-mark")
    orange.go("https://shop.example/orange-page")
    t.check("Cookies work inside the window without Tor", orange.page(READ_MARKS)["storage"] == "ORANGE-mark")
    net.clear()
    tor.go("https://shop.example/after")
    t.check("Data from the window without Tor does not reach Tor tabs",
            tor.page(READ_MARKS)["storage"] == SECRET
            and not any("ORANGE" in str(r[3]) for r in net.seen("tor", "shop.example")))
    t.check("Using Tor beside the other window sends nothing outside Tor",
            not net.seen("direct", "shop.example") and not net.lookups, net.lookups)

    net.clear()
    count = len(tor.call("WebDriver:GetWindowHandles"))
    tor.chrome("Services.prefs.setBoolPref('dom.disable_open_during_load', false);")
    tor.page("document.getElementById('link').click();")
    t.wait_for(lambda: net.seen("tor", "other.example"), 15)
    t.check("Links in Tor tabs stay in the Tor window", net.seen("tor", "other.example")
            and not net.seen("direct", "other.example")
            and len(tor.call("WebDriver:GetWindowHandles")) == count + 1)
    time.sleep(2)  # let the Tor tab finish
    net.clear()
    orange.chrome("Services.prefs.setBoolPref('dom.disable_open_during_load', false);")
    orange.page("document.getElementById('link').click();")
    t.wait_for(lambda: net.seen("direct", "other.example"), 15)
    t.check("Links without Tor stay in the orange window", net.seen("direct", "other.example")
            and not net.seen("tor", "other.example"), [r[:3] for r in net.requests])
    t.check("Tor window has no trace of the other window", not grep(t.profile, "ORANGE-mark"),
            grep(t.profile, "ORANGE-mark"))

    net.clear()
    onion = "duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion"
    try:
        orange.go(f"https://{onion}/")
        opened = True
    except RuntimeError as error:
        opened = str(error)
    time.sleep(2)
    t.check(".onion sites don't open without Tor, and are never looked up",
            opened is not True and not any("onion" in n for n in net.lookups), (opened, net.lookups))


def closing(t):
    net = t.net
    t.open_without_tor()
    t.wait_for(lambda: net.seen("direct", "shop.example"))
    time.sleep(1)
    t.orange.page(SET_MARKS, "ORANGE-mark")
    home, = t.orange_homes()
    t.orange.quit()
    t.check("Closing the window without Tor erases its files",
            t.wait_for(lambda: not os.path.exists(home), 20))
    t.tor.go("https://shop.example/")
    net.clear()
    t.open_without_tor()
    t.wait_for(lambda: net.seen("direct", "shop.example"))
    time.sleep(2)
    t.check("Cookies are gone when it opens again", t.orange.page(READ_MARKS) == {"cookie": "", "storage": None})
    t.orange.quit()
    t.orange = None
    t.tor.quit()
    t.launcher.wait(30)
    t.check("Closing the Tor window leaves nothing about the visit on disk",
            not grep(t.profile, SECRET) and not grep(t.profile, "shop.example"),
            grep(t.profile, "shop.example"))
    net.clear()
    t.start_tor_window()
    t.tor.go("https://shop.example/")
    t.check("Cookies are gone when Tor opens again", t.tor.page(READ_MARKS) == {"cookie": "", "storage": None})


PARTS = {"adblock": (tor_window, tor_adblock, tor_adblock_restart), "handoff": (tor_window, handoff, no_way_back),
         "closing": (tor_window, closing)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("browser")
    parser.add_argument("xpi")
    parser.add_argument("results")
    parser.add_argument("--part", choices=PARTS, required=True)
    parser.add_argument("--unsigned", action="store_true", help="the xpi has no Mozilla signature")
    parser.add_argument("--wall", help="purili-wall program: test behind the real network wall")
    options = parser.parse_args()
    os.makedirs(options.results, exist_ok=True)
    if options.wall:
        from wall_suite import WallSuite as suite_class
    else:
        suite_class = Suite
    suite = suite_class(options)
    try:
        for step in PARTS[options.part]:
            print(f"-- {step.__name__}", flush=True)
            step(suite)
    except Exception as error:
        suite.picture("failure")
        subprocess.run(f"ps -ef; ls -laR {suite.runtime}", shell=True, stdout=suite.log, check=False)
        suite.check(f"{step.__name__} ran to the end", False, repr(error))
        raise
    finally:
        suite.stop()
        failed = [r for r in suite.results if not r["passed"]]
        with open(os.path.join(options.results, "results.json"), "w", encoding="utf-8") as file:
            json.dump({"ublock_origin": getattr(suite, "ublock", None), "signed": not options.unsigned,
                       "checks": suite.results}, file, indent=1, ensure_ascii=False)
        print(f"\n{len(suite.results) - len(failed)} of {len(suite.results)} checks passed")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
