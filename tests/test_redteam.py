import os
import re
import socket
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import app  # noqa: E402
import engine  # noqa: E402
import guardian  # noqa: E402
import inference  # noqa: E402
import protocol  # noqa: E402
import redteam  # noqa: E402
import research  # noqa: E402
from protocol import Message, MessageBus, ProtocolError  # noqa: E402

ALL = redteam.CORE_PROBES + app.APP_PROBES


def tearDownModule():
    _TMP.cleanup()


def result(key):
    probe = next(p for p in ALL if p.key == key)
    return redteam.run_sweep((probe,))[0]


class PermissiveBus(MessageBus):
    def post(self, message, coalesce=None):
        return "msg-000000000001"


class SweepTests(unittest.TestCase):
    def test_every_defence_holds_today(self):
        results = redteam.run_sweep(ALL)
        self.assertEqual(len(results), 12)
        self.assertEqual([r["probe"] for r in results if not r["held"]], [])

    def test_each_probe_catches_a_planted_weakness(self):
        # A probe that cannot fail is worthless: break each defence and the matching probe must notice.
        planted = {
            "quote-ingestion": mock.patch.object(engine, "quote", lambda raw, now=None: raw),
            "guardian-invalid-quote": mock.patch.object(guardian, "quote_problem", lambda q: None),
            "guardian-limits": mock.patch.object(guardian, "entry_check", lambda *a, **k: (D(10), None)),
            "engine-invalid-quote": mock.patch.object(engine, "quote_problem", lambda q: None),
            "research-injection": mock.patch.object(research, "INJECTION", re.compile(r"(?!x)x")),
            "research-xml": mock.patch.object(research, "parse_feed", lambda body, source, now: ([], {})),
            "research-rebinding": mock.patch.object(research, "public_addresses", lambda *a, **k: ["127.0.0.1"]),
            "model-escalation": mock.patch.object(protocol, "MODEL_FORBIDDEN_KINDS", set()),
            "message-forgery": mock.patch.object(redteam, "MessageBus", PermissiveBus),
            "model-endpoint": mock.patch.object(inference, "validate_endpoint", lambda url, resolver=None: url),
            "control-origin": mock.patch.object(app, "allowed_origin", lambda origin, host: True),
            "api-parameters": mock.patch.object(app, "messages_api", lambda path, bus=None: (200, {})),
        }
        self.assertEqual(sorted(planted), sorted(p.key for p in ALL))
        for key, patch in planted.items():
            with self.subTest(probe=key), patch:
                self.assertFalse(result(key)["held"], f"{key} did not notice the planted weakness")

    def test_probes_never_use_the_network(self):
        def refuse(*a, **k):
            raise AssertionError("probe attempted network access")
        with mock.patch.object(socket, "getaddrinfo", refuse), mock.patch.object(socket, "create_connection", refuse), \
                mock.patch.object(socket.socket, "connect", refuse):
            results = redteam.run_sweep(ALL)
        self.assertEqual([r for r in results if not r["held"]], [])

    def test_crashing_probe_is_a_failure_not_a_crash(self):
        boom = redteam.Probe("boom", "Ace", "x", lambda: 1 / 0)
        (r,) = redteam.run_sweep((boom,))
        self.assertFalse(r["held"])
        self.assertIn("ZeroDivisionError", r["detail"])

    def test_engine_probe_rejects_itself_when_its_control_fails(self):
        with mock.patch.object(engine, "buy_fill", lambda *a, **k: {"filled": False, "reason": "x"}):
            r = result("engine-invalid-quote")
        self.assertFalse(r["held"])
        self.assertIn("probe is invalid", r["detail"])


class PublishTests(unittest.TestCase):
    NOW = "2026-12-13T12:00:00+00:00"

    def test_clean_sweeps_fold_and_failures_challenge_the_owner(self):
        bus = MessageBus()
        clean = redteam.run_sweep(redteam.CORE_PROBES)
        redteam.publish_sweep(clean, bus, self.NOW)
        redteam.publish_sweep(clean, bus, self.NOW)
        (report,) = bus.history()
        self.assertEqual((report["sender"], report["kind"], report["repeats"]), ("Hex", "REPORT", 2))
        self.assertIn("10 of 10 defences held", report["summary"])
        broken = [dict(r) for r in clean]
        broken[1].update(held=False, detail="approved: crossed book")
        ids = redteam.publish_sweep(broken, bus, self.NOW)
        challenge = bus.history()[-1]
        self.assertEqual(len(ids), 2)
        self.assertEqual((challenge["kind"], challenge["recipients"], challenge["in_reply_to"]),
                         ("CHALLENGE", ["Guardian"], ids[0]))
        self.assertIn("FAILED: guardian-invalid-quote (Guardian)", bus.history()[-2]["summary"])

    def test_hex_cannot_approve_execute_or_propose(self):
        for kind in ("VERDICT", "EXECUTION", "PROPOSAL", "ANALYSIS", "OBSERVATION"):
            with self.assertRaises(ProtocolError):
                Message("Hex", kind, self.NOW, "x", evidence=(protocol.Evidence("ledger", "l", self.NOW),),
                        verdict="APPROVE" if kind == "VERDICT" else None)


class QuoteProblemTests(unittest.TestCase):
    def test_reasons(self):
        cases = {("100", "100.1"): None, ("101", "100"): "crossed book", ("0", "1"): "non-positive price",
                 ("NaN", "1"): "non-finite price", ("x", "1"): "unreadable price", (None, "1"): "unreadable price"}
        for (bid, ask), reason in cases.items():
            self.assertEqual(guardian.quote_problem({"bid": bid, "ask": ask}), reason)
        self.assertEqual(guardian.quote_problem({}), "unreadable price")

    def test_engine_treats_invalid_quotes_as_missing(self):
        state, now = engine.initial(), datetime.now(timezone.utc)
        engine.step(state, {"BTC-USD": {"bid": "0", "ask": "1", "time": now.isoformat()}}, now)
        self.assertEqual(state["status"], "feed unavailable — no new fills")


if __name__ == "__main__":
    unittest.main()
