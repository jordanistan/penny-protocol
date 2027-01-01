"""Regression tests for defects found in the 2027-01-01 release rehearsal.

Each test names its defect ID from RELEASE_READINESS.md. Fixtures are synthetic.
"""
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import app  # noqa: E402
import competition  # noqa: E402
import inference  # noqa: E402
import research  # noqa: E402
import storage  # noqa: E402
from engine import COINS, initial, quote, step  # noqa: E402
from protocol import MessageBus  # noqa: E402
from redteam import rising_bars  # noqa: E402
from websocket_feed import CoinbaseWebSocketFeed  # noqa: E402

NOW = datetime(2027, 1, 1, 6, 0, 30, tzinfo=timezone.utc)


def tearDownModule():
    _TMP.cleanup()


def quotes(at, price="100"):
    return {c: dict(bid=price, ask=str(D(price) * D("1.0001")), bid_size="100", ask_size="100",
                    base_increment="0.00000001", quote_increment="0.01", min_notional="1",
                    trading_enabled=True, time=at.isoformat()) for c in COINS}


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        self.health = mock.patch.object(app, "STORAGE", app.StorageHealth())
        self.health.start()

    def tearDown(self):
        self.health.stop()
        self.server.shutdown()
        self.server.server_close()


class ControlPortTests(unittest.TestCase):
    """QA-1: every control returned 403 when the dashboard was published on another port."""

    def test_default_port_behaviour_is_unchanged(self):
        self.assertTrue(app.allowed_origin("http://localhost:8080", "localhost:8080"))
        self.assertFalse(app.allowed_origin("http://localhost:18080", "localhost:18080"))

    def test_configured_public_port_is_accepted_same_origin_only(self):
        with mock.patch.object(app, "PUBLIC_PORT", "18080"):
            self.assertTrue(app.allowed_origin("http://127.0.0.1:18080", "127.0.0.1:18080"))
            self.assertTrue(app.allowed_origin("http://localhost:18080", "localhost:18080"))
            self.assertFalse(app.allowed_origin("http://localhost:8080", "localhost:8080"))
            self.assertFalse(app.allowed_origin("http://localhost:3000", "localhost:18080"))
            self.assertFalse(app.allowed_origin("http://evil.example:18080", "evil.example:18080"))
            self.assertFalse(app.allowed_origin("", "localhost:18080"))

    def test_public_port_setting_is_validated(self):
        self.assertEqual(app.public_port("18080"), "18080")
        for bad in (None, "", "0", "65536", "80a", "²", " 8080", "8080/evil"):
            self.assertEqual(app.public_port(bad), "8080", bad)

    def test_probe_detects_a_missing_origin_check_on_any_port(self):
        host_only = lambda origin, host: host in (f"localhost:{app.PUBLIC_PORT}", f"127.0.0.1:{app.PUBLIC_PORT}")
        for port in ("8080", "18080"):
            with mock.patch.object(app, "PUBLIC_PORT", port), mock.patch.object(app, "allowed_origin", host_only):
                ok, detail = app.probe_control_origin()
            self.assertFalse(ok, f"port {port}: {detail}")

    def test_red_team_probe_still_reports_no_leaks(self):
        ok, detail = app.probe_control_origin()
        self.assertTrue(ok, detail)
        with mock.patch.object(app, "PUBLIC_PORT", "18080"):
            ok, detail = app.probe_control_origin()
        self.assertTrue(ok, detail)


class ArchiveTests(unittest.TestCase):
    """QA-3: two New company resets within one second overwrote the first archive."""

    def test_same_second_resets_keep_both_ledgers(self):
        fixed = datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        class Frozen(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(app, "datetime", Frozen):
            db = Path(directory) / "penny.sqlite3"
            for cash in ("42", "7"):
                s = initial(); s["cash"] = cash; storage.save(db, s)
                code, body = app.control("/api/new-company", {"confirm": "NEW COMPANY"}, db=db, bus=MessageBus())
                self.assertEqual(code, 200)
            archived = sorted((Path(directory) / "archive").glob("*.sqlite3"))
            self.assertEqual(len(archived), 2)
            self.assertEqual(sorted(storage.load(a, initial)["cash"] for a in archived), ["42", "7"])


class ArchiveNameTests(unittest.TestCase):
    def test_glob_characters_in_db_name_do_not_defeat_uniqueness(self):
        fixed = datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        class Frozen(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(app, "datetime", Frozen):
            db = Path(directory) / "penny[1].sqlite3"
            for cash in ("1", "2", "3"):
                s = initial(); s["cash"] = cash; storage.save(db, s)
                app.control("/api/new-company", {"confirm": "NEW COMPANY"}, db=db, bus=MessageBus())
            archived = [p for p in (Path(directory) / "archive").iterdir() if p.name.endswith(".sqlite3")]
        self.assertEqual(len(archived), 3)


class ClockSkewTests(unittest.TestCase):
    """QA-5: a host clock one second behind Coinbase rejected every quote, so the engine never traded."""

    def test_engine_accepts_quotes_slightly_in_the_future(self):
        s = initial(NOW); s["bars"] = rising_bars(NOW)
        step(s, quotes(NOW + timedelta(seconds=1)), NOW)
        self.assertNotIn("unavailable", s["status"])
        self.assertTrue(s["positions"])

    def test_engine_still_rejects_quotes_far_in_the_future(self):
        s = initial(NOW); s["bars"] = rising_bars(NOW)
        step(s, quotes(NOW + timedelta(seconds=30)), NOW)
        self.assertIn("unavailable", s["status"])
        self.assertFalse(s["positions"])

    def test_sandbox_freshness_matches_engine(self):
        fresh = competition.fresh_quotes({"BTC-USD": {"time": (NOW + timedelta(seconds=1)).isoformat()},
                                          "ETH-USD": {"time": (NOW + timedelta(seconds=30)).isoformat()}}, NOW)
        self.assertEqual(list(fresh), ["BTC-USD"])


class SequenceTests(unittest.TestCase):
    """QA-6: heartbeats ran ahead of batched tickers on a shared sequence counter, dropping valid tickers."""

    def setUp(self):
        self.feed = CoinbaseWebSocketFeed(clock=lambda: 10.0)
        self.feed.connected = True

    def ticker(self, sequence, bid="100"):
        return {"type": "ticker", "product_id": "BTC-USD", "sequence": sequence, "best_bid": bid, "best_ask": "101",
                "best_bid_size": "2", "best_ask_size": "3", "time": datetime.now(timezone.utc).isoformat()}

    def test_batched_ticker_behind_heartbeat_is_kept(self):
        self.assertTrue(self.feed.process(self.ticker(80)))
        self.assertTrue(self.feed.process({"type": "heartbeat", "product_id": "BTC-USD", "sequence": 120}))
        self.assertTrue(self.feed.process(self.ticker(95, bid="99")))
        self.assertEqual(self.feed.latest()["BTC-USD"]["bid"], "99")

    def test_stale_ticker_is_still_ignored(self):
        self.assertTrue(self.feed.process(self.ticker(95)))
        self.assertFalse(self.feed.process(self.ticker(95, bid="1")))
        self.assertFalse(self.feed.process(self.ticker(94, bid="1")))
        self.assertEqual(self.feed.latest()["BTC-USD"]["bid"], "100")


class ExtremeQuoteTests(unittest.TestCase):
    """QA-7: a finite but absurd price raised decimal.Overflow inside step(), losing the whole cycle."""

    def test_parser_rejects_absurd_magnitudes(self):
        at = datetime.now(timezone.utc).isoformat()
        for bid, ask in (("1e-999999999", "1"), ("1", "1e999999999"), ("1e-20", "1")):
            with self.assertRaises(ValueError, msg=(bid, ask)):
                quote(dict(bid=bid, ask=ask, time=at))
        with self.assertRaises(ValueError):
            quote(dict(bid="1", ask="1", bid_size="1e999999999", time=at))

    def test_product_rules_reject_absurd_increments(self):
        # Independent review: base_increment 1e-999999999 passed parse_product and overflowed in step().
        import marketdata
        for field in ("base_increment", "quote_increment", "min_market_funds"):
            raw = {"id": "BTC-USD", "quote_currency": "USD", "base_increment": "0.00000001",
                   "quote_increment": "0.01", "min_market_funds": "1", "status": "online"}
            raw[field] = "1e-999999999"
            with self.assertRaises(ValueError, msg=field):
                marketdata.parse_product(raw, "BTC-USD")

    def test_real_coinbase_rule_values_still_parse(self):
        import marketdata
        rule = marketdata.parse_product({"id": "BTC-USD", "quote_currency": "USD", "base_increment": "0.00000001",
                                         "quote_increment": "0.01", "min_market_funds": "1", "status": "online"},
                                        "BTC-USD")
        self.assertEqual(rule["base_increment"], "1E-8")

    def test_ordinary_prices_still_parse(self):
        at = datetime.now(timezone.utc).isoformat()
        for bid, ask in (("0.00001234", "0.00001240"), ("98765.43", "98765.44")):
            self.assertEqual(quote(dict(bid=bid, ask=ask, time=at))["bid"], bid)


class UnicodeDigitTests(ServerCase):
    """QA-8 / SEC-5: str.isdigit() accepts '²', which int() rejects; requests got no response."""

    def test_messages_limit_rejects_non_ascii_digits(self):
        for limit in ("%C2%B2", "%E2%91%A0", "%EF%BC%95"):
            code, _ = app.messages_api(f"/api/messages?limit={limit}", MessageBus())
            self.assertEqual(code, 400, limit)

    def test_post_with_non_ascii_content_length_gets_a_reply(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(f"POST /api/halt HTTP/1.1\r\nHost: localhost:8080\r\nOrigin: http://localhost:8080\r\n"
                         f"Content-Length: ²\r\n\r\n".encode("latin-1"))
            reply = sock.recv(200)
        self.assertRegex(reply, rb"^HTTP/1\.[01] 4\d\d ")

    def test_research_non_ascii_length_does_not_abort_the_fetch(self):
        class Response:
            status = 200
            def getheader(self, name):
                return {"Content-Type": "application/rss+xml", "Content-Length": "²"}.get(name)
            def read(self, n):
                return b"<rss/>"

        class Conn:
            def __init__(self, host, address): pass
            def request(self, *args, **kwargs): pass
            def getresponse(self): return Response()
            def close(self): pass

        resolve = lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("23.0.0.1", port))]
        body = research.https_get("https://www.federalreserve.gov/feeds/press_all.xml", resolver=resolve,
                                  connection_class=Conn)
        self.assertEqual(body, b"<rss/>")


class SlowClientTests(ServerCase):
    """QA-9 / SEC-4: a client that never finished its request held a server thread forever."""

    def test_handler_has_a_bounded_socket_timeout(self):
        self.assertIsNotNone(app.Handler.timeout)
        self.assertLessEqual(app.Handler.timeout, 60)

    def test_stalled_body_is_dropped_after_the_timeout(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(app, "DB", Path(directory) / "slow.sqlite3"), \
                mock.patch.object(app.Handler, "timeout", 0.5):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                sock.sendall(b"POST /api/halt HTTP/1.1\r\nHost: localhost:8080\r\nOrigin: http://localhost:8080\r\n"
                             b"Content-Length: 100\r\n\r\n{")
                started = time.monotonic()
                sock.recv(200)  # returns b"" (or an error reply) once the server gives up
                self.assertLess(time.monotonic() - started, 4)
            time.sleep(0.2)
            self.assertTrue(app.STORAGE.status()["ok"], "a stalled client is not a storage failure")
            state = app.load()
        self.assertFalse(state.get("halted"), "a truncated body must never be acted on")


class ClientDisconnectTests(ServerCase):
    def test_client_disconnect_during_post_is_not_a_storage_failure(self):
        with mock.patch.object(app, "control", side_effect=ConnectionResetError("peer reset")):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                sock.sendall(b"POST /api/halt HTTP/1.1\r\nHost: localhost:8080\r\nOrigin: http://localhost:8080\r\n"
                             b"Content-Length: 2\r\n\r\n{}")
                sock.recv(200)
        time.sleep(0.2)
        self.assertTrue(app.STORAGE.status()["ok"])


class FramingTests(ServerCase):
    """SEC-2: the dashboard could be framed by another site (clickjacking the controls)."""

    def test_responses_forbid_framing(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(app, "DB", Path(directory) / "frame.sqlite3"):
            self.check_framing_headers()

    def check_framing_headers(self):
        for path in ("/", "/api/state"):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            # SEC-3: send the dashboard Host, so this checks the real page rather than the 403 refusal.
            conn.request("GET", path, headers={"Host": f"localhost:{app.PUBLIC_PORT}"})
            response = conn.getresponse(); response.read(); conn.close()
            self.assertEqual(response.status, 200, path)
            self.assertEqual(response.getheader("X-Frame-Options"), "DENY", path)
            self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy") or "", path)


class ModelProxyTests(unittest.TestCase):
    """SEC-6: urllib's default opener honoured http_proxy, sending prompts to a proxy instead of the local model."""

    def test_model_request_ignores_proxy_environment(self):
        hits = {"model": 0, "proxy": 0}

        def handler(name):
            class H(BaseHTTPRequestHandler):
                def do_POST(self):
                    hits[name] += 1
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    reply = json.dumps({"message": {"content": json.dumps({"kind": "REPORT", "summary": "ok"})},
                                        "prompt_eval_count": 1, "eval_count": 1}).encode()
                    self.send_response(200); self.send_header("Content-Length", str(len(reply))); self.end_headers()
                    self.wfile.write(reply)
                def log_message(self, *args): pass
            return H

        servers = {n: ThreadingHTTPServer(("127.0.0.1", 0), handler(n)) for n in hits}
        for server in servers.values():
            threading.Thread(target=server.serve_forever, daemon=True).start()
        proxy = f"http://127.0.0.1:{servers['proxy'].server_address[1]}"
        try:
            with mock.patch.dict(os.environ, {"http_proxy": proxy, "HTTP_PROXY": proxy, "no_proxy": "", "NO_PROXY": ""}):
                inference.ollama_chat(f"http://127.0.0.1:{servers['model'].server_address[1]}", "m",
                                      [{"role": "user", "content": "x"}])
        finally:
            for server in servers.values():
                server.shutdown(); server.server_close()
        self.assertEqual(hits, {"model": 1, "proxy": 0})


class SastGateTests(unittest.TestCase):
    """SEC-8: Bandit 1.8.6 cannot parse Python >= 3.14 and exits 0 while scanning nothing."""

    def test_ci_bandit_supports_the_ci_python_and_fails_closed(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertNotIn("bandit==1.8.", workflow)
        live = [l.strip() for l in workflow.splitlines() if not l.strip().startswith("#")]
        self.assertTrue(any(l.startswith("bandit ") and "-f json" in l and '["errors"]' in l and "sys.exit" in l for l in live),
                        "CI must fail when Bandit reports files it could not scan")


if __name__ == "__main__":
    unittest.main()
