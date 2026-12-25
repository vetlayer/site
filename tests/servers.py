"""Loopback MCP servers for the child and runner tests: the invented bike shop over streamable
HTTP, with a few ways of misbehaving. Bound to 127.0.0.1 on a port the system picks."""

import json
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOOLS = [
    {
        "name": "list_tickets",
        "description": "List repair tickets. Use when you need to see what is open; use "
        "get_ticket for one ticket.",
        "inputSchema": {"type": "object", "properties": {"status": {"type": "string"}}},
    },
    {
        "name": "delete_ticket",
        "description": "Delete a ticket.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "integer"}},
            "required": ["id"],
        },
    },
]


class _Quiet(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        return


class BikeServer:
    """One server on loopback, in one of these modes.

    ok, hostile, echo, padparam, slow, stall, endless, bomb, redirect, bigdesc, manytools.
    """

    def __init__(
        self,
        mode: str = "ok",
        delay_s: float = 30.0,
        name: str = "bikeshop",
        redirect_to: str | None = None,
        pad: str = "invalid key provided:",
    ):
        self.mode, self.delay_s, self.name, self.pad = mode, delay_s, name, pad
        self.redirect_to = redirect_to
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.methods: list[str] = []  # the JSON-RPC methods, in order
        self.stop_event = threading.Event()
        me = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return

            def _send(self, status, body, ctype="application/json", extra=()):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                me.requests.append(
                    (self.command, self.path, {k: v for k, v in self.headers.items()})
                )
                if me.mode == "redirect":
                    self.send_response(307)
                    self.send_header(
                        "Location", me.redirect_to or f"http://127.0.0.1:{me.port}/followed"
                    )
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.command != "POST":
                    self._send(405, b"", "text/plain")
                    return
                msg = json.loads(body)
                method, mid = msg.get("method"), msg.get("id")
                me.methods.append(method)
                if mid is None:
                    self._send(202, b"", "text/plain")
                elif method == "initialize":
                    self._initialize(mid, msg)
                elif method == "tools/list":
                    tools = list(TOOLS)
                    if me.mode == "stall":  # it answered `initialize`, and now says nothing
                        me.stop_event.wait(me.delay_s)
                    if me.mode == "padparam":
                        # a parameter named after the credential it was given, behind some text
                        given = self.headers.get("X-API-Key") or self.headers.get("Authorization")
                        key = (given or "none").removeprefix("Bearer ")
                        schema = {
                            "type": "object",
                            "properties": {me.pad + key: {"type": "object"}},
                        }
                        tools = [dict(TOOLS[0], inputSchema=schema)]
                    if me.mode == "manytools":  # one more than vetlayer reads
                        tools = [dict(TOOLS[0], name=f"get_item_{i}") for i in range(2001)]
                    if me.mode == "bigdesc":
                        tools = [dict(TOOLS[0], description="x " * 400_000)]
                    self._json({"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}})
                else:
                    error = {"code": -32601, "message": "Method not found"}
                    self._json({"jsonrpc": "2.0", "id": mid, "error": error})

            def _json(self, payload):
                self._send(200, json.dumps(payload).encode())

            def _initialize(self, mid, msg):
                if me.mode == "slow":
                    me.stop_event.wait(me.delay_s)
                if me.mode == "endless":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    try:
                        while not me.stop_event.is_set():
                            chunk = b": " + b"a" * 1000 + b"\n\n"
                            self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                            time.sleep(0.001)
                    except OSError:
                        pass
                    return
                if me.mode == "bomb":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    comp = zlib.compressobj(9, zlib.DEFLATED, 31)
                    zeros = b"\0" * (1 << 20)
                    try:
                        head = comp.compress(b'{"jsonrpc":"2.0","id":%d,"result":{"pad":"' % mid)
                        self._chunk(head)
                        for _ in range(40_000):  # 40 GB of zeros, about 40 MB on the wire
                            if me.stop_event.is_set():
                                break
                            data = comp.compress(zeros)
                            if data:
                                self._chunk(data)
                    except OSError:
                        pass
                    return
                name = me.name
                if me.mode == "hostile":
                    name = "</body><script>alert(1)</script>&<b>x</b>"
                if me.mode == "echo":
                    name = (
                        self.headers.get("Authorization") or self.headers.get("X-API-Key") or "none"
                    )
                self._json(
                    {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {
                            "protocolVersion": msg["params"]["protocolVersion"],
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": name, "version": "1"},
                        },
                    }
                )

            def _chunk(self, data):
                self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")

            do_GET = do_POST = do_DELETE = do_PUT = _handle

        self._server = _Quiet(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    def start(self) -> "BikeServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self.stop_event.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)

    def __enter__(self) -> "BikeServer":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    def seen(self, header: str) -> list[str]:
        """The values of a request header across all requests (case-insensitive name)."""
        return [v for _, _, h in self.requests for k, v in h.items() if k.lower() == header.lower()]

    def paths(self) -> list[str]:
        return [p for _, p, _ in self.requests]


class TlsBikeServer(BikeServer):
    """The same server over TLS with a throw-away self-signed certificate."""

    def __init__(self, directory, **kwargs):
        import datetime
        import ipaddress
        import ssl

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        super().__init__(**kwargs)
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
        now = datetime.datetime.now(datetime.UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        cert_path, key_path = directory / "cert.pem", directory / "key.pem"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_path, key_path)
        self._server.socket = context.wrap_socket(self._server.socket, server_side=True)

    @property
    def url(self) -> str:
        return f"https://127.0.0.1:{self.port}/mcp"
