"""The browser tests behind the real network wall, over a private Tor network.

Needs root, tor and tor-gencert. The launcher and browsers run as an ordinary user:

  sudo unshare --net --mount --pid --fork --mount-proc python3 run_browser_tests.py \\
      TOR_BROWSER_DIR UBLOCK_XPI RESULTS_DIR --part handoff --wall PURILI_WALL
"""

import os
import pwd
import shutil
import socket
import subprocess
import sys
import threading

import run_browser_tests as base
from fake_internet import EXIT_DNS
from marionette import Marionette

USER = "tester"
FAST = """TestingV3AuthInitialVotingInterval 10
TestingV3AuthInitialVoteDelay 3
TestingV3AuthInitialDistDelay 3
V3AuthVotingInterval 20
V3AuthVoteDelay 3
V3AuthDistDelay 3
"""


class WallSuite(base.Suite):
    def __init__(self, options):
        super().__init__(options)
        self.wall = os.path.join(self.folder, "purili-wall")
        shutil.copy(options.wall, self.wall)
        self.state = os.path.join(self.folder, "state")
        self.helper = os.path.join(self.folder, "helper")
        shutil.copytree(os.path.join(base.ROOT, "handoff"), self.folder + "/handoff")
        with open(self.helper, "w", encoding="utf-8") as file:
            arguments = " ".join("--orange-argument=" + a for a in base.REMOTE)
            file.write(f'#!/bin/sh\nexec {sys.executable} "{self.folder}/handoff/purili_handoff.py" {arguments}\n')
        os.chmod(self.helper, 0o755)

        # The wall decides the browser's command line, so switch on the remote
        # control in the test copy itself.
        program = os.path.join(self.tb, "Browser", "firefox")
        with open(program, encoding="utf-8") as file:
            text = file.read()
        with open(program, "w", encoding="utf-8") as file:
            file.write(text.replace('firefox.real" "$@"', 'firefox.real" $PURILI_TEST "$@"')
                       .replace("#!/bin/sh\n", "#!/bin/sh\n[ \"$PURILI_MODE\" = tor ] && PURILI_TEST='"
                                + " ".join(base.REMOTE) + "'\n", 1))
        data = os.path.join(self.tb, "Browser", "TorBrowser", "Data", "Browser", "profile.default")
        shutil.copy(os.path.join(self.profile, "user.js"), data)
        self.profile = os.path.join(self.state, "browser-data", "profile.default")

        resolver = os.path.join(self.folder, "exit-resolv.conf")
        with open(resolver, "w", encoding="utf-8") as file:
            file.write(f"nameserver {EXIT_DNS}\n")
        os.chmod(self.folder, 0o755)
        self.network = os.path.join(self.folder, "tor-network")
        testnet = os.path.join(os.path.dirname(options.wall), "tests", "testnet.sh")
        self.testnet = os.path.join(self.folder, "testnet.sh")
        with open(testnet, encoding="utf-8") as file:
            text = file.read()
        # The relays agree on a network map every few minutes. Don't wait for that.
        assert "TestingTorNetwork 1\n" in text
        with open(self.testnet, "w", encoding="utf-8") as file:
            file.write(text.replace("TestingTorNetwork 1\nDataDirectory", "TestingTorNetwork 1\n" + FAST
                                    + "DataDirectory"))
        subprocess.run(["bash", self.testnet, "start", self.network], check=True,
                       env=dict(os.environ, TESTNET_RESOLV=resolver), stdout=self.log, stderr=self.log)
        self.wait_for(lambda: os.path.exists(self.network + "/r3/cached-microdesc-consensus"), 60)
        shutil.copy(self.network + "/client.torrc", self.folder + "/client.torrc")
        os.chmod(self.folder + "/client.torrc", 0o644)
        user = pwd.getpwnam(USER)
        for path in (self.home, self.runtime, self.tb, self.folder + "/handoff"):
            subprocess.run(["chown", "-R", f"{user.pw_uid}:{user.pw_gid}", path], check=True)
        os.mkdir(self.state)
        os.chown(self.state, user.pw_uid, user.pw_gid)

    def hidden(self):
        return [os.path.join(self.state, "browser-data"),
                *(os.path.join(self.runtime, name) for name in os.listdir(self.runtime)
                  if name.startswith("purili-") and os.path.isdir(
                      os.path.join(self.runtime, name, "private")))]

    def start_tor_window(self):
        environment = {name: os.environ[name] for name in ("HOME", "XDG_RUNTIME_DIR", "DISPLAY", "LANG")}
        environment.update(PATH="/usr/local/bin:/usr/bin:/bin", PURILI_BROWSER=self.tb + "/Browser")
        self.launcher = subprocess.Popen(
            ["runuser", "-u", USER, "--", "env", "-i", *(f"{k}={v}" for k, v in environment.items()),
             self.wall, "--no-dialog", "--tor-browser", self.tb, "--state", self.state,
             "--extra-torrc", self.folder + "/client.torrc", "--tor-timeout", "75s",
             "--handoff-helper", self.helper], stdout=self.log, stderr=self.log, cwd="/")
        self.tor = Marionette(base.TOR_PORT, timeout=90, connect=self.connect_inside)

    def connect_inside(self, address, timeout):
        """Connect to the remote control inside the closed network."""
        result = []

        def connect():
            try:
                os.setns(os.open(f"/proc/{self.browser_process()}/ns/net", os.O_RDONLY), os.CLONE_NEWNET)
                result.append(socket.create_connection(address, timeout=timeout))
            except OSError as error:
                result.append(error)
        # setns() changes only the thread that calls it.
        thread = threading.Thread(target=connect)
        thread.start()
        thread.join()
        if isinstance(result[0], OSError):
            raise result[0]
        return result[0]

    @staticmethod
    def browser_process():
        found = subprocess.run(["pgrep", "-f", "^/app/Browser/firefox.real --marionette"], capture_output=True,
                               text=True, check=False).stdout.split()
        if not found:
            raise OSError("the browser is not running yet")
        return found[0]

    def stop(self):
        subprocess.run(["bash", self.testnet, "stop", self.network], check=False)
        super().stop()
