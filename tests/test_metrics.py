import io
import json
import sys
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import metrics  # noqa: E402

# Synthetic unit-test fixture; not real market data or trading results.


def rec(seq, kind, payload, at="2026-01-01T00:00:00+00:00"):
    return {"sequence": seq, "kind": kind, "occurred_at": at, "payload": payload}


class CompoundTests(unittest.TestCase):
    def test_compound_uses_realized_returns(self):
        self.assertEqual(metrics.compound("100", ["0.10", "-0.10"]), D("99.00"))

    def test_compound_rejects_impossible_loss(self):
        with self.assertRaises(ValueError):
            metrics.compound("100", ["-1.5"])

    def test_period_returns_rejects_nonpositive_equity(self):
        with self.assertRaises(ValueError):
            metrics.period_returns(["100", "0"])


class DrawdownTests(unittest.TestCase):
    def test_peak_to_trough(self):
        points = [("a", "100"), ("b", "120"), ("c", "90"), ("d", "130"), ("e", "117")]
        dd = metrics.max_drawdown(points)
        self.assertEqual(D(dd["fraction"]), D("0.25"))
        self.assertEqual(D(dd["amount"]), D("30"))
        self.assertEqual((dd["peak_time"], dd["trough_time"]), ("b", "c"))

    def test_monotonic_curve_has_zero_drawdown(self):
        dd = metrics.max_drawdown([("a", "1"), ("b", "2")])
        self.assertEqual(D(dd["fraction"]), 0)
        self.assertIsNone(dd["trough_time"])


class RatioTests(unittest.TestCase):
    def test_sharpe_requires_minimum_sample(self):
        result = metrics.sharpe(["0.01"] * 5, 365)
        self.assertIsNone(result["value"])
        self.assertEqual(result["samples"], 5)

    def test_sharpe_zero_variance_unavailable(self):
        self.assertIsNone(metrics.sharpe(["0.01"] * 40, 365)["value"])

    def test_sharpe_known_value(self):
        returns = ["0.02", "0.00"] * 2
        # mean 0.01, sample std sqrt(0.0004/3); periods 1 -> 0.01/0.011547 = 0.866
        result = metrics.sharpe(returns, 1, min_samples=2)
        self.assertAlmostEqual(float(result["value"]), 0.8660254, places=6)

    def test_sortino_only_penalizes_downside(self):
        result = metrics.sortino(["0.02", "-0.01"] * 2, 1, min_samples=2)
        # mean 0.005, downside sqrt((2*0.0001)/4)=0.0070711 -> 0.7071
        self.assertAlmostEqual(float(result["value"]), 0.7071068, places=6)

    def test_sortino_without_losses_unavailable(self):
        self.assertIsNone(metrics.sortino(["0.01", "0.02"] * 20, 365)["value"])


class TradeStatsTests(unittest.TestCase):
    def test_profit_factor_and_win_loss(self):
        stats = metrics.trade_stats(["3", "-1", "1", "-2", "0"])
        self.assertEqual((stats["wins"], stats["losses"], stats["breakeven"]), (2, 2, 1))
        self.assertEqual(D(stats["profit_factor"]["value"]), D("4") / D("3"))
        self.assertEqual(D(stats["win_loss_ratio"]["value"]), D("2") / D("1.5"))
        self.assertEqual(D(stats["expectancy"]["value"]), D("0.2"))
        self.assertEqual(D(stats["win_rate"]["value"]), D("0.4"))

    def test_undefined_ratios_are_unavailable_not_infinite(self):
        stats = metrics.trade_stats(["1"])
        self.assertIsNone(stats["profit_factor"]["value"])
        self.assertIsNone(stats["win_loss_ratio"]["value"])
        empty = metrics.trade_stats([])
        self.assertIsNone(empty["win_rate"]["value"])


class ExpectedValueTests(unittest.TestCase):
    def test_formula_subtracts_costs(self):
        self.assertEqual(metrics.expected_value("0.6", "3", "2.5", "0.2"), D("0.6") * 3 - D("0.4") * D("2.5") - D("0.2"))

    def test_rejects_invalid_probability_and_signs(self):
        for args in (("1.1", 1, 1), ("-0.1", 1, 1), ("0.5", -1, 1), ("0.5", 1, -1), ("nan", 1, 1)):
            with self.assertRaises(ValueError):
                metrics.expected_value(*args)


class LedgerSummaryTests(unittest.TestCase):
    def ledger(self):
        return [
            rec(1, "decision", {"outcome": "BUY"}),
            rec(2, "fill", {"side": "BUY", "status": "FULL", "gross": "10", "fee": "0.06", "pnl": None}),
            rec(3, "equity", {"equity": "99.5", "cash": "89.9"}, "2026-01-01T00:00:30+00:00"),
            rec(4, "fill", {"side": "SELL", "status": "PARTIAL", "gross": "5", "fee": "0.03", "pnl": "-0.2"}),
            rec(5, "equity", {"equity": "99.0", "cash": "94.8"}, "2026-01-01T00:01:00+00:00"),
            rec(6, "fill", {"side": "SELL", "status": "FULL", "gross": "5.4", "fee": "0.03", "pnl": "0.3"}),
            rec(7, "equity", {"equity": "100.1", "cash": "100.1"}, "2026-01-01T00:01:30+00:00"),
        ]

    def test_summary_reconciles_pnl_and_fees(self):
        report = metrics.summarize_ledger(self.ledger())
        self.assertTrue(report["paper_only"])
        self.assertEqual(report["fills"], {"total": 3, "buys": 1, "sells": 2, "partial": 1})
        self.assertEqual(D(report["net_fees"]), D("0.12"))
        self.assertEqual(D(report["realized_pnl"]), D("0.1"))
        self.assertEqual(D(report["unrealized_pnl_estimate"]), D("0"))
        self.assertEqual(D(report["total_return"]), D("0.001"))
        self.assertEqual(D(report["max_drawdown"]["amount"]), D("1.0"))
        self.assertEqual(D(report["turnover"]), D("20.4") / (D("298.6") / 3))
        self.assertIsNone(report["sharpe"]["value"])
        self.assertIn("periods_per_year", report["sharpe"]["reason"])

    def test_insufficient_sample_ratios_stay_unavailable(self):
        report = metrics.summarize_ledger(self.ledger(), periods_per_year=1051200)
        self.assertIsNone(report["sharpe"]["value"])
        self.assertEqual(report["sharpe"]["samples"], 3)

    def test_empty_ledger_reports_no_marks(self):
        report = metrics.summarize_ledger([])
        self.assertEqual(report["status"], "no equity marks recorded")
        self.assertNotIn("total_return", report)

    def test_rejects_out_of_order_sequence(self):
        records = self.ledger()
        records[1], records[2] = records[2], records[1]
        with self.assertRaises(ValueError):
            metrics.summarize_ledger(records)

    def test_cli_reads_jsonl(self):
        text = "".join(json.dumps(r) + "\n" for r in self.ledger())
        report = metrics.summarize_ledger(metrics.read_jsonl(io.StringIO(text)))
        self.assertEqual(report["equity_marks"], 3)

    def test_read_jsonl_rejects_non_objects(self):
        with self.assertRaises(ValueError):
            list(metrics.read_jsonl(io.StringIO("[1,2]\n")))

    def test_engine_journal_is_summarizable(self):
        import engine
        state = engine.initial()
        engine.step(state, {})  # feed unavailable: abstain, no equity mark
        self.assertEqual(metrics.summarize_ledger(state["_journal"])["status"], "no equity marks recorded")


if __name__ == "__main__":
    unittest.main()
