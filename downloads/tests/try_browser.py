"""Clicks through downloads in a built Purili Browser and checks what reaches the helper.

  try_browser.py /path/to/purili-browser

Runs the real browser headless with a stand-in helper. No network is used.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


class Marionette:
    def __init__(self, port):
        for _ in range(240):
            try:
                self.s = socket.create_connection(("127.0.0.1", port))
                break
            except OSError:
                time.sleep(0.25)
        self.f, self.n = self.s.makefile("rb"), 0
        self.read()

    def read(self):
        size = b""
        while (c := self.f.read(1)) != b":":
            size += c
        return json.loads(self.f.read(int(size)))

    def call(self, name, args=None):
        self.n += 1
        raw = json.dumps([0, self.n, name, args or {}]).encode()
        self.s.sendall(str(len(raw)).encode() + b":" + raw)
        _, _, error, result = self.read()
        if error:
            raise RuntimeError(error)
        return result

    def run(self, script, *args):
        return self.call("WebDriver:ExecuteAsyncScript", {"script":
            "const done = arguments[arguments.length - 1]; const args = arguments;"
            "(async () => {" + script + "})().then(done, e => done('ERROR ' + e));",
            "args": list(args), "scriptTimeout": 30000, "newSandbox": True})["value"]


def main():
    browser = Path(sys.argv[1]) / "Browser"
    home = Path(tempfile.mkdtemp())
    (home / "Downloads").mkdir()
    (home / "profile").mkdir()
    port = 2899
    (home / "profile" / "user.js").write_text(
        f'user_pref("marionette.port", {port});\nuser_pref("extensions.torlauncher.start_tor", false);\n')
    heard, answers = [], {"now": b"ok\n"}
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(home / "sock"))
    listener.listen()

    def helper():
        while True:
            c, _ = listener.accept()
            with c:
                heard.append(json.loads(c.makefile().readline()))
                c.sendall(answers["now"])
    threading.Thread(target=helper, daemon=True).start()
    env = {**os.environ, "HOME": str(home), "PURILI_DOWNLOADS_SOCKET": str(home / "sock"),
           "PURILI_MODE": "tor", "LD_LIBRARY_PATH": str(browser), "TOR_SKIP_LAUNCH": "1",
           "FONTCONFIG_PATH": str(browser / "fontconfig")}
    log = open(home / "log", "wb")
    run = subprocess.Popen([browser / "firefox.real", "--headless", "--marionette", "-remote-allow-system-access", "--no-remote",
                            "--profile", home / "profile"], env=env, stdout=log, stderr=log)
    failed = 0

    def check(name, got, want):
        nonlocal failed
        good = got == want
        failed += not good
        print("ok  " if good else "FAIL", name, "" if good else f"\n     got  {got}\n     want {want}")
    try:
        m = Marionette(port)
        m.call("WebDriver:NewSession", {"capabilities": {}})
        m.call("Marionette:SetContext", {"value": "chrome"})
        setup = """
          const { Downloads } = ChromeUtils.importESModule("resource://gre/modules/Downloads.sys.mjs");
          const { DownloadsCommon } = ChromeUtils.importESModule("moz-src:///browser/components/downloads/DownloadsCommon.sys.mjs");
          window.alerts = window.alerts || [];
          if (!window.realPrompt) { window.realPrompt = Services.prompt;
            Services.prompt = { alert: (_w, _t, text) => window.alerts.push(text) }; }
          const make = async path => { await IOUtils.writeUTF8(path, "x");
            const d = await Downloads.createDownload({ source: "https://example.com/x", target: path });
            d.succeeded = true; d.stopped = true; return d; };
          const pause = () => new Promise(r => setTimeout(r, 1200));
        """
        inside, outside = str(home / "Downloads" / "a b.odt"), str(home / "tmp.odt")
        result = m.run(setup + "const d = await make(args[0]); await DownloadsCommon.openDownload(d); await pause();", inside)
        check("open a saved download", (result, heard[-1:]),
              (None, [{"action": "open", "place": "downloads", "path": "a b.odt"}]))
        m.run(setup + "const d = await make(args[0]); d.launchWhenSucceeded = true; await d.launch(); await pause();", outside)
        check("open without saving", heard[-1:], [{"action": "open", "place": "temp", "path": "tmp.odt"}])
        check("a copy is waiting for the helper", (home / "Downloads/.purili-opening/tmp.odt").exists(), True)
        m.run(setup + "const d = await make(args[0]); await d.showContainingDirectory(); await pause();", inside)
        check("show in folder, about:downloads", heard[-1:], [{"action": "show", "place": "downloads", "path": "a b.odt"}])
        heard.clear()
        m.run(setup + "DownloadsCommon.showDownloadedFile(new FileUtils.File(args[0])); await pause();", inside)
        check("show in folder, panel", heard[-1:], [{"action": "show", "place": "downloads", "path": "a b.odt"}])
        check("no message while all is well", m.run(setup + "return window.alerts"), [])
        answers["now"] = b"busy\n"
        m.run(setup + "const d = await make(args[0]); await d.launch(); await pause();", outside)
        check("busy is explained", "already waiting" in str(m.run(setup + "return window.alerts.at(-1)")), True)
        check("the waiting copy is removed", (home / "Downloads/.purili-opening/tmp.odt").exists(), False)
        listener.close()
        (home / "sock").unlink()
        m.run(setup + "const d = await make(args[0]); await d.launch(); await pause();", inside)
        check("no helper means nothing opens", "isn’t running" in str(m.run(setup + "return window.alerts.at(-1)")), True)
        heard.clear()
        m.call("Marionette:SetContext", {"value": "content"})
        m.call("WebDriver:Navigate", {"url": "data:text/html,hi"})
        check("a page can't load our script", m.run(
            "return await new Promise(r => { const s = document.createElement('script'); s.type = 'module';"
            "s.src = 'chrome://purili/content/downloads/PuriliDownloads.sys.mjs';"
            "s.onload = () => r('loaded'); s.onerror = () => r('blocked'); document.head.append(s); })"), "blocked")
    finally:
        run.terminate()
        run.wait(20)
        print("browser log:", home / "log")
    sys.exit(1 if failed else 0)


main()
