"""Prints what the cleaner does with every sample in a folder."""
import os, sys, tempfile, subprocess
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "outside"))
import hidden_details as h
d = sys.argv[1]
def one(f):
    p = os.path.join(d, f); r = h.inspect(p)
    with tempfile.TemporaryDirectory() as t:
        c, made = h.clean(p, t)
        x = subprocess.run(["exiftool", "-s", "-GPS*", "-Artist", "-Author", "-Creator", "-Title", "-Comment", "-ImageSize", "-Location*", "-XMP:all", made], capture_output=True, text=True).stdout if made else ""
    return f, r, c, " | ".join(x.split("\n"))
for x in ThreadPoolExecutor(4).map(one, sorted(os.listdir(d))): print(*x, sep="\n   ")
