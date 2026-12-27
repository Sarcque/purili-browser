"""A minimal client for Firefox's Marionette remote control."""

import json
import socket
import time


class Marionette:
    def __init__(self, port, timeout=30, connect=socket.create_connection):
        deadline = time.time() + timeout
        while True:
            try:
                self.socket = connect(("127.0.0.1", port), timeout=90)
                self.file = self.socket.makefile("rb")
                self._read()
                break
            except (OSError, ValueError):
                if time.time() > deadline:
                    raise
                time.sleep(0.3)
        self.id = 0
        self.call("WebDriver:NewSession", {"pageLoadStrategy": "normal"})
        self.call("WebDriver:SetTimeouts", {"script": 80000, "pageLoad": 60000})

    def _read(self):
        size = b""
        while not size.endswith(b":"):
            byte = self.file.read(1)
            if not byte:
                raise OSError("Marionette closed")
            size += byte
        return json.loads(self.file.read(int(size[:-1])))

    def call(self, name, parameters=None):
        self.id += 1
        data = json.dumps([0, self.id, name, parameters or {}]).encode()
        self.socket.sendall(b"%d:%s" % (len(data), data))
        _, _, error, result = self._read()
        if error:
            raise RuntimeError(f"{name}: {error['message']}")
        return result

    def _script(self, context, body, args):
        self.call("Marionette:SetContext", {"value": context})
        return self.call("WebDriver:ExecuteAsyncScript", {
            "script": "const done = arguments[arguments.length - 1];"
                      f"(async (...args) => {{ {body} }})(...arguments)"
                      ".then(value => done({value}), error => done({error: String(error)}))",
            "args": list(args), "newSandbox": True})["value"]

    def chrome(self, body, *args):
        return self._result(self._script("chrome", body, args))

    def page(self, body, *args):
        return self._result(self._script("content", body, args))

    @staticmethod
    def _result(result):
        if "error" in result:
            raise RuntimeError(result["error"])
        return result.get("value")

    def go(self, url):
        self.call("Marionette:SetContext", {"value": "content"})
        self.call("WebDriver:Navigate", {"url": url})

    def quit(self):
        try:
            self.call("Marionette:Quit", {"flags": ["eForceQuit"]})
        except (OSError, RuntimeError):
            pass
