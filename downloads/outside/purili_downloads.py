#!/usr/bin/python3
"""Opens Purili downloads from outside the network wall, after a warning.

The browser inside the wall is treated as possibly hacked. It can only name a
file in the downloads folder. It never learns what the person chose, and it
can't change the file that opens, because the warning is about a private copy.
"""
import argparse
import json
import os
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_REQUEST = 8192
TEMP_FOLDER = ".purili-opening"
SECONDS_BETWEEN_WINDOWS = 1.0


class Refused(Exception):
    pass


def parse_request(raw):
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Refused("not JSON") from None
    if not isinstance(request, dict) or set(request) != {"action", "place", "path"}:
        raise Refused("unexpected fields")
    action, place, path = request["action"], request["place"], request["path"]
    if action not in ("open", "show") or place not in ("downloads", "temp"):
        raise Refused("unknown action or place")
    if not isinstance(path, str) or not 0 < len(path) <= 4096 or "\0" in path:
        raise Refused("bad path")
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        raise Refused("bad path") from None
    parts = path.split("/")
    if len(parts) > 16 or any(p in ("", ".", "..") for p in parts):
        raise Refused("bad path")
    if place == "temp" and (len(parts) != 1 or action != "open"):
        raise Refused("bad path")
    return action, place, parts


def open_folder(root, parts):
    """Walk down from root without ever following a link."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
    folder = os.open(root, flags)
    for part in parts:
        try:
            below = os.open(part, flags | os.O_NOFOLLOW, dir_fd=folder)
        finally:
            os.close(folder)
        folder = below
    return folder


def open_regular(root, parts):
    folder = open_folder(root, parts[:-1])
    try:
        # O_NONBLOCK so that a named pipe can't hang us.
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=folder)
    finally:
        os.close(folder)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise Refused("not a regular file")
    return fd, info.st_size


def take_copy(source, size, target):
    free = shutil.disk_usage(os.path.dirname(target)).free
    if size > free - 200 * 1024 * 1024:
        raise Refused("not enough disk space for a private copy")
    out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    try:
        left = size  # never more than was checked, even if the file is growing
        while left:
            try:
                done = os.copy_file_range(source, out, min(left, 1 << 28))
            except OSError:
                data = os.read(source, min(left, 1 << 20))
                done = len(data)
                view = memoryview(data)
                while view:
                    view = view[os.write(out, view):]
            if not done:
                break
            left -= done
        os.fchmod(out, 0o400)  # edits must be saved elsewhere, because this copy is erased
    finally:
        os.close(out)


class Broker:
    def __init__(self, downloads, staging, dialog):
        self.downloads = Path(downloads)
        self.staging = Path(staging)
        self.dialog = dialog
        self.busy = threading.Lock()
        self.last_window = 0.0
        self.child = None

    def handle(self, raw):
        """Returns the only words the browser ever hears back."""
        try:
            action, place, parts = parse_request(raw)
        except Refused as reason:
            print(f"refused: {reason}", file=sys.stderr)
            return "refused"
        if not self.busy.acquire(blocking=False):
            return "busy"
        started = False
        try:
            if time.monotonic() - self.last_window < SECONDS_BETWEEN_WINDOWS:
                return "busy"
            command = self.prepare(action, place, parts)
            self.child = subprocess.Popen(command, stdin=subprocess.DEVNULL)
            threading.Thread(target=self.wait, daemon=True).start()
            started = True
            return "ok"
        except (OSError, Refused) as reason:
            print(f"refused: {reason}", file=sys.stderr)
            return "refused"
        finally:
            if not started:
                self.busy.release()

    def wait(self):
        try:
            self.child.wait()
        finally:
            self.last_window = time.monotonic()
            self.busy.release()

    def prepare(self, action, place, parts):
        if action == "show":
            fd, _ = open_regular(self.downloads, parts)
            os.close(fd)
            return [*self.dialog, "--show", "--downloads", str(self.downloads),
                    "--path", "/".join(parts)]
        real = [TEMP_FOLDER, *parts] if place == "temp" else parts
        source, size = open_regular(self.downloads, real)
        room = tempfile.mkdtemp(dir=self.staging)
        copy = os.path.join(room, parts[-1])
        try:
            take_copy(source, size, copy)
        except BaseException:
            shutil.rmtree(room, ignore_errors=True)
            raise
        finally:
            os.close(source)
        if place == "temp":
            folder = open_folder(self.downloads, [TEMP_FOLDER])
            try:
                os.unlink(parts[-1], dir_fd=folder)
            finally:
                os.close(folder)
        return [*self.dialog, "--downloads", str(self.downloads), "--file", copy]


def serve(path, broker):
    folder = Path(path).parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.stat().st_uid != os.getuid():
        raise SystemExit("the socket folder belongs to someone else")
    Path(path).unlink(missing_ok=True)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    try:
        listener.bind(str(path))
    finally:
        os.umask(old)
    listener.listen(4)
    while True:
        client, _ = listener.accept()
        with client:
            try:
                peer = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                if struct.unpack("3i", peer)[1] != os.getuid():
                    continue
                client.settimeout(2)
                raw = b""
                while b"\n" not in raw and len(raw) <= MAX_REQUEST:
                    piece = client.recv(MAX_REQUEST)
                    if not piece:
                        break
                    raw += piece
                if len(raw) > MAX_REQUEST or not raw.endswith(b"\n"):
                    client.sendall(b"refused\n")
                    continue
                client.sendall(broker.handle(raw).encode() + b"\n")
            except OSError:
                continue


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="The launcher sets the defaults in the environment.")
    env = os.environ
    cache = env.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    state = env.get("PURILI_STATE_DIR") or os.path.join(cache, "purili")
    parser.add_argument("--downloads", default=env.get("PURILI_DOWNLOADS_DIR"),
                        help="the downloads folder, as seen outside the wall")
    parser.add_argument("--socket", default=env.get("PURILI_DOWNLOADS_SOCKET"),
                        help="the socket to listen on; expose nothing else to the browser")
    parser.add_argument("--staging", default=os.path.join(state, "opened"),
                        help="private folder for the copies that are opened")
    args = parser.parse_args()
    if not args.downloads or not args.socket:
        parser.error("--downloads and --socket are needed")
    staging = Path(args.staging)
    Path(args.downloads).mkdir(mode=0o700, parents=True, exist_ok=True)
    downloads = Path(args.downloads).resolve()
    if staging.resolve().is_relative_to(downloads):
        raise SystemExit("the private folder must not be inside the downloads folder")
    staging.mkdir(mode=0o700, parents=True, exist_ok=True)
    staging.chmod(0o700)

    def erase():
        for left in staging.iterdir():
            shutil.rmtree(left, ignore_errors=True)

    erase()
    broker = Broker(downloads, staging, [sys.executable, "-I", str(HERE / "open_window.py")])

    def stop(*_):
        if broker.child and broker.child.poll() is None:
            broker.child.terminate()
        erase()
        Path(args.socket).unlink(missing_ok=True)
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    serve(args.socket, broker)


if __name__ == "__main__":
    main()
