import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import app  # noqa: E402
import meeting  # noqa: E402
from engine import initial  # noqa: E402
from guardian import DEFAULT_LIMITS  # noqa: E402
from protocol import PERMISSIONS, MessageBus  # noqa: E402

NOW = "2026-12-13T12:00:00+00:00"


def tearDownModule():
    _TMP.cleanup()


def context(**overrides):
    base = {"source": "Coinbase public WebSocket", "fresh": 5, "total": 5, "research_enabled": True,
            "research": {"fed": {"failures": 0}, "coinbase": {"failures": 0}}, "model": None,
            "storage": {"ok": True, "error": None}, "leader": None, "eligible": []}
    base.update(overrides)
    return base


def needs(rows):
    return {who: wants for who, _, _, wants in rows}


class RollCallTests(unittest.TestCase):
    def test_healthy_company_only_newton_waits_on_backlog(self):
        rows = meeting.roll_call(initial(), context(), DEFAULT_LIMITS)
        self.assertEqual([r[0] for r in rows], list(meeting.MEETING_ORDER))
        wanted = needs(rows)
        self.assertEqual([who for who, w in wanted.items() if w], ["Newton"])
        self.assertIn("10% sizing", rows[4][2])

    def test_real_problems_become_needs(self):
        state = initial()
        state["halted"] = True
        rows = meeting.roll_call(state, context(
            fresh=2, research_enabled=False, storage={"ok": False, "error": "disk I/O error"},
            model={"dropped_queue_full": 3}, eligible=["momentum"]), DEFAULT_LIMITS)
        wanted = needs(rows)
        self.assertIn("feed recovery", wanted["Scout"][0])
        self.assertIn("PENNY_RESEARCH=1", wanted["Oracle"][0])
        self.assertIn("momentum passed every promotion check", wanted["Sage"][0])
        self.assertIn("release the stop", wanted["Guardian"][0])
        self.assertEqual(len(wanted["Architect"]), 2)
        self.assertIn("2 of 5", rows[0][2])

    def test_drawdown_halt_asks_the_owner_to_review(self):
        state = initial()
        state.update(paused=True, risk_review="drawdown 10.5% from peak $112.00")
        rows = meeting.roll_call(state, context(), DEFAULT_LIMITS)
        self.assertIn("drawdown halt", rows[4][2])
        self.assertIn("resume entries", needs(rows)["Guardian"][0])

    def test_failing_research_source_is_named(self):
        rows = meeting.roll_call(initial(), context(research={"fed": {"failures": 2}}), DEFAULT_LIMITS)
        self.assertIn("fed", rows[1][2])

    def test_staffing_gap_is_the_uncovered_duty(self):
        self.assertEqual(meeting.staffing_gaps(), [])  # Hex covers adversarial testing
        self.assertEqual(meeting.staffing_gaps((("x", "Penny"), ("y", None))), ["y"])

    def test_hex_reports_sweep_and_failures_become_needs(self):
        pending = needs(meeting.roll_call(initial(), context(), DEFAULT_LIMITS))
        self.assertEqual(pending["Hex"], [])
        rows = meeting.roll_call(initial(), context(redteam={"held": 11, "total": 12,
                                                            "failed": [("control-origin", "Penny")]}), DEFAULT_LIMITS)
        self.assertIn("11 of 12", rows[-1][2])
        self.assertEqual(needs(rows)["Hex"], ["owner: fix the failing control-origin defence (Penny)"])


class HoldMeetingTests(unittest.TestCase):
    def test_meeting_is_one_valid_thread_with_minutes(self):
        bus = MessageBus()
        ids = meeting.hold_meeting(initial(), context(research_enabled=False), DEFAULT_LIMITS, bus, NOW)
        log = bus.history()
        self.assertEqual(len(ids), 10)
        self.assertEqual([m["sender"] for m in log], ["Penny", *meeting.MEETING_ORDER, "Penny"])
        call = log[0]
        for m in log:
            self.assertEqual(m["kind"], "REPORT")
            self.assertIn("REPORT", PERMISSIONS[m["sender"]])
            self.assertTrue(m["evidence"])
            self.assertLessEqual(len(m["summary"]), 280)
            self.assertEqual(m["data"]["meeting"], call["data"]["meeting"])
            self.assertTrue(0 < len(m["data"]["say"]) <= 200)  # short spoken line for the office bubble
        self.assertTrue(all(m["in_reply_to"] == call["message_id"] for m in log[1:]))
        self.assertEqual([int(m["data"]["turn"]) for m in log], list(range(10)))
        closing = log[-1]["summary"]
        self.assertIn("2 open items (see reports from Oracle, Newton)", closing)
        self.assertIn("Staffing: every duty is covered.", closing)
        self.assertEqual(log[-1]["data"]["staffing_gaps"], "none")
        self.assertTrue(log[2]["data"]["say"].startswith("research is switched off. Need: owner decision"))
        self.assertEqual([m["message_id"] for m in bus.thread(log[3]["message_id"])],
                         [call["message_id"], log[3]["message_id"]])

    def test_repeated_meetings_are_not_folded(self):
        bus = MessageBus()
        meeting.hold_meeting(initial(), context(), DEFAULT_LIMITS, bus, NOW)
        meeting.hold_meeting(initial(), context(), DEFAULT_LIMITS, bus, NOW)
        self.assertEqual(len(bus.history()), 20)


class AppMeetingTests(unittest.TestCase):
    def test_daily_meeting_once_per_utc_day(self):
        state, now = initial(), datetime(2026, 12, 13, 0, 0, 5, tzinfo=timezone.utc)
        self.assertTrue(app.meeting_due(state, now))
        self.assertFalse(app.meeting_due(state, now + timedelta(hours=23)))
        self.assertTrue(app.meeting_due(state, now + timedelta(days=1)))

    def test_scout_reports_only_feed_changes(self):
        bus, now = MessageBus(), datetime(2026, 12, 13, tzinfo=timezone.utc)
        seen = app.scout_watch(None, "Coinbase public WebSocket", 5, 5, now, bus)
        for _ in range(5):
            seen = app.scout_watch(seen, "Coinbase public WebSocket", 5, 5, now, bus)
        seen = app.scout_watch(seen, "Coinbase public REST fallback", 3, 5, now, bus)
        app.scout_watch(seen, "Coinbase public REST fallback", 0, 5, now, bus)
        log = bus.history()
        self.assertEqual([m["sender"] for m in log], ["Scout"] * 3)
        self.assertIn("all quotes fresh", log[0]["summary"])
        self.assertIn("some quotes stale", log[1]["summary"])
        self.assertIn("no fresh quotes", log[2]["summary"])

    def test_control_endpoint_holds_meeting_from_live_state(self):
        with tempfile.TemporaryDirectory() as directory:
            bus = MessageBus()
            code, body = app.control("/api/staff-meeting", {}, Path(directory) / "m.sqlite3", bus)
        self.assertEqual((code, body), (200, {"ok": True, "messages": 10}))
        self.assertIn("0 of 5 quotes fresh", bus.history()[1]["summary"])


if __name__ == "__main__":
    unittest.main()
