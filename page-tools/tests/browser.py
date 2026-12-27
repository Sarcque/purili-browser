"""Starts a built Purili Browser on a private display and drives it."""
import json
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path


class Browser:
    def __init__(self, root, proxy_port, display=77, prefs=()):
        app = Path(root).resolve() / "Browser"
        self.home = Path(tempfile.mkdtemp(prefix="purili-test-"))
        self.downloads = self.home / "Downloads"
        profile = self.home / "profile"
        self.downloads.mkdir()
        profile.mkdir()
        port = 2900 + display
        settings = {
            "marionette.port": port, "network.proxy.type": 1, "network.proxy.socks": "127.0.0.1",
            "network.proxy.socks_port": proxy_port, "network.proxy.no_proxies_on": "",
            "dom.security.https_only_mode": False, "dom.security.https_only_mode_pbm": False,
            "purili.security_level.asked": True, "browser.download.folderList": 2,
            "browser.download.dir": str(self.downloads), "extensions.torlauncher.start_tor": False, **dict(prefs)}
        (profile / "user.js").write_text(
            "".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in settings.items()))
        self.display = f":{display}"
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        self.programs = [subprocess.Popen(["Xvfb", self.display, "-screen", "0", "1440x1000x24"], **quiet)]
        time.sleep(1)
        env = {**os.environ, "DISPLAY": self.display, "HOME": str(self.home), "GDK_BACKEND": "x11",
               "MOZ_ENABLE_WAYLAND": "0", "MOZ_GTK_TITLEBAR_DECORATION": "client", "TOR_PROVIDER": "mock",
               "LD_LIBRARY_PATH": str(app), "FONTCONFIG_PATH": str(app / "fontconfig"), "FONTCONFIG_FILE": "fonts.conf"}
        env = {k: v for k, v in env.items() if "proxy" not in k.lower()}
        for tool in (["openbox"], ["picom", "--backend", "xrender", "--config", "/dev/null"]):
            self.programs.append(subprocess.Popen(tool, env=env, **quiet))
        self.log = self.home / "log"
        with open(self.log, "wb") as log:
            self.programs.append(subprocess.Popen(
                [app / "firefox.real", "--marionette", "-remote-allow-system-access", "--no-remote", "--profile", profile],
                env=env, stdout=log, stderr=log))
        for _ in range(120):
            try:
                self.s = socket.create_connection(("127.0.0.1", port))
                break
            except OSError:
                time.sleep(0.25)
        self.f, self.n = self.s.makefile("rb"), 0
        self._read()
        self.call("WebDriver:NewSession", {"acceptInsecureCerts": True})

    def _read(self):
        size = b""
        while (c := self.f.read(1)) != b":":
            if not c:
                raise RuntimeError("the browser closed")
            size += c
        return json.loads(self.f.read(int(size)))

    def call(self, name, args=None):
        self.n += 1
        raw = json.dumps([0, self.n, name, args or {}]).encode()
        self.s.sendall(str(len(raw)).encode() + b":" + raw)
        _, _, error, result = self._read()
        if error:
            raise RuntimeError(error)
        return result

    def run(self, script, *args, context="chrome"):
        self.call("Marionette:SetContext", {"value": context})
        out = self.call("WebDriver:ExecuteAsyncScript", {"script":
            "const done = arguments[arguments.length - 1]; const args = arguments;"
            "const $ = s => document.querySelector(s); const sleep = ms => new Promise(r => setTimeout(r, ms));"
            "const until = async (f, ms = 15000) => { for (let i = 0; i < ms / 50; i++) { const v = await f(); if (v) return v; await sleep(50); } throw new Error('waited too long for ' + f); };"
            "(async () => {" + script + "})().then(v => done(v ?? null), e => done('ERROR ' + e + e.stack));",
            "args": list(args), "scriptTimeout": 30000, "newSandbox": True})["value"]
        if isinstance(out, str) and out.startswith("ERROR"):
            raise RuntimeError(out)
        return out

    def page(self, script, *args):
        return self.run(script, *args, context="content")

    def go(self, url):
        self.call("Marionette:SetContext", {"value": "content"})
        self.call("WebDriver:Navigate", {"url": url})

    def mouse(self, *args):
        subprocess.run(["xdotool", *map(str, args)], env={**os.environ, "DISPLAY": self.display}, check=True)

    def picture(self, path):
        subprocess.run(["import", "-display", self.display, "-window", "root", str(path)], check=True)

    def close(self):
        for program in reversed(self.programs):
            program.terminate()
