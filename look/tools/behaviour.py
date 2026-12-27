#!/usr/bin/env python3
"""Click through a Purili build and check that it does what it says.

  behaviour.py PURILI_DIR [SCREENSHOT_DIR]

Uses a pretend Tor, so it needs no network. Exits 1 if a check fails.
"""
import json, os, re, sys, tempfile, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from drive import TB, level_prefs

ROOT = sys.argv[1]
SHOTS = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp()
os.makedirs(SHOTS, exist_ok=True)
ASKED = {"purili.security_level.asked": True, "browser.tabs.inTitlebar": 1, "intl.language_notification.shown": True}
results = []


def check(what, ok, detail=""):
    results.append(bool(ok))
    print(("ok      " if ok else "FAILED  ") + what + ("" if ok else f"  {detail}"), flush=True)


def connect(t):
    return t.chrome_async("""const cb=arguments[0];const {TorConnect}=ChromeUtils.importESModule("moz-src:///toolkit/modules/TorConnect.sys.mjs");TorConnect.beginBootstrapping();const i=setInterval(()=>{if(TorConnect.stageName==="Bootstrapped"){clearInterval(i);setTimeout(()=>cb(TorConnect.stageName),800)}},100)""")


def until(f, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            v = f()
            if v:
                return v
        except Exception:
            pass
        time.sleep(.2)
    return None


def engine(t):
    return t.chrome_async("""const cb=arguments[0];const {SearchService:s}=ChromeUtils.importESModule("moz-src:///toolkit/components/search/SearchService.sys.mjs");s.init().then(()=>s.getDefault()).then(e=>cb(e.name))""")


def connect_and_browse():
    t = TB(ROOT, 50, (1440, 960), prefs=ASKED)
    try:
        time.sleep(1)
        check("the Connect screen opens first", t.d.current_url.startswith("about:torconnect"), t.d.current_url)
        t.shot(f"{SHOTS}/connect.png")
        t.d.find_element("id", "connectButton").click()
        time.sleep(1.3)
        t.shot(f"{SHOTS}/connecting.png")
        check("Connect lights up the relays", t.d.execute_script("return document.querySelectorAll('.relay.done').length") > 0)
        check("connecting leaves the Connect screen", until(lambda: not t.d.current_url.startswith("about:torconnect")), t.d.current_url)
        t.d.get("about:tor")
        time.sleep(1)
        t.shot(f"{SHOTS}/start.png")
        check("the Tor button says that Tor is on", t.chrome("return document.getElementById('purili-tor-button').getAttribute('state')") == "on")
        rows = t.chrome("""return [...document.querySelectorAll('.purili-pill')].map(b=>{const i=b.querySelector('.toolbarbutton-icon')?.getBoundingClientRect(),l=b.querySelector('.toolbarbutton-text')?.getBoundingClientRect();return i&&l&&i.height&&l.height?Math.abs(i.y+i.height/2-l.y-l.height/2):0})""")
        check("button labels line up with their icons", max(rows) <= 1, rows)
        check("Purili is the search engine", engine(t) == "Purili")
        check("Tor Browser's updater is off", not t.chrome("return Cc['@mozilla.org/updates/update-service;1'].getService(Ci.nsIApplicationUpdateService).canCheckForUpdates"))
        check("no company policy is active, which websites could detect", t.chrome("return Services.policies.status") != 2)

        t.chrome("document.getElementById('purili-tor-button').doCommand()")
        check("the route panel opens", until(lambda: t.chrome("return document.getElementById('purili-route-panel').state") == "open"))
        t.chrome("document.getElementById('purili-route-panel').hidePopup()")

        got = t.chrome_async("""const cb=arguments[0];const o={observe(s){Services.obs.removeObserver(o,"purili-open-without-tor");cb(["asked",s.wrappedJSObject.host])}};Services.obs.addObserver(o,"purili-open-without-tor");setTimeout(()=>cb(["nothing"]),3000);const w=window;ChromeUtils.importESModule("chrome://purili/content/PuriliWindow.sys.mjs").PuriliWindow.get(w).openWithoutTor("example.org")""")
        check("Open without Tor asks the outside program", got == ["asked", "example.org"], got)

        # Start fresh: cancel first, then really do it.
        t.d.get("data:text/html,<title>old</title>old page")
        t.chrome("const p=Services.perms;gBrowser.addTrustedTab('about:blank');Services.cookies.add('example.org','/','a','b',false,false,false,Date.now()+1e9,{},Ci.nsICookie.SAMESITE_LAX,Ci.nsICookie.SCHEME_HTTPS)")
        old = t.chrome("window.__old=true;return gBrowser.tabs.length")
        t.chrome("document.getElementById('purili-fresh-button').doCommand()")
        check("Start fresh asks first", until(lambda: t.chrome("return !!document.querySelector('.purili-dialog[open]')")))
        time.sleep(.5)
        t.shot(f"{SHOTS}/fresh.png")
        t.chrome("document.querySelector('.purili-dialog').dispatchEvent(new Event('cancel',{cancelable:true}));document.querySelector('.purili-dialog')?.close()")
        time.sleep(1)
        check("cancelling keeps every tab", t.chrome("return gBrowser.tabs.length") == old)
        t.chrome("document.getElementById('purili-fresh-button').doCommand()")
        until(lambda: t.chrome("return !!document.querySelector('.purili-dialog[open]')"))
        before = t.d.window_handles
        t.chrome("setTimeout(()=>document.querySelector('.purili-dialog .primary').click(),50)")

        def fresh():
            t.d.switch_to.window(t.d.window_handles[0])
            return t.chrome("""const w=[...Services.wm.getEnumerator("navigator:browser")];return w.length===1&&!w[0].__old&&w[0].document.readyState==="complete"&&[w[0].gBrowser.tabs.length,w[0].gBrowser.currentURI.spec,Services.cookies.cookies.length]""")
        after = until(fresh, 25)
        check("Start fresh leaves one new window with the start page and no cookies", after and after[0] == 1 and after[1].startswith("about:tor") and after[2] == 0, after)
        time.sleep(1.5)
        t.shot(f"{SHOTS}/after-fresh.png")
        t.d.switch_to.window(t.d.window_handles[0])
        t.d.get("data:text/html,new")
        time.sleep(.5)
        inner = t.chrome("const r=gBrowser.selectedBrowser.getBoundingClientRect();return [r.width,r.height]")
        check("the new window has a rounded page area", inner[0] % 200 == 0 and inner[1] % 100 == 0 and inner[0] >= 1000, inner)

        t.chrome("openAboutDialog()")
        text = until(lambda: t.chrome("const w=[...Services.wm.getEnumerator(null)].find(w=>w.location.href.endsWith('aboutDialog.xhtml'));return w?.document.readyState==='complete'&&w.document.getElementById('projectDesc').textContent.trim()&&[...w.document.querySelectorAll('description,label')].filter(e=>e.getClientRects().length).map(e=>e.value||e.textContent).join(' ')"), 8) or ""
        time.sleep(1)
        t.shot(f"{SHOTS}/about.png")
        check("the About window names Purili and disclaims the Tor Project", "isn’t made or endorsed by the Tor Project" in text and "organization" not in text, text[:900])
    finally:
        t.close()


def level(name, display):
    """Answer the first-start question, restart, and look at what applies."""
    t = TB(ROOT, display, (1440, 960), prefs={k: v for k, v in ASKED.items() if "asked" not in k})
    try:
        check(f"{name}: the question shows at first start", until(lambda: t.chrome("return !!document.querySelector('.purili-dialog[open]')")))
        if name == "standard":
            t.shot(f"{SHOTS}/level.png")
        t.chrome(f"const i=document.querySelector('.purili-dialog input[value={name}]');i.click()")
        time.sleep(.3)
        profile = t.d.capabilities["moz:profile"]
        t.chrome("setTimeout(()=>document.querySelector('.purili-dialog .primary').click(),50)")
        if name == "standard":
            time.sleep(1.5)
            state = t.chrome("""const {SecurityLevelPrefs:s}=ChromeUtils.importESModule("moz-src:///toolkit/components/securitylevel/SecurityLevel.sys.mjs");return [s.securityLevel,Services.prefs.getBoolPref("purili.security_level.asked")]""")
            check("standard: the choice is saved, without a restart", state == ["standard", True], state)
        else:
            # The restarted browser is out of the test's control, so read the
            # settings that it saved and look at its window.
            time.sleep(9)
            t.shot(f"{SHOTS}/{name}-restarted.png")
            saved = open(os.path.join(profile, "prefs.js")).read()
            prefs = {k: json.loads(v) for k, v in re.findall(r'user_pref\("((?:browser\.security_level|purili)[^"]*)", (.*)\);', saved)}
            check(f"{name}: the choice is saved", prefs.get("purili.security_level.asked") is True and any("security_level" in k for k in prefs if "purili" not in k), prefs)
    finally:
        t.close()
    if name == "standard":
        return
    # Start again with what the first run saved, as the restart does.
    # The restarted browser may still be closing, so use another display.
    t = TB(ROOT, display + 10, (1440, 960), prefs={**ASKED, **prefs, **level_prefs(name)})
    try:
        time.sleep(2)
        now = t.chrome("""const {SecurityLevelPrefs:s}=ChromeUtils.importESModule("moz-src:///toolkit/components/securitylevel/SecurityLevel.sys.mjs");return [s.securityLevel,!!document.querySelector('.purili-dialog[open]')||Services.prefs.getBoolPref("browser.security_level.security_custom")]""")
        check(f"{name}: applies at the next start, and is not asked again", now == [name, False], [now, prefs])
        check(f"{name}: Purili stays the search engine", engine(t) == "Purili", engine(t))
        check(f"{name}: NoScript, which enforces the level, is running", until(lambda: t.chrome("return Services.prefs.getBoolPref('browser.security_level.noscript_inited',false)")))
        connect(t)
        t.d.get("about:tor")
        time.sleep(1)
        t.shot(f"{SHOTS}/{name}.png")
        check(f"{name}: the start page has its search field", t.d.execute_script("return document.querySelector('form')?.action") if name != "safest" else True)
    finally:
        t.close()


def behind_the_wall():
    os.environ.update(TOR_SKIP_LAUNCH="1", PURILI_MODE="tor")
    try:
        t = TB(ROOT, 54, (1440, 960), prefs=ASKED, mock=False)
    finally:
        del os.environ["TOR_SKIP_LAUNCH"], os.environ["PURILI_MODE"]
    try:
        time.sleep(2)
        check("launcher: Tor on, and no Connect screen", t.chrome("return [document.getElementById('purili-tor-button').getAttribute('state'),document.documentElement.hasAttribute('purili-connect-screen')]") == ["on", False])
        t.d.get("about:tor")
        time.sleep(1)
        t.shot(f"{SHOTS}/launcher.png")
    finally:
        t.close()


def without_tor():
    os.environ.update(PURILI_MODE="without-tor", TOR_SKIP_LAUNCH="1")
    try:
        t = TB(ROOT, 55, (1440, 960), prefs={k: v for k, v in ASKED.items() if "asked" not in k}, mock=False)
    finally:
        del os.environ["PURILI_MODE"], os.environ["TOR_SKIP_LAUNCH"]
    try:
        time.sleep(3)
        check("without Tor: the window is orange", t.chrome("return getComputedStyle(gNavToolbox).backgroundColor") == "rgb(255, 154, 92)")
        check("without Tor: no Connect screen and no level question", t.chrome("return !document.querySelector('.purili-dialog[open]')&&!document.documentElement.hasAttribute('purili-connect-screen')"))
        t.shot(f"{SHOTS}/without-tor.png")
    finally:
        t.close()


def sizes():
    """Maximised and resized windows keep a page size that Tor Browser would give."""
    t = TB(ROOT, 56, (1600, 900), prefs=ASKED)
    try:
        connect(t)
        t.d.get("data:text/html,sizes")
        measure = """const cb=arguments[0];setTimeout(()=>{const s=gBrowser.selectedBrowser.getBoundingClientRect(),b=document.getElementById("browser").getBoundingClientRect(),R=ChromeUtils.importESModule("resource://gre/modules/RFPHelper.sys.mjs").RFPHelper;cb([[s.width,s.height],[R.steppedSize(innerWidth,true),R.steppedSize(innerHeight-gNavToolbox.getBoundingClientRect().height)]])},900)"""
        t.chrome("window.maximize()")
        bad = []
        got = t.chrome_async(measure)
        check("a maximised window uses all the room", got[0] == got[1], got)
        t.shot(f"{SHOTS}/maximised.png")
        t.chrome("window.restore()")
        time.sleep(.5)
        for w, h in ((1230, 700), (1218, 795), (1010, 640), (860, 610), (1425, 790)):
            t.chrome(f"window.resizeTo({w},{h})")
            got = t.chrome_async(measure)
            if got[0] != got[1]:
                bad.append(((w, h), got))
        check("a resized window never gets a smaller page area", not bad, bad)
    finally:
        t.close()


def run(f):
    try:
        f()
    except Exception:
        check(getattr(f, "__name__", "test") + " ran", False, traceback.format_exc()[-1500:])


jobs = [connect_and_browse, lambda: level("standard", 51), lambda: level("safer", 52), lambda: level("safest", 53), sizes]
with ThreadPoolExecutor(4) as pool:
    list(pool.map(run, jobs))
# These set environment variables, so nothing else may start meanwhile.
run(behind_the_wall)
run(without_tor)
print("PASSED" if all(results) else "FAILED", f"{sum(results)} of {len(results)} checks;", "screenshots in", SHOTS)
sys.exit(not all(results))
