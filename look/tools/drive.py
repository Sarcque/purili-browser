"""Start a Tor Browser build with geckodriver on its own Xvfb display."""
import os, socket, subprocess, tempfile, time
from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

def level_prefs(level):
    """Settings of a browser that has restarted into a security level.

    The same values as kSecuritySettings in Tor Browser's SecurityLevel.sys.mjs.
    """
    if level == "standard":
        return {}
    return {"browser.security_level.security_slider": {"safest": 1, "safer": 2}[level],
            "javascript.options.ion": False, "javascript.options.baselinejit": False, "javascript.options.native_regexp": False,
            "mathml.disabled": True, "gfx.font_rendering.graphite.enabled": False,
            "gfx.font_rendering.opentype_svg.enabled": False, "svg.disabled": level == "safest"}

class TB:
    def __init__(self, root, display, size=(1440, 960), prefs=None, mock=True, marionette_port=None):
        self.browser = os.path.join(root, "Browser")
        self.disp = f":{display}"
        if self.screen_answers(display):
            raise RuntimeError(f"display {self.disp} is already in use")
        self.x = subprocess.Popen(["Xvfb", self.disp, "-screen", "0", f"{size[0]}x{size[1]}x24"], stderr=subprocess.DEVNULL)
        self.wait_for_screen(display)
        self.wm = subprocess.Popen(["openbox"], env={**os.environ, "DISPLAY": self.disp}, stderr=subprocess.DEVNULL)
        self.comp = subprocess.Popen(["picom", "--backend", "xrender", "--config", "/dev/null"], env={**os.environ, "DISPLAY": self.disp}, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
        home = tempfile.mkdtemp(prefix="tbhome")
        env.update(DISPLAY=self.disp, HOME=home, MOZ_ENABLE_WAYLAND="0", GDK_BACKEND="x11", MOZ_GTK_TITLEBAR_DECORATION="client",
                   LD_LIBRARY_PATH=f"{self.browser}:{self.browser}/TorBrowser/Tor",
                   FONTCONFIG_PATH=f"{self.browser}/fonts", FONTCONFIG_FILE="fonts.conf")
        if mock: env["TOR_PROVIDER"] = "mock"
        o = Options()
        o.binary_location = os.path.join(self.browser, "firefox.real")
        o.accept_insecure_certs = True  # only the tests' own pages are opened
        o.add_argument("-remote-allow-system-access")
        # Test browsers leave out built-in add-ons, but NoScript is what blocks
        # scripts at the higher security levels.
        o.set_preference("extensions.installDistroAddons", True)
        o.set_preference("extensions.enabledScopes", 5)
        for k, v in (prefs or {}).items(): o.set_preference(k, v)
        port = 4400 + display
        s = Service(os.environ.get("GECKODRIVER", "geckodriver"), port=port, env=env, log_output=f"/tmp/gd{display}.log",
                    service_args=["--allow-system-access"])
        try:
            self.d = webdriver.Firefox(options=o, service=s)
        except Exception:
            self.close(); raise
        self.d.set_script_timeout(30)
    def screen_answers(self, display):
        """Whether an X server answers. The socket file alone proves nothing,
        because a killed Xvfb leaves it behind."""
        with socket.socket(socket.AF_UNIX) as s:
            try:
                s.connect(f"/tmp/.X11-unix/X{display}")
                return True
            except OSError:
                return False
    def wait_for_screen(self, display):
        end = time.time() + 30
        while not self.screen_answers(display):
            if self.x.poll() is not None or time.time() > end:
                self.x.kill()
                raise RuntimeError(f"Xvfb did not start on {self.disp}, status {self.x.poll()}")
            time.sleep(.05)
    def chrome(self, js, *a):
        with self.d.context("chrome"): return self.d.execute_script(js, *a)
    def chrome_async(self, js, *a):
        with self.d.context("chrome"): return self.d.execute_async_script(js, *a)
    def shot(self, path):
        subprocess.run(["import", "-display", self.disp, "-window", "root", path], check=True)
    def close(self):
        try: self.d.quit()
        except Exception: pass
        self.comp.kill(); self.wm.kill(); self.x.kill()
