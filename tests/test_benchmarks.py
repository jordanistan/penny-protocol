import unittest
from datetime import datetime, timezone
from decimal import Decimal as D

from benchmarks import BenchmarkTracker
from engine import COINS, initial
from replay import ReplayFrame


NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


def market(price="100"):
    return {
        product: {
            "bid": price,
            "ask": price,
            "bid_size": "100",
            "ask_size": "100",
            "base_increment": "0.00000001",
            "quote_increment": "0.01",
            "min_notional": "1",
            "trading_enabled": True,
            "time": NOW.isoformat(),
        }
        for product in COINS
    }


class BenchmarkTests(unittest.TestCase):
    def test_cash_and_buy_hold_share_the_strategy_timestamp(self):
        tracker = BenchmarkTracker()
        state = initial(NOW)
        state["equity"] = "100"
        tracker.observe(state, ReplayFrame(NOW, market(), ("test fixture",)))
        result = tracker.result()
        self.assertTrue(result["available"])
        self.assertEqual(result["latest"]["time"], NOW.isoformat())
        self.assertEqual(D(result["latest"]["cash_equity"]), D("100"))
        self.assertLess(D(result["latest"]["buy_hold_equity"]), D("100"))
        self.assertEqual(D(result["latest"]["strategy_minus_cash"]), D("0"))

    def test_missing_product_reports_unavailable_instead_of_fabricating(self):
        quotes = market()
        quotes.pop("AVAX-USD")
        tracker = BenchmarkTracker()
        tracker.observe(initial(NOW), ReplayFrame(NOW, quotes, ("test fixture",)))
        result = tracker.result()
        self.assertFalse(result["available"])
        self.assertIn("no complete", result["reason"])

    def test_unfillable_product_stays_as_cash_and_is_reported(self):
        quotes = market()
        quotes["BTC-USD"]["trading_enabled"] = False
        tracker = BenchmarkTracker()
        tracker.observe(initial(NOW), ReplayFrame(NOW, quotes, ("test fixture",)))
        result = tracker.result()
        self.assertIn("BTC-USD", result["rejections"])
        self.assertNotIn("BTC-USD", result["holdings"])
        self.assertGreaterEqual(D(result["unallocated_cash"]), D("20"))


if __name__ == "__main__":
    unittest.main()
