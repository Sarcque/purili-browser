#!/usr/bin/python3
"""Runs the broker and the orange browser beside the Tor browser.

As the network wall's helper (--handoff-helper), without arguments:
  PURILI_HANDOFF_SOCKET  where to listen for requests from the Tor browser
  PURILI_STATE_DIR       the launcher's data folder
  PURILI_BROWSER         Tor Browser's Browser/ folder, if it is not in there
  PURILI_HIDE            more folders to hide from the orange browser, separated
                         by ":"
The orange browser sees neither the Tor window's data nor any of its sockets.
It runs until SIGTERM, which also closes the orange browser.

Without the wall, for tests:
  purili_handoff.py --browser DIR --hide DIR [--hide DIR ...] -- COMMAND ...
COMMAND starts the Tor browser. It gets PURILI_MODE and PURILI_HANDOFF_SOCKET.
An open orange window then outlives the Tor window.
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import tempfile

from purili_broker import Broker
from purili_orange import OrangeBrowser

CONFIRM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "purili_confirm.py")


class Dialog:
    """Asks the person, in a process of its own."""

    process = None

    def ask(self, site):
        self.process = subprocess.Popen([sys.executable, CONFIRM, site or ""])
        return self.process.wait() == 0

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()


def folders_from_launcher(browser, socket_path, state):
    """Returns the browser folder, and what to hide from the orange browser."""
    browser = os.path.realpath(browser or os.path.join(state, "current", "Browser"))
    # The socket is in a folder of its own, beside the folders with Tor's sockets.
    hide = [os.path.dirname(os.path.dirname(os.path.abspath(socket_path)))]
    for entry in os.scandir(os.path.realpath(state)):
        if entry.is_dir(follow_symlinks=False) and not browser.startswith(entry.path + "/"):
            hide.append(entry.path)
    hide += [path for path in os.environ.get("PURILI_HIDE", "").split(":") if path]
    return browser, hide


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--browser", default=os.environ.get("PURILI_BROWSER"))
    parser.add_argument("--hide", action="append", default=[])
    parser.add_argument("--settings", help="where to keep the ad blocking choice",
                        default=os.path.expanduser("~/.config/purili/settings.json"))
    parser.add_argument("--orange-argument", action="append", default=[], help=argparse.SUPPRESS)
    parser.add_argument("command", nargs="*")
    options = parser.parse_args()
    if options.command and not (options.browser and options.hide):
        parser.error("the browser folder and at least one folder to hide are required")

    # Better no feature than a click that does nothing.
    if subprocess.run([sys.executable, "-c", "import gi; gi.require_version('Gtk', '3.0')"],
                      check=False).returncode:
        sys.exit("purili: GTK 3 for Python is needed to ask before turning Tor off")
    os.makedirs(os.path.dirname(options.settings), exist_ok=True)
    runtime = tempfile.mkdtemp(prefix="purili-broker-", dir=os.environ.get("XDG_RUNTIME_DIR"))
    if options.command:
        browser = options.browser
        from_tor = os.path.join(runtime, "from-tor")
        os.mkdir(from_tor, 0o700)
        request_path = os.path.join(from_tor, "socket")
        hide = options.hide + [from_tor]
    else:
        request_path = os.environ["PURILI_HANDOFF_SOCKET"]
        browser, hide = folders_from_launcher(options.browser, request_path,
                                              os.environ["PURILI_STATE_DIR"])

    dialog = Dialog()
    orange = OrangeBrowser(browser, hide, lambda: broker.window_closed(),
                           extra_arguments=options.orange_argument)
    broker = Broker(request_path, os.path.join(runtime, "to-orange"), dialog.ask, orange.start,
                    options.settings)
    # Turn SIGTERM into a normal exit, so that the orange files are erased.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    broker.start()
    try:
        if not options.command:
            while True:
                signal.pause()
        environment = dict(os.environ, PURILI_MODE="tor", PURILI_HANDOFF_SOCKET=request_path)
        status = subprocess.run(options.command, env=environment, check=False).returncode
        broker.wait_until_closed()
        return status
    finally:
        broker.stop()
        dialog.close()
        orange.stop()
        shutil.rmtree(runtime, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
