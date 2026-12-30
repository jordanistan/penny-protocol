import unittest
from decimal import Decimal as D

from execution import ExecutionConfig, buy_fill, sell_fill


def market(**updates):
    value = {
        "bid": "99.99",
        "ask": "100.01",
        "bid_size": "10",
        "ask_size": "10",
        "base_increment": "0.001",
        "quote_increment": "0.01",
        "min_notional": "1",
        "trading_enabled": True,
    }
    value.update(updates)
    return value


class ExecutionTests(unittest.TestCase):
    def test_buy_rounds_down_and_accounts_for_fee_and_slippage(self):
        fill = buy_fill(market(), D("10"))
        self.assertTrue(fill["filled"])
        self.assertEqual(fill["quantity"] % D("0.001"), 0)
        self.assertGreater(fill["price"], D("100.01"))
        self.assertEqual(-fill["cash_change"], fill["gross"] + fill["fee"])
        self.assertLessEqual(-fill["cash_change"], D("10"))

    def test_top_of_book_depth_causes_partial_fill(self):
        fill = buy_fill(market(ask_size="0.050"), D("10"))
        self.assertTrue(fill["filled"])
        self.assertEqual(fill["status"], "PARTIAL")
        self.assertEqual(fill["quantity"], D("0.050"))

    def test_minimum_notional_and_disabled_market_reject(self):
        self.assertEqual(buy_fill(market(min_notional="20"), D("10"))["reason"], "fill is below product minimum")
        self.assertIn("not enabled", sell_fill(market(trading_enabled=False), D("1"))["reason"])

    def test_thin_depth_buy_below_minimum_is_rejected_not_dust(self):
        fill = buy_fill(market(ask_size="0.002", min_notional="1"), D("10"))  # depth worth ~$0.20
        self.assertFalse(fill["filled"])
        self.assertEqual(fill["reason"], "fill is below product minimum")

    def test_sell_uses_observed_bid_depth(self):
        fill = sell_fill(market(bid_size="0.125"), D("1"))
        self.assertEqual(fill["status"], "PARTIAL")
        self.assertEqual(fill["quantity"], D("0.125"))
        self.assertLess(fill["price"], D("99.99"))

    def test_configuration_is_bounded(self):
        with self.assertRaisesRegex(ValueError, "fee"):
            ExecutionConfig(fee_rate="1")
        with self.assertRaisesRegex(ValueError, "slippage"):
            ExecutionConfig(slippage_rate="-0.1")
        with self.assertRaisesRegex(ValueError, "numeric"):
            ExecutionConfig(fee_rate="not-a-number")


if __name__ == "__main__":
    unittest.main()
