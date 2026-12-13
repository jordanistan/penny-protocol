import json
import struct
import threading
import unittest
from datetime import datetime, timezone

from websocket_feed import CoinbaseWebSocketFeed, FeedError, WebSocketConnection


NOW = datetime.now(timezone.utc).isoformat()


class FakeSocket:
    def __init__(self, incoming=b""):
        self.incoming = incoming
        self.sent = bytearray()
        self.closed = False

    def recv(self, count):
        result, self.incoming = self.incoming[:count], self.incoming[count:]
        return result

    def sendall(self, data):
        self.sent.extend(data)

    def close(self):
        self.closed = True


class BrokenConnection:
    def __init__(self):
        self.subscription = None
        self.closed = False

    def send_json(self, message):
        self.subscription = message

    def receive_json(self):
        raise FeedError("test disconnect")

    def close(self):
        self.closed = True


def server_frame(payload, opcode=1, final=True):
    payload = payload if isinstance(payload, bytes) else payload.encode()
    first = (0x80 if final else 0) | opcode
    if len(payload) < 126:
        return bytes((first, len(payload))) + payload
    return bytes((first, 126)) + struct.pack("!H", len(payload)) + payload


class ProtocolTests(unittest.TestCase):
    def test_reads_fragmented_json_and_answers_ping(self):
        body = json.dumps({"type": "subscriptions"}).encode()
        incoming = server_frame(b"ok", opcode=9) + server_frame(body[:5], final=False) + server_frame(body[5:], opcode=0)
        raw = FakeSocket(incoming)
        connection = WebSocketConnection(raw)
        self.assertEqual(connection.receive_json()["type"], "subscriptions")
        self.assertEqual(raw.sent[0] & 0x0F, 0xA)

    def test_rejects_oversized_frame_before_reading_payload(self):
        raw = FakeSocket(bytes((0x81, 127)) + struct.pack("!Q", 1_048_577))
        with self.assertRaisesRegex(FeedError, "invalid WebSocket frame"):
            WebSocketConnection(raw).receive_json()

    def test_rejects_oversized_control_frame(self):
        raw = FakeSocket(bytes((0x89, 126)) + struct.pack("!H", 126))
        with self.assertRaisesRegex(FeedError, "invalid WebSocket frame"):
            WebSocketConnection(raw).receive_json()


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.now = [10.0]
        self.feed = CoinbaseWebSocketFeed(clock=lambda: self.now[0])
        self.feed.connected = True

    def ticker(self, sequence=1, product="BTC-USD"):
        return {"type": "ticker", "product_id": product, "sequence": sequence, "best_bid": "100", "best_ask": "101", "best_bid_size": "2", "best_ask_size": "3", "time": NOW}

    def test_subscription_is_public_batched_and_bounded(self):
        subscription = self.feed.subscription()
        self.assertEqual(subscription["type"], "subscribe")
        self.assertEqual(subscription["channels"], ["ticker_batch", "heartbeat"])
        self.assertEqual(len(subscription["product_ids"]), 5)
        self.assertNotIn("key", subscription)

    def test_ticker_is_validated_and_expires(self):
        self.assertTrue(self.feed.process(self.ticker()))
        self.assertEqual(self.feed.latest()["BTC-USD"]["bid"], "100")
        self.now[0] += 16
        self.assertEqual(self.feed.latest(max_age=15), {})

    def test_heartbeat_health_expires(self):
        heartbeat = {"type": "heartbeat", "product_id": "BTC-USD", "sequence": 1}
        self.assertTrue(self.feed.process(heartbeat))
        self.assertEqual(self.feed.health()["active_heartbeats"], 1)
        self.now[0] += 6
        self.assertEqual(self.feed.health()["active_heartbeats"], 0)

    def test_out_of_order_is_ignored_and_gap_is_counted(self):
        self.feed.process(self.ticker(10))
        self.assertFalse(self.feed.process(self.ticker(9)))
        self.assertTrue(self.feed.process(self.ticker(12)))
        self.assertEqual(self.feed.health()["sequence_gaps"], 1)

    def test_malformed_ticker_does_not_advance_sequence(self):
        malformed = self.ticker(100)
        del malformed["best_ask"]
        self.assertFalse(self.feed.process(malformed))
        self.assertTrue(self.feed.process(self.ticker(1)))
        self.assertEqual(self.feed.latest()["BTC-USD"]["ask"], "101")

    def test_error_message_forces_reconnect(self):
        with self.assertRaisesRegex(FeedError, "rate limit"):
            self.feed.process({"type": "error", "message": "rate limit"})

    def test_disconnect_is_closed_and_retried_with_backoff(self):
        stop = threading.Event()
        connection = BrokenConnection()
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            stop.set()

        feed = CoinbaseWebSocketFeed(connection_factory=lambda: connection, sleeper=sleep)
        with self.assertLogs(level="WARNING"):
            feed.run_forever(stop)
        self.assertEqual(sleeps, [1])
        self.assertEqual(feed.health()["reconnects"], 1)
        self.assertTrue(connection.closed)
        self.assertEqual(connection.subscription["channels"], ["ticker_batch", "heartbeat"])


if __name__ == "__main__":
    unittest.main()
