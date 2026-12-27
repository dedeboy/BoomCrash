"""Minimal RFC 6455 WebSocket client over TLS (stdlib only).

Enough for the Deriv API: text frames, ping/pong, close handshake.
No third-party dependency, so it runs on Termux / Android / iOS as-is.
"""
from __future__ import annotations

import base64
import os
import socket
import ssl
import struct
from urllib.parse import urlparse

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WSError(RuntimeError):
    pass


class WSClient:
    def __init__(self, url: str, timeout: float = 30.0) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in ("ws", "wss"):
            raise WSError(f"unsupported scheme: {parsed.scheme}")
        self.host = parsed.hostname or "localhost"
        self.port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        self.path = parsed.path or "/"
        if parsed.query:
            self.path += "?" + parsed.query
        self.secure = parsed.scheme == "wss"
        self.timeout = timeout
        self._sock: socket.socket | ssl.SSLSocket | None = None
        self._buffer = b""

    def connect(self) -> None:
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        if self.secure:
            ctx = ssl.create_default_context()
            try:
                import certifi
                ctx.load_verify_locations(cafile=certifi.where())
            except Exception:
                pass
            self._sock = ctx.wrap_socket(raw, server_hostname=self.host)
        else:
            self._sock = raw
        self._sock.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        )
        self._sock.sendall(req.encode())
        head = self._read_until(b"\r\n\r\n")
        status = head.split(b"\r\n", 1)[0].decode(errors="replace")
        if "101" not in status:
            raise WSError(f"handshake failed: {status}")
        expect = base64.b64encode(
            __import__("hashlib").sha1((key + _GUID).encode()).digest()
        ).decode()
        expect_header = f"sec-websocket-accept: {expect}".lower().encode()
        if expect_header not in head.lower():
            raise WSError("handshake accept mismatch")

    def _read_until(self, marker: bytes) -> bytes:
        assert self._sock is not None
        while marker not in self._buffer:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise WSError("connection closed during handshake")
            self._buffer += chunk
        idx = self._buffer.index(marker) + len(marker)
        out, self._buffer = self._buffer[:idx], self._buffer[idx:]
        return out

    def _read_exact(self, n: int) -> bytes:
        assert self._sock is not None
        while len(self._buffer) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buffer)))
            if not chunk:
                raise WSError("connection closed")
            self._buffer += chunk
        out, self._buffer = self._buffer[:n], self._buffer[n:]
        return out

    def send(self, text: str) -> None:
        payload = text.encode()
        header = bytearray()
        header.append(0x81)  # FIN + text
        mask_bit = 0x80
        n = len(payload)
        if n < 126:
            header.append(mask_bit | n)
        elif n < (1 << 16):
            header.append(mask_bit | 126)
            header += struct.pack(">H", n)
        else:
            header.append(mask_bit | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        assert self._sock is not None
        self._sock.sendall(bytes(header) + masked)

    def recv(self) -> str:
        while True:
            b0, b1 = self._read_exact(2)
            fin = b0 & 0x80
            opcode = b0 & 0x0F
            masked = b1 & 0x80
            length = b1 & 0x7F
            if length == 126:
                (length,) = struct.unpack(">H", self._read_exact(2))
            elif length == 127:
                (length,) = struct.unpack(">Q", self._read_exact(8))
            mask = self._read_exact(4) if masked else b""
            data = self._read_exact(length) if length else b""
            if masked:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:
                self.close()
                raise WSError("closed by peer")
            if opcode == 0x9:
                self._send_frame(0x8A, data)
                continue
            if opcode in (0x1, 0x2):
                if not fin:
                    raise WSError("fragmented frames unsupported")
                return data.decode(errors="replace")

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        header = bytearray([opcode | 0x80])
        mask_bit = 0x80
        n = len(payload)
        if n < 126:
            header.append(mask_bit | n)
        elif n < (1 << 16):
            header.append(mask_bit | 126)
            header += struct.pack(">H", n)
        else:
            header.append(mask_bit | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        assert self._sock is not None
        self._sock.sendall(bytes(header) + masked)

    def send_json(self, obj: dict) -> None:
        import json

        self.send(json.dumps(obj))

    def recv_json(self) -> dict:
        import json

        return json.loads(self.recv())

    def close(self) -> None:
        if self._sock is None:
            return
        sock = self._sock
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            sock.close()
        finally:
            self._sock = None

    def __enter__(self) -> "WSClient":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.close()
