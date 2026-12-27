"""Starts the browser copy that runs without Tor, and erases it afterwards.

Every start gets a new, empty home folder and profile. Nothing is read from
the Tor browser, whose folders are hidden from this copy.
"""

import fcntl
import os
import queue
import shutil
import subprocess
import tempfile
import threading

PREFIX = "purili-orange-"

# Everything else, such as TOR_* settings, stays out of the new process.
KEEP = ("PATH", "LANG", "LANGUAGE", "LC_ALL", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
        "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "DBUS_SESSION_BUS_ADDRESS",
        "GTK_THEME", "GTK_IM_MODULE", "XMODIFIERS")


class OrangeBrowser:
    def __init__(self, browser, hide, on_exit, downloads=None, extra_arguments=()):
        """browser is Tor Browser's Browser/ folder.

        hide lists the folders that this copy must not see: the Tor window's
        profile, the Tor sockets and the broker's request socket.
        """
        self.browser = os.path.realpath(browser)
        self.hide = [os.path.realpath(path) for path in hide]
        self.on_exit = on_exit
        self.downloads = downloads or os.path.expanduser("~/Downloads")
        self.extra_arguments = list(extra_arguments)
        self.process = None
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        self.parent = runtime if runtime and os.path.isdir(runtime) else tempfile.gettempdir()
        self._erase_leftovers()

    def _erase_leftovers(self):
        """Remove folders left by a crash. A folder in use is locked."""
        for name in os.listdir(self.parent):
            path = os.path.join(self.parent, name)
            if not name.startswith(PREFIX) or os.stat(path).st_uid != os.getuid():
                continue
            descriptor = os.open(path, os.O_RDONLY)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                shutil.rmtree(path, ignore_errors=True)
            except BlockingIOError:
                pass
            finally:
                os.close(descriptor)

    def start(self, socket_path):
        if not shutil.which("bwrap"):
            raise RuntimeError("bubblewrap is needed to hide the Tor window's files")
        for path in self.hide:
            if not os.path.isdir(path):
                raise RuntimeError(f"can't hide {path}: not a folder")

        home = tempfile.mkdtemp(prefix=PREFIX, dir=self.parent)
        lock = os.open(home, os.O_RDONLY)
        fcntl.flock(lock, fcntl.LOCK_EX)
        profile = os.path.join(home, "profile")
        os.mkdir(profile, 0o700)
        os.makedirs(self.downloads, exist_ok=True)

        environment = {name: os.environ[name] for name in KEEP if name in os.environ}
        environment.setdefault("XAUTHORITY", os.path.expanduser("~/.Xauthority"))
        environment.update(
            HOME=home,
            TMPDIR=home,
            PURILI_MODE="without-tor",
            PURILI_HANDOFF_SOCKET=socket_path,
            PURILI_DOWNLOADS=self.downloads,
            TOR_PROVIDER="none",
            TOR_TRANSPROXY="1",
            MOZ_CRASHREPORTER_DISABLE="1",
            # The next two match Tor Browser's own start script.
            GSETTINGS_BACKEND="memory",
            __GL_SHADER_DISK_CACHE="0",
        )
        command = ["bwrap", "--die-with-parent", "--unshare-pid", "--dev-bind", "/", "/",
                   "--proc", "/proc"]
        for path in self.hide:
            command += ["--tmpfs", path]
        command += [os.path.join(self.browser, "firefox"), "--no-remote", "--profile", profile,
                    *self.extra_arguments]
        started = queue.SimpleQueue()
        threading.Thread(target=self._run, args=(command, environment, home, lock, started)).start()
        error = started.get()
        if error:
            raise error

    def _run(self, command, environment, home, lock, started):
        # --die-with-parent is tied to the thread that starts bubblewrap, not to
        # the whole program, so this thread must stay until the browser closes.
        error = None
        try:
            self.process = subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL,
                                            cwd=home)
        except OSError as failure:
            error = failure
        started.put(error)
        if not error:
            self.process.wait()
        shutil.rmtree(home, ignore_errors=True)
        os.close(lock)
        if not error:
            try:
                self.on_exit()
            except Exception as failure:  # opening the next window failed
                print(f"purili: {failure!r}", flush=True)

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait()
