import io
import json
import unittest
from datetime import datetime, timedelta, timezone

import candles
from engine import COINS, initial, BAR_KEEP

NOW = datetime(2027, 1, 1, 6, 30, tzinfo=timezone.utc)
HOUR = int(NOW.replace(minute=0).timestamp())


def row(offset_hours, close="100"):
    # Synthetic candle fixture in Coinbase's [time, low, high, open, close, volume] shape; not real data.
    return [HOUR - offset_hours * 3600, 99, 101, 100, close, 1]


class ParseTests(unittest.TestCase):
    def test_parses_sorts_and_dedupes(self):
        out = candles.parse_candles([row(0, "2"), row(1, "1"), row(0, "3")], NOW)
        self.assertEqual([v for _, v in out], ["1", "3"])
        self.assertEqual(out[-1][0], NOW.replace(minute=0).isoformat())

    def test_rejects_malformed_future_and_unaligned(self):
        for bad in ([["x", 1, 1, 1, 1, 1]], [row(0, "NaN")], [row(0, "-1")], [row(0, "0")], [[HOUR + 3600, 1, 1, 1, 1, 1]],
                    [[HOUR + 60, 1, 1, 1, 1, 1]], [[True, 1, 1, 1, 1, 1]], [row(0)[:3]], {"message": "x"}):
            with self.assertRaises(ValueError, msg=bad):
                candles.parse_candles(bad, NOW)


class FetchTests(unittest.TestCase):
    def test_pages_by_300_hours_on_the_fixed_host(self):
        urls = []

        def opener(request, timeout):
            urls.append(request.full_url)
            return io.BytesIO(json.dumps([row(0)]).encode())
        candles.fetch_hourly("BTC-USD", NOW, hours=BAR_KEEP, opener=opener)
        self.assertEqual(len(urls), -(-BAR_KEEP // 300))
        self.assertTrue(all(u.startswith("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=3600&")
                            for u in urls))
        with self.assertRaises(ValueError):
            candles.fetch_hourly("../../etc", NOW, opener=opener)


class SeedTests(unittest.TestCase):
    def test_seed_records_provenance_and_skips_failures_without_inventing(self):
        state = initial(NOW)

        def fetcher(coin, now):
            if coin == "AVAX-USD":
                raise OSError("network down")
            return [((NOW - timedelta(hours=h)).replace(minute=0).isoformat(), "100") for h in (2, 1)]
        with self.assertLogs(level="WARNING"):
            seeded = candles.seed(state, NOW, fetcher)
        self.assertEqual(seeded, [c for c in COINS if c != "AVAX-USD"])
        self.assertNotIn("AVAX-USD", state["bars"])
        self.assertEqual(len(state["bars"]["BTC-USD"]), 2)
        self.assertEqual(state["bar_sources"]["BTC-USD"]["source"], candles.SOURCE)
        self.assertIn("4 of 5", state["agents"]["Scout"]["message"])


if __name__ == "__main__":
    unittest.main()
