import unittest
from datetime import datetime, timezone

from marketdata import attach_rules, parse_book, parse_product


NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


class MarketDataTests(unittest.TestCase):
    def test_parses_public_level_one_book_without_multiplying_order_count(self):
        raw = {
            "time": NOW.isoformat(),
            "bids": [["100", "2.5", 7]],
            "asks": [["101", "3.5", 9]],
            "auction_mode": False,
        }
        result = parse_book(raw, NOW)
        self.assertEqual(result["bid_size"], "2.5")
        self.assertEqual(result["ask_size"], "3.5")
        self.assertTrue(result["book_trading_enabled"])

    def test_product_metadata_must_match_expected_usd_product(self):
        raw = {
            "id": "BTC-USD",
            "quote_currency": "USD",
            "base_increment": "0.00000001",
            "quote_increment": "0.01",
            "min_market_funds": "10",
            "status": "online",
            "auction_mode": False,
        }
        rules = parse_product(raw, "BTC-USD")
        self.assertEqual(rules["min_notional"], "10")
        self.assertTrue(rules["trading_enabled"])
        with self.assertRaisesRegex(ValueError, "unexpected"):
            parse_product(raw, "ETH-USD")

    def test_auction_or_restricted_status_disables_market_fills(self):
        raw = {
            "id": "BTC-USD",
            "quote_currency": "USD",
            "base_increment": "0.00000001",
            "quote_increment": "0.01",
            "min_market_funds": "10",
            "status": "online",
            "post_only": True,
        }
        self.assertFalse(parse_product(raw, "BTC-USD")["trading_enabled"])
        quote = {"book_trading_enabled": False}
        rules = {"BTC-USD": {"base_increment": "1", "quote_increment": "1", "min_notional": "1", "trading_enabled": True}}
        self.assertFalse(attach_rules({"BTC-USD": quote}, rules)["BTC-USD"]["trading_enabled"])


if __name__ == "__main__":
    unittest.main()
