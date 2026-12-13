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
import reports  # noqa: E402
from engine import initial  # noqa: E402
from protocol import MessageBus  # noqa: E402
from storage import save  # noqa: E402

NOW = datetime(2026, 12, 13, 0, 5, tzinfo=timezone.utc)


def tearDownModule():
    _TMP.cleanup()


def rec(kind, minutes_ago, **payload):
    return {"kind": kind, "occurred_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "payload": payload,
            "record_id": "ledger-1", "sequence": 1}


RECORDS = [
    rec("equity", 2000, equity="120"),  # older than 24 h: ignored
    rec("fill", 2000, side="SELL", fee="9", pnl="50"),
    rec("equity", 600, equity="100"),
    rec("decision", 590, outcome="BUY", reason="entry rule passed"),
    rec("fill", 590, side="BUY", fee="0.06", pnl=None),
    rec("decision", 300, outcome="ABSTAIN", reason="spread too wide"),
    rec("decision", 200, outcome="ABSTAIN", reason="spread too wide"),
    rec("decision", 100, outcome="SELL", reason="exit rule"),
    rec("fill", 100, side="SELL", fee="0.06", pnl="-0.40"),
    rec("equity", 10, equity="99.50"),
]


class WindowTests(unittest.TestCase):
    def test_only_the_last_24_hours_count(self):
        w = reports.ledger_window(RECORDS, (NOW - timedelta(hours=24)).isoformat())
        self.assertEqual(w["decisions"], {"BUY": 1, "ABSTAIN": 2, "SELL": 1})
        self.assertEqual((w["fills"], w["buys"], w["sells"]), (2, 1, 1))
        self.assertEqual(str(w["fees"]), "0.12")
        self.assertEqual((str(w["realized"]), w["wins"], w["losses"]), ("-0.40", 0, 1))
        self.assertEqual((str(w["equity_open"]), str(w["equity_close"])), ("100", "99.50"))
        self.assertEqual(w["top_abstain_reasons"], [("spread too wide", 2)])

    def test_empty_window_reports_missing_data_instead_of_inventing_it(self):
        text = reports.build("2026-12-13", NOW, initial(NOW), [], [], {}, {"leaderboard": []}, [])
        self.assertIn("No equity marks were recorded", text)
        self.assertIn("No security sweep has run", text)
        self.assertIn("The sandboxes have not started yet.", text)
        self.assertIn("No staff meeting was recorded", text)


class BuildTests(unittest.TestCase):
    def test_report_contains_each_section_and_team_notes(self):
        msgs = [{"sender": "Scout", "kind": "OBSERVATION", "time": (NOW - timedelta(hours=1)).isoformat(),
                 "summary": "Feed back to 5 of 5", "repeats": 1},
                {"sender": "Scout", "kind": "OBSERVATION", "time": (NOW - timedelta(hours=30)).isoformat(),
                 "summary": "too old", "repeats": 1},
                {"sender": "Hex", "kind": "REPORT", "time": (NOW - timedelta(hours=2)).isoformat(),
                 "summary": "Security sweep: 12 of 12 defences held.", "repeats": 4}]
        sweep = {"at": NOW.isoformat(), "results": [{"probe": "p", "target": "Guardian", "held": False, "detail": "a|b"}]}
        text = reports.build("2026-12-13", NOW, initial(NOW), RECORDS, msgs, sweep, {"leaderboard": []}, [])
        self.assertTrue(text.startswith("---\ndate: 2026-12-13\n"))
        self.assertIn("author: Penny (generated from recorded data, not written by a model)", text)
        self.assertIn("Decisions: 4 (1 buy, 1 sell, 2 abstain)", text)
        self.assertIn("0 of 1 defences held", text)
        self.assertIn("FAILED p (Guardian): a b", text)  # pipes cannot break the Markdown table
        self.assertIn("  - OBSERVATION: Feed back to 5 of 5", text)
        self.assertNotIn("too old", text)
        self.assertIn("(×4)", text)
        self.assertIn("- **Oracle**: nothing to report.", text)

    def test_untrusted_text_cannot_inject_obsidian_links_or_markup(self):
        msgs = [{"sender": "Oracle", "kind": "OBSERVATION", "time": NOW.isoformat(),
                 "summary": "![[secret]] [x](javascript:alert(1)) <script>\nnew line", "repeats": 1}]
        text = reports.build("2026-12-13", NOW, initial(NOW), [], msgs, {}, {"leaderboard": []}, [])
        line = next(l for l in text.splitlines() if "OBSERVATION" in l)
        for bad in ("[[", "](", "<script", "\n"):
            self.assertNotIn(bad, line)


class WriteTests(unittest.TestCase):
    def test_write_is_atomic_and_rejects_paths(self):
        with tempfile.TemporaryDirectory() as d:
            path = reports.write(d, "2026-12-13", "hello")
            self.assertEqual(path.read_text(), "hello")
            reports.write(d, "2026-12-12", "older")
            self.assertEqual(reports.available(d), ["2026-12-13", "2026-12-12"])
            self.assertEqual([p.name for p in Path(d).iterdir() if p.name.startswith(".")], [])
            for bad in ("../x", "2026-12-13/../../x", "x.md", ""):
                with self.assertRaises(ValueError):
                    reports.write(d, bad, "x")
        self.assertEqual(reports.available("/nonexistent/penny"), [])


class AppTests(unittest.TestCase):
    def test_control_writes_report_from_live_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "penny.sqlite3"
            s = initial(NOW)
            s["_journal"] = [dict(r, record_id=f"ledger-{i:020d}", sequence=i)
                             for i, r in enumerate(RECORDS[2:], 1)]
            save(db, s)
            bus = MessageBus()
            code, body = app.control("/api/daily-report", {}, db=db, bus=bus)
            self.assertEqual(code, 200)
            text = (Path(d) / "reports" / body["report"]).read_text()
            self.assertRegex(body["report"], r"^\d{4}-\d{2}-\d{2}\.md$")
            self.assertIn("# Daily report", text)

    def test_daily_report_includes_meeting_minutes(self):
        with tempfile.TemporaryDirectory() as d:
            bus = MessageBus()
            s = initial(NOW)
            ids = app.staff_meeting(s, NOW, bus)
            path = app.daily_report(s, NOW, ids, bus=bus, db=Path(d) / "none.sqlite3", directory=d)
            text = path.read_text()
            self.assertIn("- **Penny**: Staff meeting", text)
            self.assertIn("- **Hex**:", text)


if __name__ == "__main__":
    unittest.main()
