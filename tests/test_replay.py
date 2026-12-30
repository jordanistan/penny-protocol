import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine import COINS
from replay import SimulationClock, read_frames, run_replay, summary
from redteam import rising_bars


SOURCE = "synthetic unit-test fixture; not real market data"
START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def rows(frame_count=12):
    result = []
    for index in range(frame_count):
        observed = (START + timedelta(minutes=index)).isoformat()
        for product in COINS:
            price = "101" if index == 11 and product == "BTC-USD" else "100"
            result.append({"time": observed, "product_id": product, "bid": price, "ask": price, "bid_size": "100", "ask_size": "100", "base_increment": "0.00000001", "quote_increment": "0.01", "min_notional": "1", "trading_enabled": True, "source": SOURCE})
    return result


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "quotes.jsonl"

    def tearDown(self):
        self.temp.cleanup()

    def write(self, records):
        self.path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")

    def test_replay_is_deterministic_and_uses_simulation_timestamps(self):
        self.write(rows())
        first = run_replay(read_frames(self.path), bars=rising_bars(START))
        second = run_replay(read_frames(self.path), bars=rising_bars(START))
        self.assertEqual(first, second)
        self.assertEqual(first["tick"], 12)
        self.assertEqual(first["trades"][0]["time"], START.isoformat())  # supplied history lets the first daily check act
        self.assertEqual(summary(first)["starting_cash"], "100")
        self.assertEqual(first["replay"]["sources"], [SOURCE])

    def test_engine_observer_never_receives_future_frame(self):
        self.write(rows(3))
        observed = []

        def inspect(state, frame):
            observed.append((state["tick"], frame.time, len(state["history"]["BTC-USD"])))

        run_replay(read_frames(self.path), inspect)
        self.assertEqual([count for _, _, count in observed], [1, 2, 3])
        self.assertEqual([tick for tick, _, _ in observed], [1, 2, 3])

    def test_ledger_records_stream_and_do_not_accumulate_in_memory(self):
        self.write(rows(2))
        batches = []
        state = run_replay(read_frames(self.path), record_sink=lambda records: batches.append(records))
        self.assertEqual(len(batches), 2)
        self.assertTrue(all(batch for batch in batches))
        self.assertEqual(state["_journal"], [])
        self.assertEqual(state["replay"]["ledger_records"], sum(map(len, batches)))

    def test_rejects_out_of_order_and_duplicate_rows(self):
        records = rows(2)
        records[-1], records[0] = records[0], records[-1]
        self.write(records)
        with self.assertRaisesRegex(ValueError, "chronological"):
            list(read_frames(self.path))
        duplicate = rows(1)
        duplicate.append(dict(duplicate[0]))
        self.write(duplicate)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            list(read_frames(self.path))

    def test_rejects_missing_provenance_and_unknown_products(self):
        record = rows(1)[0]
        record["source"] = ""
        self.write([record])
        with self.assertRaisesRegex(ValueError, "provenance"):
            list(read_frames(self.path))
        record["source"] = SOURCE
        record["product_id"] = "DOGE-USD"
        self.write([record])
        with self.assertRaisesRegex(ValueError, "unsupported product"):
            list(read_frames(self.path))

    def test_simulation_clock_refuses_backwards_time(self):
        clock = SimulationClock(START)
        with self.assertRaisesRegex(ValueError, "backwards"):
            clock.advance(START - timedelta(seconds=1))
        with self.assertRaisesRegex(ValueError, "timezone"):
            SimulationClock(datetime(2025, 1, 1))


if __name__ == "__main__":
    unittest.main()
