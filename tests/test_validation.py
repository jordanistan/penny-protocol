import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import validation  # noqa: E402
from engine import COINS  # noqa: E402
from replay import ReplayFrame  # noqa: E402

START = datetime(2025, 1, 1, tzinfo=timezone.utc)
SOURCE = "synthetic unit-test fixture; not real market data"


def frames(n, price=lambda i: "100"):
    result = []
    for i in range(n):
        t = START + timedelta(minutes=i)
        quotes = {c: {"bid": price(i), "ask": price(i), "bid_size": "100", "ask_size": "100",
                      "base_increment": "0.00000001", "quote_increment": "0.01", "min_notional": "1",
                      "trading_enabled": True, "time": t.isoformat()} for c in COINS}
        result.append(ReplayFrame(t, quotes, (SOURCE,)))
    return result


class SplitTests(unittest.TestCase):
    def test_chronological_split_preserves_order(self):
        train, val, test = validation.chronological_split(frames(10))
        self.assertEqual((len(train), len(val), len(test)), (6, 2, 2))
        self.assertLess(train[-1].time, val[0].time)
        self.assertLess(val[-1].time, test[0].time)

    def test_split_rejects_bad_fractions_or_order(self):
        for args in ((D("0"), D("0.2")), (D("0.8"), D("0.2")), (D("0.5"), D("-0.1"))):
            with self.assertRaises(ValueError):
                validation.chronological_split(frames(10), *args)
        shuffled = frames(5)
        shuffled[1], shuffled[2] = shuffled[2], shuffled[1]
        with self.assertRaises(ValueError):
            validation.chronological_split(shuffled)

    def test_rolling_and_anchored_windows_never_overlap(self):
        rolling = validation.walk_forward_windows(10, 4, 2)
        self.assertEqual(rolling, [(0, 4, 4, 6), (2, 6, 6, 8), (4, 8, 8, 10)])
        anchored = validation.walk_forward_windows(10, 4, 2, anchored=True)
        self.assertEqual([w[0] for w in anchored], [0, 0, 0])
        for a, b, c, d in rolling + anchored:
            self.assertLessEqual(b, c)

    def test_walk_forward_fit_sees_only_past(self):
        data = frames(12)
        seen = []

        def fit(train):
            seen.append(max(f.time for f in train))
            return len(train)

        def evaluate(test, params):
            self.assertGreater(min(f.time for f in test), seen[-1])
            return {"total_return": "0.01", "max_drawdown": {"fraction": "0"}, "trades": {"exits": 0}}
        report = validation.walk_forward(data, 4, 2, fit=fit, evaluate=evaluate)
        self.assertEqual(len(report["windows"]), 4)
        self.assertEqual(report["consistency"]["positive"], 4)

    def test_default_evaluation_replays_each_test_window_from_100(self):
        report = validation.walk_forward(frames(30), 10, 10)
        self.assertEqual(len(report["windows"]), 2)
        for window in report["windows"]:
            self.assertEqual(D(window["total_return"]), 0)  # flat synthetic prices, no entries
        self.assertIsNone(report["consistency"]["positive"])


class UncertaintyTests(unittest.TestCase):
    def test_wilson_interval_known_values(self):
        lo, hi = validation.wilson_interval(5, 10)
        self.assertAlmostEqual(float(lo), 0.2366, places=4)
        self.assertAlmostEqual(float(hi), 0.7634, places=4)
        lo, hi = validation.wilson_interval(0, 10)
        self.assertEqual(lo, 0)
        self.assertGreater(hi, 0)

    def test_bootstrap_is_reproducible_and_brackets_mean(self):
        values = ["0.01", "-0.02", "0.03", "0.00", "0.02"]
        a = validation.bootstrap_mean_ci(values)
        self.assertEqual(a, validation.bootstrap_mean_ci(values))
        self.assertLessEqual(D(a[0]), D("0.008"))
        self.assertGreaterEqual(D(a[1]), D("0.008"))
        self.assertIsNone(validation.bootstrap_mean_ci(["0.1", "0.2"]))


class CalibrationTests(unittest.TestCase):
    def test_insufficient_sample_is_not_calibrated(self):
        report = validation.calibration_report([("0.6", True)] * 5)
        self.assertFalse(report["calibrated"])
        self.assertIsNone(report["brier"]["value"])

    def test_perfectly_calibrated_bins(self):
        preds = [("0.2", i < 4) for i in range(20)] + [("0.8", i < 16) for i in range(20)]
        report = validation.calibration_report(preds)
        self.assertTrue(report["calibrated"])
        self.assertEqual(D(report["ece"]["value"]), 0)
        self.assertEqual(D(report["brier"]["value"]), D("0.16"))
        self.assertEqual([b["count"] for b in report["bins"]], [20, 20])

    def test_overconfidence_shows_as_calibration_error(self):
        preds = [("0.9", i < 15) for i in range(30)]
        self.assertAlmostEqual(float(validation.calibration_report(preds)["ece"]["value"]), 0.4)

    def test_rejects_invalid_predictions(self):
        for bad in ([("1.2", True)], [("0.5", 1)], [("nan", False)]):
            with self.assertRaises(ValueError):
                validation.calibration_report(bad * 40)



class OutageIntegrationTests(unittest.TestCase):
    def replay(self, data):
        from replay import run_replay
        records = []
        state = run_replay(iter(data), record_sink=records.extend)
        return state, records

    def test_signal_during_partial_outage_is_not_traded(self):
        data = frames(12, price=lambda i: "101" if i == 11 else "100")
        _, baseline = self.replay(data)
        self.assertTrue(any(r["kind"] == "fill" for r in baseline))
        outage = data[:11] + [ReplayFrame(data[11].time, {c: q for c, q in data[11].quotes.items()
                                                          if c != "ETH-USD"}, data[11].sources)]
        state, records = self.replay(outage)
        self.assertFalse(any(r["kind"] == "fill" for r in records))
        self.assertEqual(state["positions"], {})
        self.assertIn("incomplete feed", [r["payload"].get("reason") for r in records if r["kind"] == "decision"])

    def test_total_outage_abstains_and_recovery_resumes(self):
        data = frames(14, price=lambda i: "101" if i >= 12 else "100")
        gap = data[:5] + [ReplayFrame(f.time, {}, f.sources) for f in data[5:7]] + data[7:]
        state, records = self.replay(gap)
        reasons = [r["payload"].get("reason") for r in records if r["kind"] == "decision"]
        self.assertEqual(reasons.count("feed unavailable"), 2)
        self.assertTrue(state["positions"], "entries resume once complete data returns")


if __name__ == "__main__":
    unittest.main()
