import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import competition  # noqa: E402
import guardian  # noqa: E402
from engine import COINS  # noqa: E402
from replay import ReplayFrame  # noqa: E402

START = datetime(2025, 1, 1, tzinfo=timezone.utc)
SOURCE = "synthetic unit-test fixture; not real market data"


def quote(price, t, size="100"):
    return {"bid": str(price), "ask": str(price), "bid_size": size, "ask_size": size,
            "base_increment": "0.00000001", "quote_increment": "0.01", "min_notional": "1",
            "trading_enabled": True, "time": t.isoformat()}


def frames(prices, coins=COINS):
    """prices: list of per-frame price (same for all coins) or dict coin->price."""
    out = []
    for i, p in enumerate(prices):
        t = START + timedelta(minutes=i)
        out.append(ReplayFrame(t, {c: quote(p[c] if isinstance(p, dict) else p, t) for c in coins}, (SOURCE,)))
    return out


def Q(p):
    return {"bid": p, "ask": p}


class GuardianTests(unittest.TestCase):
    def check(self, **overrides):
        args = dict(equity=D(100), cash=D(100), peak=D(100), day_start=D(100), positions=0, entries_today=0,
                    quote=Q("100"), complete_feed=True, paused=False)
        args.update(overrides)
        return guardian.entry_check(**args)

    def test_default_sizing_is_ten_percent(self):
        self.assertEqual(self.check(), (D("10.0"), None))

    def test_each_gate_rejects(self):
        cases = {"operator paused entries": dict(paused=True), "incomplete feed": dict(complete_feed=False),
                 "daily loss halt": dict(equity=D(98)), "drawdown halt": dict(equity=D(90), day_start=D(90)),
                 "position limit": dict(positions=3), "daily entry limit": dict(entries_today=10),
                 "spread too wide": dict(quote={"bid": "100", "ask": "100.5"}),
                 "order below $5": dict(cash=D(4))}
        for reason, overrides in cases.items():
            self.assertEqual(self.check(**overrides), (None, reason), reason)

    def test_explicit_budget_still_capped_by_cash(self):
        self.assertEqual(self.check(budget=D(500)), (D(100), None))

    def test_stop_loss(self):
        self.assertTrue(guardian.forced_exit(D("-0.03")))
        self.assertFalse(guardian.forced_exit(D("-0.01")))


class StrategySignalTests(unittest.TestCase):
    def mids(self, values):
        return [D(str(v)) for v in values]

    def test_momentum(self):
        s = competition.Momentum()
        self.assertEqual(s.signal("BTC-USD", self.mids([100] * 11 + [101]), False, {}), "BUY")
        self.assertIsNone(s.signal("BTC-USD", self.mids([100] * 12), False, {}))
        self.assertEqual(s.signal("BTC-USD", self.mids([100] * 11 + [99]), True, {}), "SELL")

    def test_mean_reversion(self):
        s = competition.MeanReversion()
        self.assertEqual(s.signal("BTC-USD", self.mids([100, 101] * 10 + [95]), False, {}), "BUY")
        self.assertEqual(s.signal("BTC-USD", self.mids([100, 101] * 10 + [101]), True, {}), "SELL")

    def test_breakout_and_trend_and_squeeze(self):
        rising = self.mids([100] * 20 + [101])
        self.assertEqual(competition.Breakout().signal("BTC-USD", rising, False, {}), "BUY")
        self.assertEqual(competition.VolatilitySqueeze().signal("BTC-USD", rising, False, {}), "BUY")
        self.assertEqual(competition.TrendFollowing().signal("BTC-USD", self.mids([100] * 15 + [105] * 5), False, {}),
                         "BUY")
        self.assertEqual(competition.Breakout().signal("BTC-USD", self.mids([100] * 20 + [99]), True, {}), "SELL")

    def test_insufficient_history_never_signals(self):
        for s in competition.STRATEGIES:
            self.assertIsNone(s.signal("BTC-USD", self.mids([100] * 3), False, {"bought": True, "observations": 2}),
                              s.name)


class CompetitionTests(unittest.TestCase):
    def test_flat_market_only_benchmarks_trade_and_cash_untouched(self):
        comp = competition.run_competition(frames(["100"] * 30))
        board = {r["strategy"]: r for r in competition.leaderboard(comp)}
        self.assertEqual(board["cash"]["equity"], "100")
        self.assertEqual(board["cash"]["fills"], 0)
        self.assertEqual(board["btc_hold"]["fills"], 1)
        self.assertEqual(board["dca"]["fills"], 1)
        self.assertLess(D(board["btc_hold"]["equity"]), 100)  # modeled costs, no free lunch
        for name in ("momentum", "mean_reversion", "breakout", "trend", "volatility_squeeze"):
            self.assertEqual(board[name]["fills"], 0, name)

    def test_sandboxes_are_isolated(self):
        comp = competition.run_competition(frames(["100"] * 11 + ["101"] * 3))
        sb = comp["sandboxes"]
        self.assertIn("BTC-USD", sb["btc_hold"]["positions"])
        self.assertTrue(sb["momentum"]["positions"])
        self.assertNotIn("BTC-USD", sb["cash"]["positions"])
        self.assertIsNot(sb["momentum"]["positions"], sb["breakout"]["positions"])
        total_cash_used = 100 - D(sb["momentum"]["cash"])
        self.assertLessEqual(total_cash_used, D("30.01"))  # 3 positions x 10% cap

    def test_stop_loss_exit_and_losses_recorded(self):
        comp = competition.run_competition(frames(["100"] * 11 + ["101", "95", "95"]))
        mom = comp["sandboxes"]["momentum"]
        self.assertEqual(mom["positions"], {})
        self.assertTrue(all(D(p) < 0 for p in mom["pnls"]))
        self.assertGreater(D(mom["max_drawdown"]), 0)

    def test_partial_feed_blocks_entries_but_not_marking(self):
        data = frames(["100"] * 11 + ["101"], coins=COINS[:4])
        comp = competition.run_competition(data)
        self.assertEqual(comp["sandboxes"]["momentum"]["positions"], {})
        self.assertEqual(comp["sandboxes"]["btc_hold"]["rejections"].get("incomplete feed"), 12)

    def test_state_is_json_serializable_and_deterministic(self):
        data = frames(["100"] * 11 + ["101"] * 3 + ["99"] * 5)
        a, b = competition.run_competition(data), competition.run_competition(data)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))

    def test_freshness_filter(self):
        now = START + timedelta(seconds=200)
        quotes = {"BTC-USD": quote("1", START + timedelta(seconds=150)), "ETH-USD": quote("1", START),
                  "SOL-USD": quote("1", START + timedelta(seconds=300))}
        self.assertEqual(list(competition.fresh_quotes(quotes, now)), ["BTC-USD"])


class PromotionTests(unittest.TestCase):
    def row(self, **overrides):
        base = {"strategy": "momentum", "benchmark": False, "exits": 40, "observations": 5000,
                "total_return": "0.05", "max_drawdown": "0.05", "profit_factor": {"value": "1.4", "reason": None}}
        base.update(overrides)
        return base

    def rows(self, btc="0.02"):
        return [{"strategy": "btc_hold", "total_return": btc}]

    def test_all_evidence_required(self):
        oos = {"mean_return_95ci": ["0.001", "0.01"]}
        self.assertTrue(competition.promotion_report(self.row(), self.rows(), oos)["eligible"])
        report = competition.promotion_report(self.row(), self.rows())
        self.assertFalse(report["eligible"])
        self.assertIn("no walk-forward evidence supplied", json.dumps(report))
        for overrides in (dict(exits=3), dict(observations=10), dict(total_return="-0.01"),
                          dict(total_return="0.01"), dict(max_drawdown="0.2"),
                          dict(profit_factor={"value": None, "reason": "no losing exits"})):
            self.assertFalse(competition.promotion_report(self.row(**overrides), self.rows(), oos)["eligible"],
                             overrides)
        self.assertFalse(competition.promotion_report(self.row(), self.rows(), {"mean_return_95ci": ["-0.01", "0.02"]})
                         ["eligible"])

    def test_benchmarks_never_eligible_and_promotion_never_automatic(self):
        report = competition.promotion_report(self.row(benchmark=True), self.rows(),
                                              {"mean_return_95ci": ["0.001", "0.01"]})
        self.assertFalse(report["eligible"])
        self.assertIn("never automatic", report["requires"])


if __name__ == "__main__":
    unittest.main()
