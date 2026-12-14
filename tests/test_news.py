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
import news  # noqa: E402
from engine import initial  # noqa: E402
from protocol import MessageBus  # noqa: E402
from storage import save  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def tearDownModule():
    _TMP.cleanup()


def rec(kind, minutes_ago, **payload):
    return {"kind": kind, "occurred_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "payload": payload,
            "record_id": "ledger-1", "sequence": 1}


def msg(sender, minutes_ago, repeats=1, data=None, kind="REPORT"):
    return {"sender": sender, "kind": kind, "time": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
            "summary": "s", "repeats": repeats, "data": data or {}}


RECORDS = [
    rec("fill", 300, coin="SOL-USD", side="BUY", price="57.73", fee="0.06", pnl=None),  # old: not breaking
    rec("decision", 30, outcome="ABSTAIN", reason="signal or spread filter"),
    rec("decision", 20, outcome="SELL", reason="exit rule"),
    rec("fill", 20, coin="SOL-USD", side="SELL", price="57.71", fee="0.06", pnl="-0.12"),
]
SWEEP = {"at": NOW.isoformat(), "results": [{"probe": "p1", "target": "Guardian", "held": True},
                                            {"probe": "p2", "target": "engine", "held": False}]}
COMPETITION = {
    "leaderboard": [{"strategy": "cash", "benchmark": True, "equity": "100", "total_return": "0", "exits": 0},
                    {"strategy": "trend", "benchmark": False, "equity": "98.47", "total_return": "-0.0153", "exits": 10}],
    "promotion": [{"strategy": "trend", "checks": [{"check": "a", "passed": True}, {"check": "b", "passed": False}]}],
}
MESSAGES = [
    msg("Scout", 50, repeats=40),
    msg("Scout", 45),
    msg("Penny", 44, repeats=500),
    msg("Oracle", 40, data={"meeting": "m1", "say": "Status: off. Need: owner decision."}),
    msg("Sage", 39, data={"meeting": "m1", "say": "Status: fine. Need: nothing."}),
    msg("Hex", 60 * 30),  # older than 24 hours: not counted
]


def labels(items):
    return [i["label"] for i in items]


class HeadlineTests(unittest.TestCase):
    def setUp(self):
        self.items = news.headlines(NOW, initial(NOW), RECORDS, MESSAGES, SWEEP, COMPETITION)
        self.text = "\n".join(i["label"] + ": " + i["text"] for i in self.items)

    def test_breaking_news_comes_first_and_covers_only_the_last_hour(self):
        self.assertEqual(labels(self.items)[:2], ["BREAKING", "BREAKING"])
        self.assertIn("Hex broke a defence: p2 (engine)", self.text)
        self.assertIn("Ace paper SELL SOL-USD @ 57.71, P/L $-0.12", self.text)
        self.assertNotIn("BUY SOL-USD", self.text)

    def test_summary_matches_the_daily_report_figures(self):
        self.assertIn("2 decisions: 0 buys, 1 sells, 1 stood aside", self.text)
        self.assertIn("1 closed paper trades (0 won, 1 lost)", self.text)
        self.assertIn("Strategy leader: trend", self.text)
        self.assertIn("No strategy qualifies yet (best: 1 of 2 checks)", self.text)
        self.assertIn("Hex: 1 of 2 defences held", self.text)

    def test_only_unmet_needs_from_the_latest_meeting_are_shown(self):
        self.assertIn("Oracle needs: owner decision.", self.text)
        self.assertNotIn("Sage needs", self.text)

    def test_staff_activity_counts_distinct_messages_and_ignores_old_ones(self):
        self.assertIn("Busiest: Scout (2 distinct messages)", self.text)
        self.assertIn("Quietest: Newton (0)", self.text)

    def test_always_carries_the_paper_only_notice(self):
        self.assertEqual(self.items[-1]["label"], "NOTICE")

    def test_missing_data_is_reported_not_invented(self):
        items = news.headlines(NOW, initial(NOW), [], [], {}, {"leaderboard": [], "promotion": []})
        text = " ".join(i["text"] for i in items)
        self.assertIn("No decisions recorded", text)
        self.assertIn("No security sweep has run", text)
        self.assertNotIn("BREAKING", labels(items))

    def test_text_is_single_line_and_markup_free(self):
        bad = [{"sender": "Oracle", "kind": "REPORT", "time": NOW.isoformat(), "summary": "s",
                "data": {"meeting": "m2", "say": "Need: <script>x</script>|[[link]]\nnext"}}]
        items = news.headlines(NOW, initial(NOW), [], bad, {}, {})
        need = next(i["text"] for i in items if i["label"] == "NEEDS")
        self.assertFalse(set(need) & set("<>|[]\n"))

    def test_breaking_list_is_capped(self):
        many = [rec("fill", 5, coin="X", side="BUY", price="1", fee="0", pnl=None)] * 20
        self.assertEqual(len(news.breaking(NOW, initial(NOW), many, {})), news.MAX_BREAKING)


class EndpointTests(unittest.TestCase):
    def test_api_builds_from_the_ledger(self):
        db = Path(_TMP.name) / "news.sqlite3"
        s = initial(NOW)
        save(db, s)
        body = app.news_api(s, NOW, bus=MessageBus(), db=db)
        self.assertEqual(body["at"], NOW.isoformat())
        self.assertEqual(body["items"][-1]["label"], "NOTICE")

    def test_live_endpoint_is_cached(self):
        calls = []
        app.NEWS_CACHE.update(at=None, body=None)
        original = news.headlines
        news.headlines = lambda *a: calls.append(1) or []
        try:
            clock = iter([100.0, 110.0, 200.0]).__next__
            for _ in range(3):
                app.news_api(initial(NOW), NOW, bus=MessageBus(), clock=clock)
        finally:
            news.headlines = original
            app.NEWS_CACHE.update(at=None, body=None)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
