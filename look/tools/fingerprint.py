#!/usr/bin/env python3
"""Compare what a website can detect in Purili and in the original Tor Browser.

  fingerprint.py STOCK_DIR PURILI_DIR

Exits 1 on any difference. Runs with a pretend Tor, so it needs no network.
JOBS sets how many browsers run at the same time.
"""
import http.server, os, ssl, subprocess, sys, tempfile, threading, time, zipfile
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from drive import TB, level_prefs

# Screen size, and what is special about the window:
#   ""         an ordinary start
#   "first"    the very first start, with Tor Browser's language message
#   "second"   a second window
#   "maximised"
#   "safer"    the security level Safer. At Safest websites can't run scripts.
CASES = [((1024, 768), ""), ((1200, 800), ""), ((1280, 720), ""), ((1366, 768), ""), ((1440, 900), ""),
         ((1536, 864), ""), ((1600, 900), ""), ((1680, 1050), ""), ((1920, 1080), ""), ((2560, 1440), ""),
         ((1200, 800), "first"), ((1366, 768), "first"), ((1536, 864), "first"), ((1920, 1080), "first"),
         ((1366, 768), "second"), ((1920, 1080), "second"),
         ((1366, 768), "maximised"), ((1600, 900), "maximised"), ((1920, 1080), "maximised"),
         ((1920, 1080), "safer")]
PAGE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "probe.html"), "rb").read()


def serve():
    seen = {}
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/probe"):
                seen[self.path] = [(k, v) for k, v in self.headers.items() if k != "Host"]
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(PAGE)
        def log_message(self, *a): pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    # Safer blocks scripts on sites without a secure connection.
    folder = tempfile.mkdtemp()
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=127.0.0.1",
                    "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", f"{folder}/key", "-out", f"{folder}/cert"], check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{folder}/cert", f"{folder}/key")
    secure = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    secure.socket = context.wrap_socket(secure.socket, server_side=True)
    threading.Thread(target=secure.serve_forever, daemon=True).start()
    return {"http": s.server_port, "https": secure.server_port}, seen


def changed_files(stock, purili):
    """Addresses of all built-in files that differ between the two browsers."""
    packages = {"browser/omni.ja": {"chrome/browser/content/browser/": "chrome://browser/content/", "chrome/browser/content/branding/": "chrome://branding/content/", "chrome/browser/content/purili/": "chrome://purili/content/", "chrome/browser/skin/classic/browser/": "chrome://browser/skin/"},
                "omni.ja": {"chrome/toolkit/content/global/": "chrome://global/content/", "chrome/toolkit/skin/classic/global/": "chrome://global/skin/"}}
    urls = ["chrome://branding/content/about-logo.png", "chrome://browser/content/nothing.svg", "chrome://browser/skin/menu.svg",
            "chrome://browser/content/abouttor/aboutTor.html", "chrome://browser/content/torconnect/aboutTorConnect.html",
            "chrome://browser/content/abouttor/aboutTor.css", "chrome://browser/content/abouttor/dax-logo.svg",
            "chrome://global/content/search/base-browser-search-engines.json", "chrome://global/content/search/base-browser-search-engine-icons.json",
            "resource:///chrome/browser/content/purili/icon-route.svg", "resource://app/chrome/browser/content/purili/icon-route.svg",
            "resource:///localization/en-US/browser/purili.ftl", "resource:///defaults/preferences/purili.js", "resource://gre/localization/en-US/toolkit/global/tor-browser.ftl"]
    for jar, prefixes in packages.items():
        with zipfile.ZipFile(f"{stock}/Browser/{jar}") as a, zipfile.ZipFile(f"{purili}/Browser/{jar}") as b:
            old = set(a.namelist())
            for n in b.namelist():
                if n in old and a.read(n) == b.read(n):
                    continue
                for path, url in prefixes.items():
                    if n.startswith(path):
                        urls.append(url + n[len(path):])
    return sorted(set(urls))


def run(job):
    label, root, case, display, port, files = job
    size, kind = case
    prefs = {"purili.security_level.asked": True, "network.proxy.type": 0, "network.proxy.allow_hijacking_localhost": False,
             "browser.tabs.inTitlebar": 1, "intl.language_notification.shown": kind != "first"}
    if kind == "safer":
        prefs.update(level_prefs("safer"))
    t = TB(root, display, size, prefs=prefs)
    try:
        t.chrome_async("""const cb=arguments[0]; const {TorConnect}=ChromeUtils.importESModule("moz-src:///toolkit/modules/TorConnect.sys.mjs"); TorConnect.beginBootstrapping(); setTimeout(cb,3500)""")
        if kind == "second":
            t.chrome("OpenBrowserWindow()")
            time.sleep(3)
            t.d.switch_to.window(t.d.window_handles[-1])
        elif kind == "maximised":
            t.chrome("window.maximize()")
        path = f"/probe-{label}-{size[0]}-{kind}"
        scheme = "https" if kind == "safer" else "http"
        t.d.get(f"{scheme}://127.0.0.1:{port[scheme]}{path}")
        time.sleep(1.5)
        t.d.set_script_timeout(60)
        return label, case, path, t.d.execute_async_script("const cb=arguments[1]; collect(arguments[0]).then(cb)", files)
    finally:
        t.close()


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    stock, purili = sys.argv[1:]
    port, seen = serve()
    files = changed_files(stock, purili)
    jobs = [(label, root, case, 60 + i * 2 + j, port, files if case == ((1920, 1080), "") else [])
            for i, case in enumerate(CASES) for j, (label, root) in enumerate((("stock", stock), ("purili", purili)))]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 6))) as pool:
        results = {(l, c): dict(r, headers=seen[p]) for l, c, p, r in pool.map(run, jobs)}
    bad = 0
    for case in CASES:
        a, b = results["stock", case], results["purili", case]
        (w, h), kind = case
        print(f"{w}x{h} {kind:9} page area: Tor Browser {a['sizes'][0]}x{a['sizes'][1]}, Purili {b['sizes'][0]}x{b['sizes'][1]}")
        for key in a:
            if a[key] == b[key]:
                continue
            bad += 1
            if key == "globals":
                print("  DIFFERENT globals", sorted(set(a[key].split(",")) ^ set(b[key].split(","))))
            elif isinstance(a[key], dict):
                for k in a[key].keys() | b[key].keys():
                    if a[key].get(k) != b[key].get(k):
                        print("  DIFFERENT", key, k, a[key].get(k), "->", b[key].get(k))
            else:
                print("  DIFFERENT", key, a[key], "->", b[key])
    probe = results["purili", ((1920, 1080), "")]
    broken = [k for k, v in probe.items() if isinstance(v, str) and v.startswith("threw")]
    print(len(CASES), "situations;", len(probe), "groups of answers in each;", len(broken), "groups that gave an error in both browsers:", *broken)
    print(len(files), "built-in files tried, of which a website could load:")
    for u, v in sorted(probe["files"].items()):
        if v.startswith("loaded"):
            print("  ", u, v)
        if "/purili/" in u and v != "error":
            bad += 1
            print("  DIFFERENT a website can load", u)
    print("FAILED: a website can tell them apart" if bad else "PASSED: no difference found")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
