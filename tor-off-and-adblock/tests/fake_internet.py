"""A pretend internet for the leak tests, inside a closed network namespace.

Traffic through "Tor" (a SOCKS proxy) and direct traffic reach the same sites
at different addresses, so each can be told apart. A packet recorder sees
everything else, whatever sent it.
"""

import http.server
import os
import socket
import ssl
import struct
import subprocess
import threading

DIRECT = "203.0.113.10"
VIA_TOR = "203.0.113.20"
DNS = "203.0.113.53"
EXIT_DNS = "203.0.113.54"  # used only by the exits of a private Tor network
CNAMES = {"metrics.shop.example": "track.eulerian.net"}

PAGE = b"""<!DOCTYPE html><meta charset=utf-8><title>Test site</title>
<h1>Test site</h1><script>
window.earlier = { cookie: document.cookie, storage: localStorage.getItem("mark") };
</script>
<script src="https://ads.pubmatic.com/ad.js"></script>
<script src="https://metrics.shop.example/m.js"></script>
<a id=link href="https://other.example/" target=_blank>link</a>"""


def run(*command):
    subprocess.run(command, check=True)


class FakeInternet:
    def __init__(self, folder):
        self.folder = folder
        self.lookups = []   # names asked for outside Tor
        self.tor_hosts = []  # names asked for through the SOCKS proxy
        self.requests = []  # (route, host, path, headers)
        self.packets = []   # (protocol, address, port) of every direct packet
        run("ip", "link", "set", "lo", "up")
        for address in (DIRECT, VIA_TOR, DNS, EXIT_DNS):
            run("ip", "addr", "add", address + "/24", "dev", "lo")
        run("ip", "route", "add", "default", "dev", "lo")
        self._name_servers()
        self._certificates()
        self._start(self._record)
        self._start(self._serve_dns, DNS, DIRECT, self.lookups)
        self._start(self._serve_dns, EXIT_DNS, VIA_TOR, self.tor_hosts)
        self._start(self._serve_socks)
        for address, route in ((DIRECT, "direct"), (VIA_TOR, "tor")):
            self._start(self._serve_https, address, route)

    @staticmethod
    def _start(target, *args):
        threading.Thread(target=target, args=args, daemon=True).start()

    def clear(self):
        for log in (self.lookups, self.tor_hosts, self.requests, self.packets):
            log.clear()

    def seen(self, route, host):
        return [r for r in self.requests if r[0] == route and r[1] == host]

    def _name_servers(self):
        for name, text in (("resolv.conf", f"nameserver {DNS}\noptions timeout:1 attempts:1\n"),
                           ("nsswitch.conf", "hosts: files dns\npasswd: files\ngroup: files\n")):
            path = os.path.join(self.folder, name)
            with open(path, "w", encoding="utf-8") as file:
                file.write(text)
            run("mount", "--bind", path, os.path.realpath("/etc/" + name))

    def _certificates(self):
        def openssl(*arguments):
            subprocess.run(["openssl", *arguments], cwd=self.folder, check=True, capture_output=True)
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem",
                "-days", "30", "-subj", "/CN=Purili test CA", "-addext", "keyUsage=keyCertSign")
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "site.key", "-out", "site.csr",
                "-subj", "/CN=test")
        with open(os.path.join(self.folder, "names"), "w", encoding="utf-8") as file:
            file.write("subjectAltName=" + ",".join("DNS:" + name for name in (
                "shop.example", "*.shop.example", "other.example", "*.pubmatic.com")))
        openssl("x509", "-req", "-in", "site.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                "-days", "30", "-out", "site.pem", "-extfile", "names")

    def _record(self):
        sniffer = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(3))
        while True:
            data, (_, kind, *_rest) = sniffer.recvfrom(65535)
            if kind != 0x0800 or len(data) < 20:
                if kind == 0x86dd and data[6] in (6, 17):
                    self.packets.append(("ipv6", socket.inet_ntop(socket.AF_INET6, data[24:40]), 0))
                continue
            size = (data[0] & 15) * 4
            target = socket.inet_ntoa(data[16:20])
            if data[9] in (6, 17):
                source_port, port = struct.unpack("!HH", data[size:size + 4])
                reply = socket.inet_ntoa(data[12:16]) in (DIRECT, VIA_TOR, DNS, EXIT_DNS) and source_port in (443, 53)
                if not target.startswith("127.") and target not in (VIA_TOR, EXIT_DNS) and not reply:
                    self.packets.append(({6: "tcp", 17: "udp"}[data[9]], target, port))

    def _serve_dns(self, own_address, answer, log):
        server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        server.bind((own_address, 53))
        while True:
            query, client = server.recvfrom(2048)
            labels, at = [], 12
            while query[at]:
                labels.append(query[at + 1:at + 1 + query[at]].decode("latin-1"))
                at += query[at] + 1
            name, kind = ".".join(labels).lower(), struct.unpack("!H", query[at + 1:at + 3])[0]
            log.append(name)
            question, answers = query[12:at + 5], []
            owner = b"\xc0\x0c"
            if name in CNAMES:
                target = b"".join(bytes([len(p)]) + p.encode() for p in CNAMES[name].split(".")) + b"\0"
                answers.append(owner + struct.pack("!HHIH", 5, 1, 60, len(target)) + target)
                owner = target
            if kind == 1:
                answers.append(owner + struct.pack("!HHIH", 1, 1, 60, 4) + socket.inet_aton(answer))
            server.sendto(query[:2] + b"\x81\x80\0\1" + struct.pack("!H", len(answers)) + b"\0\0\0\0"
                          + question + b"".join(answers), client)

    def _serve_socks(self):
        server = socket.create_server(("127.0.0.1", 9150))
        while True:
            client, _ = server.accept()
            self._start(self._socks_client, client)

    def _socks_client(self, client):
        def read(count):
            data = b""
            while len(data) < count:
                chunk = client.recv(count - len(data))
                if not chunk:
                    raise OSError("closed")
                data += chunk
            return data
        try:
            methods = read(read(2)[1])
            client.sendall(b"\5\2" if 2 in methods else b"\5\0")
            if 2 in methods:
                read(read(2)[1])
                read(read(1)[0])
                client.sendall(b"\1\0")
            kind = read(4)[3]
            host = {1: lambda: socket.inet_ntoa(read(4)), 3: lambda: read(read(1)[0]).decode(),
                    4: lambda: socket.inet_ntop(socket.AF_INET6, read(16))}[kind]()
            port, = struct.unpack("!H", read(2))
            self.tor_hosts.append(host)
            if port != 443:
                client.sendall(b"\5\5\0\1" + bytes(6))
                client.close()
                return
            upstream = socket.create_connection((VIA_TOR, 443))
            client.sendall(b"\5\0\0\1" + bytes(6))
            self._start(self._pipe, upstream, client)
            self._pipe(client, upstream)
        except OSError:
            client.close()

    @staticmethod
    def _pipe(source, target):
        try:
            while data := source.recv(65536):
                target.sendall(data)
        except OSError:
            pass
        for end in (source, target):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _serve_https(self, address, route):
        internet = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                host = self.headers.get("Host", "")
                internet.requests.append((route, host, self.path, dict(self.headers)))
                script = self.path.endswith(".js")
                body = b"window.loaded = (window.loaded || 0) + 1;" if script else PAGE
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript" if script else "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, *_):
                pass  # browsers drop connections all the time

        server = Server((address, 443), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(os.path.join(self.folder, "site.pem"), os.path.join(self.folder, "site.key"))
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        server.serve_forever()
