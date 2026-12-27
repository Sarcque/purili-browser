#!/usr/bin/python3 -I
"""Test internet: a website and name server reachable through Tor, and a trap
that must never hear from the browser. Prints one line per contact."""
import http.server, socket, ssl, struct, subprocess, sys, tempfile, threading
SITE, TRAP = sys.argv[1], sys.argv[2]
def say(*a): print(*a, flush=True)

class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        say("SITE", self.client_address[0], self.path, self.headers.get("Host"), "|", self.headers.get("User-Agent"))
        body = b"<!doctype html><title>Purili wall test</title><h1>Loaded through Tor</h1>"
        self.send_response(200); self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass

def dns(ip, tag):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((ip, 53))
    while True:
        q, who = s.recvfrom(2048)
        name, i = [], 12
        while q[i]: name.append(q[i+1:i+1+q[i]].decode("latin1")); i += q[i] + 1
        qtype = struct.unpack(">H", q[i+1:i+3])[0]
        say(tag, who[0], ".".join(name), qtype)
        ok = qtype == 1 and name[-1].lower() == "test"
        r = q[:2] + (b"\x81\x80" if ok else b"\x81\x83") + b"\0\1" + (b"\0\1" if ok else b"\0\0") + b"\0\0\0\0" + q[12:i+5]
        if ok: r += b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4" + socket.inet_aton(SITE)
        s.sendto(r, who)

def trap_tcp(port):
    s = socket.create_server((TRAP, port))
    while True: c, who = s.accept(); say("TRAP tcp", who[0], port); c.close()
def trap_abstract():
    s = socket.socket(socket.AF_UNIX); s.bind("\0purili-trap"); s.listen()
    while True: c, _ = s.accept(); say("TRAP abstract"); c.close()
def trap_local():
    s = socket.create_server(("127.0.0.1", 7777))
    while True: c, _ = s.accept(); say("TRAP localhost"); c.close()

for f, a in ((dns, (SITE, "DNS-VIA-EXIT")), (dns, (TRAP, "TRAP dns")), (trap_tcp, (80,)), (trap_tcp, (443,)), (trap_abstract, ()), (trap_local, ())):
    threading.Thread(target=f, args=a, daemon=True).start()
def https():  # with a certificate that nobody known has signed
    d = tempfile.mkdtemp(); k, c = d + "/k", d + "/c"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", k, "-out", c,
                    "-subj", "/CN=site.test", "-addext", "subjectAltName=DNS:site.test"], check=True, capture_output=True)
    t = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); t.load_cert_chain(c, k)
    s = http.server.ThreadingHTTPServer((SITE, 443), Site); s.socket = t.wrap_socket(s.socket, server_side=True); s.serve_forever()
threading.Thread(target=https, daemon=True).start()
say("ready")
http.server.ThreadingHTTPServer((SITE, 80), Site).serve_forever()
