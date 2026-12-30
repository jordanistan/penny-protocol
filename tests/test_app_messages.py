import os
import sys
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import app  # noqa: E402
from engine import COINS, initial, stamp, step  # noqa: E402
from protocol import MessageBus  # noqa: E402
from storage import load, save  # noqa: E402
from redteam import rising_bars  # noqa: E402


def tearDownModule():
    _TMP.cleanup()


def quotes(price):
    # Synthetic unit-test fixture; not real market data.
    return {c: dict(bid=str(price), ask=str(D(price) * D("1.0001")), bid_size="100", ask_size="100",
                    base_increment="0.00000001", quote_increment="0.01", min_notional="1",
                    trading_enabled=True, time=stamp()) for c in COINS}


def warmed(state):
    # Synthetic rising hourly history so the trend rule has something to act on; not real market data.
    from datetime import datetime, timezone
    state["bars"] = rising_bars(datetime.now(timezone.utc))
    return state


class AppMessageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "penny.sqlite3"
        self.bus = MessageBus()

    def tearDown(self):
        self.tmp.cleanup()

    def run_cycles(self):
        state = warmed(load(self.db, initial))
        for price in ["100"] * 11 + ["101"]:
            step(state, quotes(price))
            records = list(state["_journal"])
            save(self.db, state)
            app.publish(records, self.bus)

    def test_live_cycle_and_restart_rebuild_match(self):
        self.run_cycles()
        live = [(m["sender"], m["kind"], m["summary"]) for m in self.bus.history(limit=500)]
        self.assertIn(("Guardian", "VERDICT"), [(s, k) for s, k, _ in live])
        rebuilt = MessageBus()
        app.rebuild_bus(self.db, rebuilt)
        self.assertEqual([(m["sender"], m["kind"], m["summary"]) for m in rebuilt.history(limit=500)], live)

    def test_rebuild_without_database_is_empty(self):
        app.rebuild_bus(Path(self.tmp.name) / "missing.sqlite3", self.bus)
        self.assertEqual(self.bus.history(), [])

    def test_messages_api_filters_and_threads(self):
        self.run_cycles()
        code, body = app.messages_api("/api/messages?sender=Guardian&limit=5", self.bus)
        self.assertEqual(code, 200)
        self.assertTrue(body["messages"] and all(m["sender"] == "Guardian" for m in body["messages"]))
        verdict = body["messages"][-1]
        code, body = app.messages_api(f"/api/messages?decision={verdict['decision_id']}", self.bus)
        self.assertEqual({m["decision_id"] for m in body["messages"]}, {verdict["decision_id"]})
        code, body = app.messages_api(f"/api/messages/thread?id={verdict['message_id']}", self.bus)
        self.assertEqual(code, 200)
        self.assertEqual(body["messages"][-1]["message_id"], verdict["message_id"])
        self.assertEqual(body["messages"][0]["sender"], "Newton")

    def test_messages_api_rejects_bad_input(self):
        for url in ("/api/messages?sender=Mallory", "/api/messages?limit=0", "/api/messages?limit=501",
                    "/api/messages?limit=abc", "/api/messages?decision=../../etc", "/api/messages?x=1",
                    "/api/messages?sender=Ace&sender=Sage", "/api/messages/thread", "/api/messages/thread?id=1"):
            code, body = app.messages_api(url, self.bus)
            self.assertEqual(code, 400, url)
            self.assertIn("error", body)

    def test_translation_fault_does_not_raise(self):
        with self.assertLogs(level="ERROR"):
            app.publish([{"kind": "equity", "occurred_at": "2026-01-01T00:00:00+00:00",
                          "record_id": "ledger-1", "payload": {}}], self.bus)


    def test_research_worker_posts_oracle_messages_and_survives_errors(self):
        import threading
        from research import Item
        stop = threading.Event()

        class Gateway:
            calls = 0

            def poll(self, now):
                Gateway.calls += 1
                if Gateway.calls == 1:
                    raise RuntimeError("simulated fault")
                stop.set()
                return [Item("fed", "Fixture headline", "https://www.federalreserve.gov/x.htm",
                             "2026-12-11T19:00:00+00:00", False)]
        stop_wait = stop.wait
        stop.wait = lambda timeout: stop_wait(0)
        with self.assertLogs(level="ERROR"):
            app.research_worker(Gateway(), self.bus, stop)
        messages = self.bus.history()
        self.assertEqual([(m["sender"], m["kind"]) for m in messages], [("Oracle", "OBSERVATION")])
        self.assertFalse(app.RESEARCH_ENABLED)  # opt-in only; default off

    def test_publish_submits_verdicts_to_model_reviewers(self):
        from inference import ReviewScheduler

        class Model:
            submitted = []

            def submit(self, agent, message_id):
                self.submitted.append((agent, self_bus.thread(message_id)[-1]["verdict"]))
        self_bus = self.bus
        model = Model()
        state = warmed(load(self.db, initial))
        reviews = ReviewScheduler()
        for price in ["100"] * 11 + ["101"]:
            step(state, quotes(price))
            records = list(state["_journal"])
            save(self.db, state)
            app.publish(records, self.bus, model=model, reviews=reviews)
        self.assertEqual(model.submitted, [("Newton", "APPROVE")] * 3)  # one review per approved entry

    def test_invalid_model_configuration_disables_model(self):
        self.assertIsNone(app.configure_model(None, "m"))
        with self.assertLogs(level="ERROR"):
            self.assertIsNone(app.configure_model("http://u:p@127.0.0.1:11434", "m", self.bus))

    def test_sandboxes_run_isolated_from_main_wallet_and_report(self):
        from datetime import datetime, timezone
        state = warmed(load(self.db, initial))
        old = app.REPORT_EVERY
        app.REPORT_EVERY = 12
        try:
            for price in ["100"] * 11 + ["101"]:
                observed = quotes(price)
                now = datetime.now(timezone.utc)
                step(state, observed, now)
                app.run_sandboxes(state, observed, now, self.bus)
        finally:
            app.REPORT_EVERY = old
        save(self.db, state)
        reloaded = load(self.db, initial)
        self.assertEqual(reloaded["competition"]["ticks"], 12)
        api = app.competition_api(reloaded)
        self.assertEqual(len(api["leaderboard"]), 8)
        self.assertTrue(all(not r["eligible"] for r in api["promotion"]))
        self.assertEqual(len(state["positions"]), 3)  # main engine unaffected by sandbox entries
        report = self.bus.history(sender="Architect")
        self.assertEqual(len(report), 1)
        self.assertIn("not evidence of an edge", report[0]["summary"])

    def test_emergency_stop_blocks_all_simulated_orders_until_confirmed_resume(self):
        from datetime import datetime, timezone
        code, _ = app.control("/api/halt", {}, self.db, self.bus)
        self.assertEqual(code, 200)
        state = warmed(load(self.db, initial))
        for price in ["100"] * 11 + ["101"]:
            observed = quotes(price)
            self.assertEqual(app.cycle(state, observed, datetime.now(timezone.utc), self.bus), [])
        self.assertEqual(state["positions"], {})
        self.assertNotIn("competition", state)
        self.assertIn("EMERGENCY STOP", state["status"])
        self.assertEqual(app.control("/api/resume-trading", {"confirm": "yes"}, self.db, self.bus)[0], 400)
        self.assertEqual(app.control("/api/resume-trading", {"confirm": "RESUME"}, self.db, self.bus)[0], 200)
        self.assertFalse(load(self.db, initial)["halted"])

    def test_resume_after_drawdown_halt_resets_peak_so_entries_restart(self):
        from datetime import datetime, timezone
        state = warmed(load(self.db, initial))
        state["peak"] = "120"
        observed = quotes("100")
        now = datetime.now(timezone.utc)
        step(state, observed, now)
        self.assertTrue(state["paused"])
        self.assertFalse(state["positions"])
        app.set_paused(state, True)
        self.assertIn("risk_review", state)  # pausing again is not a review
        app.set_paused(state, False)
        self.assertNotIn("risk_review", state)
        self.assertEqual(state["peak"], state["equity"])
        state["signal_day"] = None
        observed = quotes("100")
        step(state, observed, datetime.now(timezone.utc))
        self.assertEqual(len(state["positions"]), 3)

    def test_history_fetch_skips_failed_products_and_merges_the_rest(self):
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        hour = now.replace(minute=0, second=0, microsecond=0).isoformat()

        def fetcher(coin, _now):
            if coin == "ETH-USD":
                raise OSError("timeout")
            return [(hour, "100")]
        with ThreadPoolExecutor(max_workers=2) as pool, self.assertLogs(level="WARNING"):
            fetched = app.fetch_history(now, pool, fetcher)
        self.assertNotIn("ETH-USD", fetched)
        state = initial(now)
        with self.assertLogs(level="WARNING"):  # the missing product is logged, not invented
            seeded = app.apply_history(state, fetched, now)
        self.assertEqual(len(seeded), 4)
        self.assertNotIn("ETH-USD", state["bars"])

    def test_new_company_requires_confirmation_and_archives(self):
        self.run_cycles()
        self.assertEqual(app.control("/api/new-company", {}, self.db, self.bus)[0], 400)
        self.assertTrue(self.db.exists())
        code, body = app.control("/api/new-company", {"confirm": "NEW COMPANY"}, self.db, self.bus)
        self.assertEqual(code, 200)
        self.assertFalse(self.db.exists())
        archived = self.db.parent / "archive" / body["archived"][0]
        self.assertTrue(archived.exists())
        from storage import iter_ledger
        self.assertTrue(list(iter_ledger(archived)))
        self.assertEqual(self.bus.history(), [])
        self.assertEqual(load(self.db, initial)["cash"], "100")

    def test_cycle_tracks_progress_and_announces_milestones(self):
        from datetime import datetime, timezone
        state = warmed(load(self.db, initial))
        for price in ["100"] * 11 + ["101"]:
            observed = quotes(price)
            records = app.cycle(state, observed, datetime.now(timezone.utc), self.bus)
            app.announce(records, state.pop("_milestones", []), self.bus)
        self.assertEqual(state["progress"]["cycles"], 12)
        self.assertIn("first_paper_trade", state["progress"]["achievements"])
        penny = [m for m in self.bus.history(sender="Penny") if "Achievement" in m["summary"]]
        self.assertEqual(len(penny), 1)
        self.assertIn("not a forecast", penny[0]["summary"])

if __name__ == "__main__":
    unittest.main()
