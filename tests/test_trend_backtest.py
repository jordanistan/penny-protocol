import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import trend_backtest as tb  # noqa: E402
from engine import COINS  # noqa: E402


def series(rate, n=24 * 120):
    # Synthetic smooth series; not market data.
    return [100 * rate ** i for i in range(n)]


class BacktestToolTests(unittest.TestCase):
    def test_flat_market_with_no_signal_matches_cash(self):
        close = {c: series(1.0) for c in COINS}
        chosen, frac, maxpos = tb.candidates(close)["28d momentum + SMA50d (chosen)"]
        r = tb.simulate(close, chosen, 0, len(close["BTC-USD"]), frac, maxpos)
        self.assertEqual((r["return"], r["exits"]), (0.0, 0))

    def test_steady_uptrend_is_held_and_costs_are_charged(self):
        close = {c: series(1.0001) for c in COINS}
        chosen, _, _ = tb.candidates(close)["28d momentum + SMA50d (chosen)"]
        r = tb.simulate(close, chosen, 0, len(close["BTC-USD"]), 0.10, 3)
        self.assertGreater(r["return"], 0)
        no_cost = tb.simulate(close, chosen, 0, len(close["BTC-USD"]), 0.10, 3, cost=0.0)
        self.assertLess(r["return"], no_cost["return"])


if __name__ == "__main__":
    unittest.main()
