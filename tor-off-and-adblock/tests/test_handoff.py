"""Checks of the address rules and the broker. No browser needed."""

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "handoff"))
from purili_address import AddressRefused, clean_site  # noqa: E402
from purili_broker import Broker  # noqa: E402
from purili_orange import OrangeBrowser  # noqa: E402


class Address(unittest.TestCase):
    def test_accepted(self):
        for given, expected in {
            "example.org": "example.org",
            "Sub.Example.ORG.": "sub.example.org",
            "example.org:443": "example.org",
            "example.org:8443": "example.org:8443",
            "xn--bcher-kva.example": "xn--bcher-kva.example",
            "192.168.1.1": "192.168.1.1",
            "[2001:DB8::1]:8080": "[2001:db8::1]:8080",
            "onion.example.org": "onion.example.org",
        }.items():
            self.assertEqual(clean_site(given), expected)

    def test_refused(self):
        for given in (
            "", ".", "a..b", None, 5, ["example.org"], "x" * 400,
            "https://example.org", "example.org/", "example.org/path?token=1",
            "example.org?x", "example.org#x", "user:pw@example.org", "user@example.org",
            "example.org:0", "example.org:99999", "example.org:", "example.org\n",
            "example.org\nevil.example", "exam ple.org", "example.org\\x", "bücher.example",
            "abc.onion", "ABC.ONION", "abc.onion.", "abc.onion:80", "a.b.onion", "onion",
            "abc.onion", "abc。onion",
            "localhost", "x.localhost", "127.0.0.1", "127.1", "0x7f.1", "2130706433",
            "0.0.0.0", "[::1]", "[::]", "[::ffff:127.0.0.1]", "[fe80::1%eth0]",
            "javascript:alert(1)", "about:config", "file:", "-x.example", "--profile",
        ):
            with self.subTest(given), self.assertRaises(AddressRefused):
                clean_site(given)


class BrokerRules(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.asked, self.answer, self.opened, self.now = [], True, [], 0
        self.broker = Broker(os.path.join(self.folder.name, "request"),
                             os.path.join(self.folder.name, "orange"), self.confirm, self.opened.append,
                             os.path.join(self.folder.name, "settings.json"), clock=lambda: self.now)
        self.broker.start()
        self.addCleanup(self.broker.stop)

    def confirm(self, site):
        self.asked.append(site)
        return self.answer

    def request(self, message):
        raw = message if isinstance(message, bytes) else json.dumps(message).encode() + b"\n"
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(self.broker.request_path)
            client.sendall(raw)
            try:
                data = client.makefile("rb").readline()
            except ConnectionResetError:
                data = b""
        return json.loads(data) if data else None

    def orange(self):
        client = socket.socket(socket.AF_UNIX)
        client.settimeout(5)
        client.connect(self.broker.orange_path)
        self.addCleanup(client.close)
        return client, client.makefile("rb")

    def test_opens_only_after_yes(self):
        self.answer = False
        self.assertIn("error", self.request({"open": "example.org"}))
        self.assertEqual((self.asked, self.opened), (["example.org"], []))
        self.answer = True
        self.assertEqual(self.request({"open": "example.org"}), {"ok": True})
        self.assertEqual(self.opened, [self.broker.orange_path])

    def test_only_the_address_arrives(self):
        self.request({"open": "Example.org"})
        client, lines = self.orange()
        self.assertEqual(json.loads(lines.readline()), {"adblock": True})
        self.assertEqual(json.loads(lines.readline()), {"open": "example.org"})
        # A second site goes to the window that is already open.
        self.request({"open": "second.example"})
        self.assertEqual(json.loads(lines.readline()), {"open": "second.example"})
        self.assertEqual(len(self.opened), 1)

    def test_empty_window_also_asks(self):
        self.answer = False
        self.request({"open": None})
        self.assertEqual((self.asked, self.opened), ([None], []))
        self.answer = True
        self.request({"open": None})
        client, lines = self.orange()
        lines.readline()
        self.assertEqual(json.loads(lines.readline()), {"open": None})

    def test_long_links_onions_and_extra_fields_never_ask(self):
        for message in ({"open": "example.org/account?id=7"}, {"open": "abc.onion"},
                        {"open": "example.org", "cookie": "x"}, {"open": {"a": 1}},
                        [1], {"get": "history"}, {"adblock_without_tor": "yes"}, b"nonsense\n",
                        b"[" * 1000 + b"\n"):
            with self.subTest(str(message)[:40]):
                self.assertIn("error", self.request(message))
        self.assertIsNone(self.request(b"x" * 5000 + b"\n"))
        self.assertEqual((self.asked, self.opened), ([], []))

    def test_repeated_refusals_pause_the_dialog(self):
        self.answer = False
        for _ in range(6):
            self.request({"open": "example.org"})
        self.assertEqual(len(self.asked), 3)
        self.now = 61
        self.request({"open": "example.org"})
        self.assertEqual(len(self.asked), 4)

    def test_one_dialog_at_a_time(self):
        release = threading.Event()
        self.broker.confirm = lambda site: self.asked.append(site) or release.wait(5)
        first = threading.Thread(target=self.request, args=({"open": "one.example"},))
        first.start()
        while not self.asked:
            time.sleep(0.01)
        self.assertIn("already", self.request({"open": "two.example"})["error"])
        release.set()
        first.join()
        self.assertEqual(self.asked, ["one.example"])

    def test_orange_window_cannot_talk_back(self):
        client, lines = self.orange()
        lines.readline()
        try:
            client.sendall(b'{"open": "example.org"}\n')
        except OSError:
            pass
        time.sleep(0.1)
        self.assertEqual((self.asked, self.opened), ([], []))

    def test_adblock_choice_is_kept_and_sent(self):
        self.assertTrue(self.request({"get": "settings"})["adblock_without_tor"])
        client, lines = self.orange()
        lines.readline()
        self.assertEqual(self.request({"adblock_without_tor": False}), {"ok": True})
        self.assertEqual(json.loads(lines.readline()), {"adblock": False})
        self.assertFalse(self.request({"get": "settings"})["adblock_without_tor"])

    def test_site_approved_while_the_window_closes_gets_a_new_one(self):
        self.request({"open": "one.example"})
        client, lines = self.orange()
        lines.readline(), lines.readline()
        lines.close()
        client.close()
        self.request({"open": "two.example"})
        self.assertEqual(len(self.opened), 1)  # the old one hasn't exited yet
        self.broker.window_closed()
        self.assertEqual(len(self.opened), 2)
        client, lines = self.orange()
        lines.readline()
        self.assertEqual(json.loads(lines.readline()), {"open": "two.example"})
        self.broker.window_closed()
        self.assertEqual(len(self.opened), 2)

    def test_window_that_never_connects_is_not_started_again(self):
        self.request({"open": "one.example"})
        self.broker.window_closed()
        self.assertEqual(len(self.opened), 1)

    def test_window_that_fails_to_start_can_be_retried(self):
        def fail(_):
            raise OSError("no browser")
        self.broker.open_window = fail
        self.assertIn("error", self.request({"open": "example.org"}))
        self.broker.open_window = self.opened.append
        self.assertEqual(self.request({"open": "example.org"}), {"ok": True})
        self.assertEqual(len(self.opened), 1)


class OrangeProcess(unittest.TestCase):
    def test_lives_until_closed_then_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            hidden, runtime = os.path.join(folder, "hidden"), os.path.join(folder, "run")
            for path in (hidden, runtime):
                os.mkdir(path)
            with open(os.path.join(hidden, "file"), "w", encoding="utf-8"):
                pass
            report = os.path.join(folder, "report")
            program = os.path.join(folder, "firefox")
            with open(program, "w", encoding="utf-8") as file:
                file.write(f"#!/bin/sh\nls -A {hidden} > {report}\nenv >> {report}\nexec sleep 60\n")
            os.chmod(program, 0o755)
            closed = threading.Event()
            os.environ.update(XDG_RUNTIME_DIR=runtime, TOR_SOCKS_PORT="9150")
            orange = OrangeBrowser(folder, [hidden], closed.set, downloads=folder)
            # The thread that asks ends at once. The browser must not end with it.
            request = threading.Thread(target=orange.start, args=("/socket",))
            request.start()
            request.join()
            time.sleep(1.5)
            self.assertIsNone(orange.process.poll())
            self.assertEqual(len(os.listdir(runtime)), 1)
            with open(report, encoding="utf-8") as file:
                text = file.read()
            self.assertNotIn("file\n", text.split("=")[0])
            self.assertNotIn("TOR_SOCKS_PORT", text)
            orange.stop()
            self.assertTrue(closed.wait(5))
            self.assertEqual(os.listdir(runtime), [])


if __name__ == "__main__":
    unittest.main()
