"""Finds and removes hidden details in a file, using mat2 in a sealed sandbox.

The sandbox has no network, no home folder and no view of other programs,
because a downloaded file may try to attack the program that reads it. If the
sandbox can't start, the file isn't read at all.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENDOR = HERE.parent / "vendor"
TIME_LIMIT = 180


def _command(job, source, out):
    endings = [e.lower() for e in Path(source).suffixes]
    keep = 2 if endings[-2:-1] == [".tar"] else 1
    inside = "file" + "".join(endings[-keep:])
    args = ["bwrap", "--unshare-all", "--new-session", "--die-with-parent", "--cap-drop", "ALL",
            "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/tmp",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
            "--hostname", "purili", "--ro-bind", "/usr", "/usr"]
    for folder in ("/bin", "/sbin", "/lib", "/lib64"):
        if os.path.islink(folder):
            args += ["--symlink", os.readlink(folder), folder]
        elif os.path.isdir(folder):
            args += ["--ro-bind", folder, folder]
    for path in ("/etc/ld.so.cache", "/etc/alternatives", "/etc/fonts", "/etc/mime.types"):
        args += ["--ro-bind-try", path, path]
    args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
             "--ro-bind", str(VENDOR), "/purili/vendor",
             "--ro-bind", str(HERE / "clean_worker.py"), "/purili/clean_worker.py",
             "--ro-bind", str(source), "/in/" + inside]
    if out:
        args += ["--bind", str(out), "/out"]
    return args + ["--chdir", "/tmp", sys.executable, "-I", "/purili/clean_worker.py", job, inside], inside


def _run(job, source, out=None):
    command, inside = _command(job, source, out)
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=TIME_LIMIT, check=False)
    except (OSError, subprocess.TimeoutExpired) as problem:
        print(f"hidden details: {problem}", file=sys.stderr)
        return {"state": "failed"}, inside
    if done.stderr:
        sys.stderr.write(done.stderr[-2000:].decode("utf-8", "replace"))
    for line in reversed(done.stdout.decode("utf-8", "replace").splitlines()):
        if line.startswith("PURILI "):
            return json.loads(line[7:]), inside
    return {"state": "failed"}, inside


def inspect(source):
    return _run("inspect", source)[0]


def clean(source, room):
    """Write a cleaned file into the empty folder `room`. Returns (result, path or None)."""
    result, inside = _run("clean", source, room)
    made = os.path.join(room, inside)
    if result["state"] != "cleaned" or os.path.islink(made) or not os.path.isfile(made):
        return {"state": "failed"}, None
    return result, made
