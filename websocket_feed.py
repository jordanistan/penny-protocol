"""Small public Coinbase WebSocket client with no trading capabilities."""

import base64
import hashlib
import json
import logging
import os
import socket
import ssl
import struct
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from engine import COINS, quote


PUBLIC_FEED = "wss://ws-feed.exchange.coinbase.com"
MAX_MESSAGE_BYTES = 1_048_576


class FeedError(RuntimeError):
    pass


class WebSocketConnection:
    """Minimal RFC 6455 TLS client for JSON text and control frames."""

    def __init__(self, raw_socket, initial=b""):
        self.socket = raw_socket
        self.buffer = initial

    @classmethod
    def open(cls, url=PUBLIC_FEED, timeout=8):
        parsed = urlsplit(url)
        if parsed.scheme != "wss" or parsed.hostname != "ws-feed.exchange.coinbase.com":
            raise ValueError("only the fixed public Coinbase WebSocket is allowed")
        port = parsed.port or 443
        raw = socket.create_connection((parsed.hostname, port), timeout=timeout)
        wrapped = ssl.create_default_context().wrap_socket(raw, server_hostname=parsed.hostname)
        wrapped.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parsed.path or "/"
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {parsed.hostname}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\nUser-Agent: PennyProtocol/0.2\r\n\r\n"
        ).encode("ascii")
        wrapped.sendall(request)
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = wrapped.recv(4096)
            if not chunk or len(response) + len(chunk) > 16_384:
                wrapped.close()
                raise FeedError("invalid WebSocket handshake")
            response += chunk
        header, initial = response.split(b"\r\n\r\n", 1)
        lines = header.decode("iso-8859-1").split("\r\n")
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                name, value = line.split(":", 1)
                headers[name.lower()] = value.strip()
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode(), usedforsecurity=False).digest()
        ).decode("ascii")
        upgraded = headers.get("upgrade", "").lower() == "websocket" and "upgrade" in headers.get("connection", "").lower()
        if not lines[0].startswith("HTTP/1.1 101 ") or not upgraded or headers.get("sec-websocket-accept") != expected:
            wrapped.close()
            raise FeedError("WebSocket upgrade rejected")
        return cls(wrapped, initial)

    def _read(self, count):
        while len(self.buffer) < count:
            chunk = self.socket.recv(max(4096, count - len(self.buffer)))
            if not chunk:
                raise FeedError("WebSocket closed")
            self.buffer += chunk
        result, self.buffer = self.buffer[:count], self.buffer[count:]
        return result

    def send_frame(self, opcode, payload=b""):
        mask = os.urandom(4)
        length = len(payload)
        if length < 126:
            header = bytes((0x80 | opcode, 0x80 | length))
        elif length <= 65_535:
            header = bytes((0x80 | opcode, 0xFE)) + struct.pack("!H", length)
        else:
            header = bytes((0x80 | opcode, 0xFF)) + struct.pack("!Q", length)
        masked = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        self.socket.sendall(header + mask + masked)

    def send_json(self, message):
        self.send_frame(0x1, json.dumps(message, separators=(",", ":")).encode())

    def receive_json(self):
        fragments = bytearray()
        while True:
            first, second = self._read(2)
            final, opcode, masked = bool(first & 0x80), first & 0x0F, bool(second & 0x80)
            if first & 0x70:
                raise FeedError("unsupported WebSocket extension")
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read(8))[0]
            if masked or length > MAX_MESSAGE_BYTES or (opcode >= 0x8 and (not final or length > 125)):
                raise FeedError("invalid WebSocket frame")
            payload = self._read(length)
            if opcode == 0x8:
                raise FeedError("WebSocket close frame")
            if opcode == 0x9:
                self.send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            if opcode not in (0x0, 0x1) or (opcode == 0x0 and not fragments) or (opcode == 0x1 and fragments):
                raise FeedError("unsupported WebSocket frame")
            fragments.extend(payload)
            if len(fragments) > MAX_MESSAGE_BYTES:
                raise FeedError("WebSocket message too large")
            if final:
                try:
                    message = json.loads(fragments.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise FeedError("invalid WebSocket JSON") from exc
                if not isinstance(message, dict):
                    raise FeedError("WebSocket message must be an object")
                return message

    def close(self):
        try:
            self.send_frame(0x8)
        except OSError:
            pass
        self.socket.close()


class CoinbaseWebSocketFeed:
    """Maintain fresh, self-contained ticker snapshots in one bounded thread."""

    def __init__(self, connection_factory=WebSocketConnection.open, clock=time.monotonic, sleeper=time.sleep):
        self.connection_factory = connection_factory
        self.clock = clock
        self.sleeper = sleeper
        self.lock = threading.Lock()
        self.quotes = {}
        self.sequences = {}
        self.last_heartbeat = {}
        self.connected = False
        self.reconnects = 0
        self.sequence_gaps = 0
        self.last_error = None

    @staticmethod
    def subscription():
        return {"type": "subscribe", "product_ids": list(COINS), "channels": ["ticker_batch", "heartbeat"]}

    def process(self, message):
        kind = message.get("type")
        if kind == "error":
            raise FeedError(str(message.get("message", "Coinbase feed error"))[:200])
        if kind not in ("ticker", "heartbeat"):
            return False
        product = message.get("product_id")
        if product not in COINS or not isinstance(message.get("sequence"), int):
            return False
        parsed = None
        if kind == "ticker":
            if not all(key in message for key in ("best_bid", "best_ask", "best_bid_size", "best_ask_size", "time")):
                return False
            parsed = quote({"bid": message["best_bid"], "ask": message["best_ask"], "bid_size": message["best_bid_size"], "ask_size": message["best_ask_size"], "time": message["time"]})
        sequence = message["sequence"]
        with self.lock:
            # Tickers and heartbeats are tracked separately: batched tickers trail the 1 s heartbeats.
            previous = self.sequences.get((kind, product))
            if previous is not None and sequence <= previous:
                return False
            if previous is not None and sequence > previous + 1:
                self.sequence_gaps += 1
            self.sequences[(kind, product)] = sequence
            if kind == "heartbeat":
                self.last_heartbeat[product] = self.clock()
                return True
        with self.lock:
            self.quotes[product] = (parsed, self.clock())
        return True

    def latest(self, max_age=90):
        now = self.clock()
        with self.lock:
            if not self.connected:
                return {}
            return {product: value for product, (value, received) in self.quotes.items() if now - received <= max_age}

    def health(self):
        now = self.clock()
        with self.lock:
            active_heartbeats = sum(now - received <= 5 for received in self.last_heartbeat.values())
            return {"connected": self.connected, "active_heartbeats": active_heartbeats, "reconnects": self.reconnects, "sequence_gaps": self.sequence_gaps, "last_error": self.last_error}

    def run_forever(self, stop):
        backoff = 1
        while not stop.is_set():
            connection = None
            try:
                connection = self.connection_factory()
                connection.send_json(self.subscription())
                with self.lock:
                    self.connected = True
                    self.last_error = None
                while not stop.is_set():
                    if self.process(connection.receive_json()):
                        backoff = 1
            except Exception as exc:
                logging.warning("public WebSocket feed: %s", exc)
                with self.lock:
                    self.connected = False
                    self.last_error = str(exc)[:200]
                    self.reconnects += 1
                if not stop.is_set():
                    self.sleeper(backoff)
                    backoff = min(backoff * 2, 30)
            finally:
                if connection is not None:
                    connection.close()

    def start(self, stop):
        thread = threading.Thread(target=self.run_forever, args=(stop,), daemon=True, name="coinbase-public-feed")
        thread.start()
        return thread
