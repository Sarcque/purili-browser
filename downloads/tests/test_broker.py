"""Run with the system Python: python3 -m unittest discover tests"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "outside"))
import file_rules
import purili_downloads as pd

FAKE = """import sys,shutil,os,time
print(*sys.argv[1:], sep="\\n", file=open(sys.argv[1], "w"))
time.sleep(float(os.environ.get("HOLD", "0")))
"""


class Requests(unittest.TestCase):
    def test_bad_requests(self):
        ok = {"action": "open", "place": "downloads", "path": "a.jpg"}
        self.assertEqual(pd.parse_request(json.dumps(ok).encode()), ("open", "downloads", ["a.jpg"]))
        bad = [b"", b"[]", b"\xff", b"[" * 5000, b'{"action":"open"}']
        for path in ("/etc/passwd", "../a", "a/../b", "a//b", "./a", "", "a\0b", "a/", "\ud800", 5, None,
                     "/".join("a" * 17), "x" * 5000):
            bad.append(json.dumps({**ok, "path": path}).encode())
        bad += [json.dumps({**ok, **change}).encode() for change in
                ({"action": "run"}, {"place": "home"}, {"extra": 1}, {"place": "temp", "path": "a/b"},
                 {"place": "temp", "action": "show"})]
        for raw in bad:
            with self.subTest(raw=raw[:60]), self.assertRaises(pd.Refused):
                pd.parse_request(raw)


class Broker(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.downloads, self.staging, self.log = base / "d", base / "s", base / "log"
        self.downloads.mkdir()
        self.staging.mkdir()
        (base / "secret").write_text("secret")
        self.secret = base / "secret"
        self.broker = pd.Broker(self.downloads, self.staging,
                                [sys.executable, "-c", FAKE, str(self.log)])

    def ask(self, path, action="open", place="downloads"):
        return self.broker.handle(json.dumps({"action": action, "place": place, "path": path}).encode())

    def test_opens_a_private_copy_that_later_swaps_cannot_change(self):
        file = self.downloads / "a.txt"
        file.write_text("good")
        self.assertEqual(self.ask("a.txt"), "ok")
        self.broker.child.wait()
        file.write_text("evil")
        copy = Path(self.log.read_text().splitlines()[-1])
        self.assertEqual(copy.read_text(), "good")
        self.assertTrue(copy.is_relative_to(self.staging))
        self.assertEqual(copy.stat().st_mode & 0o777, 0o400)

    def test_links_pipes_and_folders_are_refused(self):
        os.symlink(self.secret, self.downloads / "link.txt")
        os.symlink(self.secret.parent, self.downloads / "folder")
        os.mkfifo(self.downloads / "pipe")
        (self.downloads / "real").mkdir()
        for path in ("link.txt", "folder/secret", "pipe", "real", "missing"):
            for action in ("open", "show"):
                with self.subTest(path=path, action=action):
                    self.assertEqual(self.ask(path, action), "refused")
        os.symlink(self.secret.parent, self.downloads / pd.TEMP_FOLDER)
        self.assertEqual(self.ask("secret", place="temp"), "refused")
        self.assertTrue(self.secret.exists())
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_temporary_files_are_removed_from_the_shared_folder(self):
        (self.downloads / pd.TEMP_FOLDER).mkdir()
        temp = self.downloads / pd.TEMP_FOLDER / "a.txt"
        temp.write_text("x")
        self.assertEqual(self.ask("a.txt", place="temp"), "ok")
        self.assertFalse(temp.exists())
        self.broker.child.wait()

    def test_one_window_at_a_time(self):
        (self.downloads / "a.txt").write_text("x")
        os.environ["HOLD"] = "0.5"
        self.addCleanup(os.environ.pop, "HOLD")
        self.assertEqual(self.ask("a.txt"), "ok")
        self.assertEqual(self.ask("a.txt"), "busy")
        self.broker.child.wait()
        time.sleep(0.2)
        self.assertEqual(self.ask("a.txt"), "busy")
        time.sleep(1.1)
        self.assertEqual(self.ask("a.txt"), "ok")
        self.broker.child.wait()

    def test_full_disk(self):
        with open(self.downloads / "huge.bin", "wb") as f:
            f.truncate(1 << 43)
        self.assertEqual(self.ask("huge.bin"), "refused")


class Socket(unittest.TestCase):
    def test_environment_socket_and_cleanup(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            (base / "d").mkdir()
            (base / "state" / "opened" / "old").mkdir(parents=True)
            path = base / "run" / "socket"
            env = {**os.environ, "PURILI_DOWNLOADS_DIR": str(base / "d"),
                   "PURILI_DOWNLOADS_SOCKET": str(path), "PURILI_STATE_DIR": str(base / "state")}
            run = subprocess.Popen([sys.executable, str(ROOT / "outside" / "purili_downloads.py")],
                                   env=env, stderr=subprocess.DEVNULL)
            self.addCleanup(run.kill)
            for _ in range(100):
                if path.exists():
                    break
                time.sleep(0.05)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertFalse((base / "state" / "opened" / "old").exists())
            for raw in (b"junk\n", b"x" * 9000, b'{"action":"open","place":"downloads","path":"no"}\n'):
                with socket.socket(socket.AF_UNIX) as s:
                    s.connect(str(path))
                    s.sendall(raw)
                    s.shutdown(socket.SHUT_WR)
                    self.assertEqual(s.recv(100), b"refused\n")
            run.terminate()
            run.wait(5)
            self.assertFalse(path.exists())


class Rules(unittest.TestCase):
    def test_programs(self):
        for name, head in (("a.desktop", b""), ("photo.jpg", b"[Desktop Entry]\nExec=x"),
                           ("photo.jpg", b"# hi\n[Desktop Entry]"), ("photo.jpg", b"\x7fELF\2\1"),
                           ("notes.txt", b"#!/bin/sh\n"), ("a.AppImage", b""), ("a.PY", b""),
                           ("setup.exe", b"MZ"), ("a.deb", b"!<arch>\ndebian-binary"), ("a.jar", b"PK\3\4"),
                           ("a.sh ", b""), ("link.url", b"[InternetShortcut]")):
            with self.subTest(name=name, head=head):
                self.assertTrue(file_rules.is_program(name, head))
        for name, head in (("a.jpg", b"\xff\xd8\xff\xe0"), ("a.pdf", b"%PDF-1.4"), ("a.txt", b"hello"),
                           ("a.docx", b"PK\3\4"), ("a.html", b"<html>"), ("noending", b"hello")):
            with self.subTest(name=name):
                self.assertFalse(file_rules.is_program(name, head))

    def test_risk_and_names(self):
        self.assertEqual(file_rules.online_risk("A.HTML"), "web")
        self.assertEqual(file_rules.online_risk("x.torrent"), "torrent")
        self.assertEqual(file_rules.printable("a\u202egpj.exe\n"), "a\ufffdgpj.exe\ufffd")


if __name__ == "__main__":
    unittest.main()
