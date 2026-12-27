"""The only link between Purili's Tor windows and its windows without Tor.

It runs outside both browsers. A Tor window can ask for one thing: "open this
site without Tor". The broker checks the address, asks the person in its own
dialog, and only then passes the address on. The browser never gets to answer
the question itself, so neither a web page nor a hacked Tor window can switch
Tor off silently.

Two Unix sockets, readable only by this user:

  request socket (given to the Tor browser)
      -> {"open": "example.org"}   (null opens an empty window)
      -> {"adblock_without_tor": false}
      -> {"get": "settings"}
      <- {"ok": true, ...} or {"error": "..."}

  orange socket (given to the browser without Tor)
      <- {"adblock": true}
      <- {"open": "example.org"}   (null brings up an empty window)
      The browser without Tor cannot send anything back.
"""

import json
import os
import socket
import threading
import time

from purili_address import AddressRefused, clean_site

MAX_REQUEST = 1024
REFUSALS_BEFORE_PAUSE = 3
PAUSE_SECONDS = 60


class Broker:
    def __init__(self, request_path, orange_path, confirm, open_window, settings_path, clock=time.monotonic):
        """confirm(site) -> bool asks the person. site is None for an empty window.

        open_window(orange_socket_path) starts a browser without Tor. It is
        called only when none is connected.
        """
        self.confirm = confirm
        self.open_window = open_window
        self.settings_path = settings_path
        self.clock = clock
        self.request_path = request_path
        self.orange_path = orange_path
        self._asking = threading.Lock()
        self._state = threading.Condition()
        self._refusals = []
        self._waiting = []
        self._orange = None
        self._running = self._was_connected = False
        self._listeners = []

    # -- settings ---------------------------------------------------------

    def settings(self):
        try:
            with open(self.settings_path, encoding="utf-8") as file:
                value = json.load(file).get("adblock_without_tor", True)
        except (OSError, ValueError, AttributeError):
            value = True
        return {"adblock_without_tor": value is not False}

    def _save_settings(self, settings):
        temporary = self.settings_path + ".new"
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump(settings, file)
        os.replace(temporary, self.settings_path)

    # -- requests from Tor windows ----------------------------------------

    def handle(self, line):
        try:
            request = json.loads(line)
        except (ValueError, RecursionError):
            return {"error": "Bad request."}
        if not isinstance(request, dict) or len(request) != 1:
            return {"error": "Bad request."}
        (name, value), = request.items()
        if name == "open":
            return self._handle_open(value)
        if name == "get" and value == "settings":
            return {"ok": True, **self.settings()}
        if name == "adblock_without_tor" and isinstance(value, bool):
            self._save_settings({"adblock_without_tor": value})
            with self._state:
                self._send({"adblock": value})
            return {"ok": True}
        return {"error": "Bad request."}

    def _handle_open(self, value):
        try:
            site = None if value is None else clean_site(value)
        except AddressRefused as refused:
            return {"error": str(refused)}
        if not self._asking.acquire(blocking=False):
            return {"error": "Another confirmation is already open."}
        try:
            now = self.clock()
            self._refusals = [t for t in self._refusals if now - t < PAUSE_SECONDS]
            if len(self._refusals) >= REFUSALS_BEFORE_PAUSE:
                return {"error": "Refused several times. Try again in a minute."}
            if not self.confirm(site):
                self._refusals.append(self.clock())
                return {"error": "Kept on Tor."}
            self._refusals = []
            self._deliver(site)
            return {"ok": True}
        finally:
            self._asking.release()

    # -- the browser without Tor ------------------------------------------

    def _deliver(self, site):
        with self._state:
            if self._send({"open": site}):
                return
            self._waiting.append(site)
            if self._running:
                return  # it is starting, or closing: window_closed() starts a new one
            self._running, self._was_connected = True, False
        self._start_window()

    def _start_window(self):
        try:
            self.open_window(self.orange_path)
        except Exception:
            self.window_closed()
            raise

    def window_closed(self):
        """Tell the broker that the browser without Tor has exited."""
        with self._state:
            self._drop_orange()
            # A site approved while the last window was closing still needs one.
            # If that window never got as far as connecting, don't try again.
            again = bool(self._waiting) and self._was_connected
            self._was_connected = False
            if not again:
                self._waiting = []
                self._running = False
                self._state.notify_all()
        if again:
            self._start_window()

    def wait_until_closed(self):
        with self._state:
            self._state.wait_for(lambda: not self._running)

    def _drop_orange(self):
        if self._orange:
            self._orange.close()
            self._orange = None

    def _send(self, message):
        if not self._orange:
            return False
        try:
            self._orange.sendall(json.dumps(message).encode() + b"\n")
            return True
        except OSError:
            self._drop_orange()
            return False

    def _orange_connected(self, connection):
        connection.shutdown(socket.SHUT_RD)  # one direction only
        connection.settimeout(5)
        with self._state:
            self._drop_orange()
            self._orange = connection
            self._was_connected = True
            self._send({"adblock": self.settings()["adblock_without_tor"]})
            waiting, self._waiting = self._waiting, []
            for site in waiting:
                self._send({"open": site})

    # -- sockets ----------------------------------------------------------

    def start(self):
        for path, serve in ((self.request_path, self._serve_request),
                            (self.orange_path, self._orange_connected)):
            if os.path.exists(path):
                os.unlink(path)
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(path)
            os.chmod(path, 0o600)
            listener.listen(8)
            self._listeners.append(listener)
            threading.Thread(target=self._accept, args=(listener, serve), daemon=True).start()

    def _accept(self, listener, serve):
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=serve, args=(connection,), daemon=True).start()

    def _serve_request(self, connection):
        with connection:
            connection.settimeout(10)
            data = b""
            try:
                while b"\n" not in data:
                    chunk = connection.recv(MAX_REQUEST)
                    if not chunk or len(data) + len(chunk) > MAX_REQUEST:
                        return
                    data += chunk
                connection.settimeout(None)
                try:
                    reply = self.handle(data.split(b"\n", 1)[0])
                except Exception as error:  # report it, and keep serving
                    print(f"purili: request failed: {error!r}", flush=True)
                    reply = {"error": "The window without Tor could not be opened."}
                connection.settimeout(10)
                connection.sendall(json.dumps(reply).encode() + b"\n")
            except OSError:
                return

    def stop(self):
        for listener in self._listeners:
            listener.shutdown(socket.SHUT_RDWR)
            listener.close()
        with self._state:
            self._waiting = []
