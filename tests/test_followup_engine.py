"""Follow-up engine fixes for QA-4, QA-14, QA-15 and QA-16 (release-evidence/qa-report.md).

All prices, quotes and hourly bars below are synthetic unit-test fixtures, not real market data.
"""
import copy
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import app  # noqa: E402
import engine  # noqa: E402
import guardian  # noqa: E402
from engine import COINS, equity, initial, step  # noqa: E402
from execution import sell_fill  # noqa: E402
from redteam import rising_bars  # noqa: E402
from test_engine import NOW, entered, falling_bars, quotes, ready  # noqa: E402  (synthetic helpers)


def tearDownModule():
    _TMP.cleanup()


def kinds(s):
    return [r["kind"] for r in s["_journal"]]


def halted_cycle(s, price, at):
    s["_journal"] = []
    return app.cycle(s, quotes(price, at), at)


class EmergencyStopValuationTests(unittest.TestCase):
    """QA-4: an emergency stop blocks every simulated order but keeps marking the wallet."""

    def test_halt_marks_positions_at_fresh_bids_without_any_order(self):
        s = entered(); s["halted"] = True
        positions, cash, tick, curve = copy.deepcopy(s["positions"]), s["cash"], s["tick"], len(s["curve"])
        later = NOW + timedelta(minutes=5)
        self.assertEqual(halted_cycle(s, "95", later), [])
        self.assertEqual(s["positions"], positions); self.assertEqual(s["cash"], cash)
        self.assertEqual(s["tick"], tick + 1)
        self.assertEqual(s["quotes"]["BTC-USD"]["bid"], "95")
        self.assertEqual(D(s["equity"]), equity(s, app.CONFIG))
        self.assertLess(D(s["equity"]), D(100))
        self.assertEqual(len(s["curve"]), curve + 1)
        self.assertEqual(kinds(s), ["equity"])  # a valuation mark only: no decision, order, fill or write-off
        self.assertIn("EMERGENCY STOP", s["status"])
        self.assertIn("valuation live", s["status"])
        self.assertIn("no simulated orders", s["status"])
        self.assertNotIn("competition", s)  # sandboxes place no orders either

    def test_halt_never_fires_the_emergency_exit_but_says_so(self):
        s = entered(); s["halted"] = True
        positions = copy.deepcopy(s["positions"]); trades = len(s["trades"])
        halted_cycle(s, "84", NOW + timedelta(minutes=5))
        self.assertEqual(s["positions"], positions); self.assertEqual(len(s["trades"]), trades)
        self.assertNotIn("order", kinds(s)); self.assertNotIn("fill", kinds(s))
        self.assertIn("emergency exit", s["status"])
        self.assertIn("emergency exit", s["agents"]["Guardian"]["message"])
        self.assertIn("blocked", s["agents"]["Guardian"]["message"])

    def test_halt_does_not_write_off_dust(self):
        s = ready(); s["halted"] = True
        s["positions"]["AVAX-USD"] = dict(qty="0.00000012", cost="0.00001", tick=0)
        halted_cycle(s, "100", NOW)
        self.assertIn("AVAX-USD", s["positions"]); self.assertEqual(kinds(s), ["equity"])

    def test_halt_bookkeeping_matches_step(self):
        # Same wallet, no trade possible (falling synthetic bars, no positions): step and the halted cycle
        # must agree on equity, peak, day roll-over and the drawdown latch.
        tomorrow = NOW + timedelta(days=1)
        for peak in ("100", "120"):
            base = initial(NOW); base["bars"] = falling_bars(tomorrow); base["peak"] = peak
            base["cash"] = "97"; base["entries_today"] = 4
            stepped, halted = copy.deepcopy(base), copy.deepcopy(base); halted["halted"] = True
            step(stepped, quotes("100", tomorrow), tomorrow, app.CONFIG)
            halted_cycle(halted, "100", tomorrow)
            for key in ("equity", "peak", "day", "day_start", "entries_today", "paused", "risk_review", "tick"):
                self.assertEqual(halted.get(key), stepped.get(key), f"{key} (peak {peak})")
            self.assertEqual(halted["curve"], stepped["curve"])

    def test_halt_with_no_fresh_quotes_says_valuation_is_stale(self):
        s = entered(); s["halted"] = True; mark = s["equity"]; curve = len(s["curve"])
        stale = NOW - timedelta(hours=1)
        s["_journal"] = []; app.cycle(s, quotes("50", stale), NOW + timedelta(minutes=5))
        self.assertEqual(s["equity"], mark); self.assertEqual(len(s["curve"]), curve)
        self.assertEqual(kinds(s), [])
        self.assertIn("EMERGENCY STOP", s["status"]); self.assertIn("stale", s["status"])

    def test_scout_fresh_count_follows_live_quotes_during_halt(self):
        s = entered(); s["halted"] = True; later = NOW + timedelta(minutes=10)
        halted_cycle(s, "100", later)
        self.assertEqual(app.meeting_context(s, later)["fresh"], len(COINS))
        self.assertIn("trading stopped", s["agents"]["Scout"]["message"])


class DrawdownReasonTests(unittest.TestCase):
    """QA-14: a drawdown-latch rejection is not blamed on the operator."""

    def entry_reasons(self, s):
        return [r["payload"]["reason"] for r in s["_journal"]
                if r["kind"] == "decision" and r["payload"].get("coin") and r["payload"]["outcome"] == "ABSTAIN"]

    def test_latched_drawdown_records_the_true_reason(self):
        s = ready(); s["peak"] = "120"; step(s, quotes("100"), NOW)
        reasons = self.entry_reasons(s)
        self.assertTrue(reasons)
        for reason in reasons:
            self.assertNotIn("operator", reason); self.assertIn("drawdown", reason); self.assertIn("review", reason)
        self.assertIn("drawdown", s["agents"]["Guardian"]["message"])

    def test_operator_pause_is_still_recorded_as_operator_pause(self):
        s = ready(); s["paused"] = True; step(s, quotes("100"), NOW)
        self.assertEqual(set(self.entry_reasons(s)), {"operator paused entries"})

    def test_guardian_distinguishes_review_from_pause(self):
        good = quotes("100")["BTC-USD"]
        args = (D(100), D(100), D(100), D(100), 0, 0, good, True, True)
        self.assertEqual(guardian.entry_check(*args)[1], "operator paused entries")
        reason = guardian.entry_check(*args, risk_review="drawdown 10.7% from peak $112.00")[1]
        self.assertIn("owner review pending", reason); self.assertNotIn("operator", reason)


class UnsellablePositionTests(unittest.TestCase):
    """QA-15: the write-off test agrees with what sell_fill can execute."""

    def test_position_at_minimum_before_slippage_is_written_off_not_held_forever(self):
        s = ready(); s["positions"]["BTC-USD"] = dict(qty="0.01", cost="1", tick=0)  # $1.00 at bid, $0.999 after slippage
        step(s, quotes("100"), NOW)
        writeoffs = [r["payload"] for r in s["_journal"] if r["kind"] == "decision" and r["payload"].get("outcome") == "WRITE_OFF"]
        self.assertEqual([w["coin"] for w in writeoffs], ["BTC-USD"])
        self.assertEqual(writeoffs[0]["quantity"], "0.01"); self.assertEqual(writeoffs[0]["written_off_cost"], "1")

    def test_trend_exit_of_a_barely_unsellable_position_does_not_abstain_forever(self):
        s = ready(); s["bars"] = falling_bars(NOW); s["positions"]["BTC-USD"] = dict(qty="0.01", cost="1", tick=0)
        for minutes in range(3):
            t = NOW + timedelta(minutes=minutes); step(s, quotes("100", t), t)
        self.assertNotIn("BTC-USD", s["positions"])
        abstains = [r for r in s["_journal"] if r["payload"].get("intended") == "SELL"]
        self.assertEqual(abstains, [])

    def test_dust_test_matches_sell_fill_at_the_boundary(self):
        market = quotes("100")["BTC-USD"]
        for qty in ("0.0099", "0.01", "0.01001", "0.010011", "0.0101", "0.02", "0.00000012"):
            unsellable = not sell_fill(market, D(qty), app.CONFIG)["filled"]
            self.assertEqual(engine.dust(dict(qty=qty), market, app.CONFIG), unsellable, qty)

    def test_thin_bid_depth_is_not_a_write_off(self):
        # A sellable position on a momentarily thin book stays; only permanent unsellability is written off.
        market = quotes("100")["BTC-USD"]; market["bid_size"] = "0.00000001"
        self.assertFalse(engine.dust(dict(qty="0.5"), market, app.CONFIG))

    def test_missing_product_rules_never_write_off(self):
        market = quotes("100")["BTC-USD"]; market.pop("quote_increment")
        self.assertFalse(engine.dust(dict(qty="0.00000012"), market, app.CONFIG))


class DailyNoteDocumentationTests(unittest.TestCase):
    """QA-16: README describes when the daily note is written, as the code does."""

    def test_restart_on_a_day_already_met_writes_no_note_and_readme_says_so(self):
        s = initial(NOW)
        self.assertTrue(app.meeting_due(s, NOW))
        restarted = copy.deepcopy(s)  # last_meeting_day is persisted state, so it survives a restart
        self.assertFalse(app.meeting_due(restarted, NOW + timedelta(hours=1)))
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        section = text.split("## Daily reports", 1)[1].split("\n## ", 1)[0]
        self.assertNotRegex(section, r"(?i)also written at start-?up\.")
        self.assertRegex(section, r"(?i)restart")



class SandboxReviewReasonTests(unittest.TestCase):
    """QA-14 follow-up: sandboxes paused by the main wallet's drawdown latch recorded 'operator paused entries'."""

    def test_sandbox_rejections_name_the_drawdown_review(self):
        import competition
        from guardian import DEFAULT_LIMITS
        from execution import DEFAULT_CONFIG
        now = datetime(2027, 1, 1, 6, 0, 30, tzinfo=timezone.utc)
        comp = competition.new_competition(now.isoformat())
        rising = lambda i: {c: dict(bid=str(100 + i), ask=str(D(100 + i) * D("1.0001")), bid_size="100", ask_size="100",
                                    base_increment="0.00000001", quote_increment="0.01", min_notional="1",
                                    trading_enabled=True, time=now.isoformat()) for c in COINS}
        for i in range(40):  # synthetic rising prices so momentum sandboxes want to buy
            competition.step_competition(comp, rising(i), now.isoformat(), DEFAULT_CONFIG, DEFAULT_LIMITS, paused=True,
                                         risk_review="drawdown 10.5% from peak $100.00")
        reasons = {r for sb in comp["sandboxes"].values() for r in sb.get("rejections", {})}
        self.assertTrue(reasons, "synthetic rising data should produce sandbox entry attempts")
        self.assertNotIn("operator paused entries", reasons)
        self.assertTrue(any(r.startswith("drawdown halt: owner review pending") for r in reasons), reasons)


if __name__ == "__main__":
    unittest.main()
