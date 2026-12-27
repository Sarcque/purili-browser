"""A small website behind a SOCKS proxy, which records what a site can see.

The proxy sends every host name to the same local server, and notes the user
name and password of each connection. Tor uses those to pick the route, so two
connections with the same pair use the same route.
"""
import io
import socket
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageDraw

requests = []   # {"host", "path", "headers", "route", "time"}
slow = 0        # seconds to wait before each answer
routes = {}     # local port of a connection -> (host, user name, password)

PAGE = """<!doctype html><meta charset=utf-8><title>The Harbour Almanac</title>
<style>body{margin:0;font:18px/1.5 serif;max-width:900px;padding:40px} h1{font-size:44px;line-height:1.1}
.row{display:flex;gap:14px;flex-wrap:wrap} .row img{height:190px} .bg{width:400px;height:150px;background:url(/bg.png)}
.gap{height:2600px;background:linear-gradient(#eef3f6,#9fb6c9)} header{position:sticky;top:0;background:#fff}</style>
<header>The Harbour Almanac</header><h1>Why the tide arrives late on the north shore</h1>
<div class=row><img src=/one.jpg><img src=/two.png><img src=/three.webp><img src=/fresh.png></div>
<p><img src=//cdn.other.test/far.jpg height=120> <img crossorigin src=//cdn.other.test/cors.png height=120>
<img src=/tiny.png> <img src=/one.jpg width=20> <img src="data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA=">
<img id=blob height=120></p><div class=bg></div><div id=host></div>
<video src=/clip.webm controls width=320 preload=auto></video> <audio src=/sound.ogg controls></audio> <video id=stream width=160></video>
<p><a href=/big/linked.jpg>Full size</a> <a href=/big/evil.jpg>Full size, but really a program</a> <a href=/big/gone.png>Missing</a></p>
<iframe src=//frame.other.test/frame width=300 height=140></iframe><div class=gap></div>
<img loading=lazy src=/lazy.jpg width=600 height=400><footer>The end of the page</footer>
<script>
const seen = window.seen = [], say = (kind, detail = "") => seen.push(kind + ":" + detail);
host.attachShadow({mode:"closed"}).innerHTML = "<img src=/shadow.png height=100>";
fetch("/two.png?blob").then(r => r.blob()).then(b => { blob.src = URL.createObjectURL(b) });
const ms = new MediaSource(); stream.src = URL.createObjectURL(ms);
for (const t of ["scroll","resize","blur","focus","visibilitychange","pagehide","beforeunload","copy","selectionchange","click",
  "mousedown","mousemove","mouseup","pointerdown","pointermove","keydown","contextmenu","beforeprint","fullscreenchange","load","error","message","securitypolicyviolation"])
  for (const target of [window, document]) target.addEventListener(t, e => say("event", t), true);
new MutationObserver(l => say("mutation", l.length)).observe(document, {subtree:true, childList:true, attributes:true, characterData:true});
new ResizeObserver(l => say("resizeobserver")).observe(document.documentElement);
const io = new IntersectionObserver(l => l.forEach(e => say("intersection", e.target.src + e.isIntersecting)));
document.querySelectorAll("img").forEach(i => io.observe(i));
new PerformanceObserver(l => l.getEntries().forEach(e => say("resource", e.name))).observe({type:"resource"});
for (const [o, names] of [[HTMLCanvasElement.prototype,["getContext"]],[Element.prototype,["getBoundingClientRect","querySelectorAll","attachShadow"]],
  [CanvasRenderingContext2D.prototype,["drawImage","getImageData"]],[window,["getComputedStyle","scrollTo"]]])
  for (const n of names) { const real = o[n]; o[n] = function(...a) { say("call", n); return real.apply(this, a) } }
for (const n of ["currentSrc","naturalWidth","src"]) { const d = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, n);
  Object.defineProperty(HTMLImageElement.prototype, n, {...d, get() { say("get", n); return d.get.call(this) }}) }
</script>"""


def thumb(name, link, more=""):
    return f"<a href='{link}' {more}><img src='/thumb/{name}.jpg' height=120></a> "


GALLERY = ("""<!doctype html><meta charset=utf-8><title>Gallery</title><style>body{font:18px serif;padding:40px}</style><h1>Harbour gallery</h1>
<script>window.seen = []; for (const t of ["click","mousedown","focusin","load","error"]) addEventListener(t, e => seen.push("event:" + t), true);</script>"""
    + thumb("a", "/full/a.jpg") + thumb("b", "/full/b.jpg")
    + thumb("c", "/full/gone.jpg")                      # the big one is missing
    + thumb("d", "/full/page.jpg")                      # a web page with a picture's name
    + thumb("e", "/wiki/File:E.jpg")                    # a page about a picture
    + thumb("f", "/logout") + thumb("g", "/thumb/g.jpg")  # not a picture; itself
    + thumb("h", "#", "data-full=/full/h.jpg")          # opens on top of the page
    + thumb("i", "/full/a.jpg")                         # a second way to the same one
    + thumb("j", "/full/j.jpg") + "<p><img src=/full/j.jpg height=200>")  # already shown big


def picture(kind, size, colour):
    im = Image.new("RGB", size, colour)
    d = ImageDraw.Draw(im)
    w, h = size
    d.ellipse((w * .55, h * .12, w * .8, h * .12 + w * .25), "#f4e3b1")
    for i in range(4):
        y = h * (.55 + i * .12)
        d.polygon([(0, y), (w * .3, y - h * .12), (w * .6, y), (w, y - h * .09), (w, h), (0, h)],
                  tuple(int(c * (.85 - i * .15)) for c in colour))
    out = io.BytesIO()
    im.save(out, kind)
    return out.getvalue()


def media(*args, ending):
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / ("x" + ending)
        subprocess.run(["ffmpeg", "-loglevel", "error", *args, str(out)], check=True)
        return out.read_bytes()


def build():
    keep = {"Cache-Control": "max-age=3600"}
    gallery = {}
    for i, name in enumerate("abcdefghij"):
        colour = (90 + 14 * i, 190 - 9 * i, 130 + (i * 37) % 90)
        gallery[f"/thumb/{name}.jpg"] = ("image/jpeg", picture("JPEG", (90, 60) if name == "a" else (240, 160), colour), keep)
        if name in "abhj":
            gallery[f"/full/{name}.jpg"] = ("image/jpeg", picture("JPEG", (1800, 1200), colour), keep)
    return {
        **gallery,
        "/gallery": ("text/html", GALLERY.encode(), {}),
        "/full/page.jpg": ("text/html", b"<h1>A page, not a picture</h1>", keep),
        "/one.jpg": ("image/jpeg", picture("JPEG", (1600, 1000), (120, 160, 190)), keep),
        "/two.png": ("image/png", picture("PNG", (900, 700), (190, 140, 110)), keep),
        "/three.webp": ("image/webp", picture("WEBP", (1000, 800), (130, 170, 120)), keep),
        "/fresh.png": ("image/png", picture("PNG", (800, 600), (170, 150, 190)), {"Cache-Control": "no-store"}),
        "/far.jpg": ("image/jpeg", picture("JPEG", (700, 500), (90, 130, 150)), keep),
        "/cors.png": ("image/png", picture("PNG", (640, 480), (200, 170, 90)), {**keep, "Access-Control-Allow-Origin": "*"}),
        "/tiny.png": ("image/png", picture("PNG", (16, 16), (200, 60, 60)), keep),
        "/bg.png": ("image/png", picture("PNG", (400, 150), (150, 180, 200)), keep),
        "/shadow.png": ("image/png", picture("PNG", (500, 400), (110, 110, 160)), keep),
        "/lazy.jpg": ("image/jpeg", picture("JPEG", (600, 400), (160, 190, 160)), keep),
        "/framed.png": ("image/png", picture("PNG", (520, 300), (210, 180, 160)), keep),
        "/big/linked.jpg": ("image/jpeg", picture("JPEG", (3000, 2000), (100, 150, 190)), keep),
        "/big/evil.jpg": ("image/jpeg", b"#!/bin/sh\necho gotcha\n", keep),
        "/clip.webm": ("video/webm", media("-f", "lavfi", "-i", "testsrc=s=640x360:d=2", "-c:v", "libvpx", "-b:v", "300k", ending=".webm"), keep),
        "/sound.ogg": ("audio/ogg", media("-f", "lavfi", "-i", "sine=d=2", "-c:a", "libvorbis", ending=".ogg"), keep),
        "/": ("text/html", PAGE.encode(), {}),
        "/frame": ("text/html", b"<body style='margin:0'><img src=/framed.png width=300>", {}),
    }


FILES = build()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        host, *route = routes.get(self.client_address[1], ("direct",))
        requests.append({"host": host, "path": self.path, "headers": dict(self.headers.items()),
                         "route": route, "time": time.time()})
        time.sleep(slow)
        kind, body, extra = FILES.get(self.path.split("?")[0], ("text/html", b"<h1>Not found</h1>", None))
        ranged = extra is not None and self.headers.get("Range") == "bytes=0-"
        self.send_response(404 if extra is None else 206 if ranged else 200)
        if ranged:
            self.send_header("Content-Range", f"bytes 0-{len(body) - 1}/{len(body)}")
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        if self.path == "/":
            self.send_header("Set-Cookie", "visitor=42; Path=/")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass


class Socks(socketserver.BaseRequestHandler):
    def exactly(self, count):
        data = b""
        while len(data) < count:
            piece = self.request.recv(count - len(data))
            if not piece:
                raise ConnectionError
            data += piece
        return data

    def handle(self):
        try:
            _, count = self.exactly(2)
            methods = self.exactly(count)
            user = word = ""
            if 2 in methods:
                self.request.sendall(b"\5\2")
                _, n = self.exactly(2)
                user = self.exactly(n).decode()
                word = self.exactly(self.exactly(1)[0]).decode()
                self.request.sendall(b"\1\0")
            else:
                self.request.sendall(b"\5\0")
            _, _, _, kind = self.exactly(4)
            host = self.exactly(self.exactly(1)[0]).decode() if kind == 3 else socket.inet_ntoa(self.exactly(4))
            port = int.from_bytes(self.exactly(2))
            if not host.endswith(".test"):
                self.request.sendall(b"\5\2\0\1\0\0\0\0\0\0")
                return
            out = socket.create_connection(self.server.secure if port == 443 else self.server.plain)
        except (ConnectionError, OSError):
            return
        routes[out.getsockname()[1]] = (host, user, word)
        self.request.sendall(b"\5\0\0\1\0\0\0\0\0\0")
        threading.Thread(target=self.pump, args=(out, self.request), daemon=True).start()
        self.pump(self.request, out)

    @staticmethod
    def pump(source, target):
        try:
            while data := source.recv(65536):
                target.sendall(data)
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def start():
    """Returns the proxy's port."""
    plain, secure = (ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2))
    with tempfile.TemporaryDirectory() as folder:
        key, cert = Path(folder) / "key", Path(folder) / "cert"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-subj", "/CN=almanac.test",
                        "-addext", "subjectAltName=DNS:almanac.test,DNS:*.other.test", "-keyout", key, "-out", cert],
                       check=True, stderr=subprocess.DEVNULL)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
    secure.socket = context.wrap_socket(secure.socket, server_side=True, do_handshake_on_connect=False)
    socketserver.ThreadingTCPServer.daemon_threads = True
    proxy = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Socks)
    proxy.plain, proxy.secure = plain.server_address, secure.server_address
    for server in (plain, secure, proxy):
        server.handle_error = lambda *_: None  # the browser closes connections as it likes
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return proxy.server_address[1]
