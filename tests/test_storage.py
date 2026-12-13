import io
import json
import sqlite3
import tempfile
import unittest
import warnings
from contextlib import closing
from pathlib import Path

from engine import initial, record
from storage import SCHEMA_VERSION, connect, export_jsonl, iter_ledger, load, save


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "penny.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def test_migrates_existing_snapshot_database(self):
        legacy = initial()
        legacy.pop("ledger_seq")
        legacy.pop("_journal")
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute("CREATE TABLE state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
            connection.execute("INSERT INTO state VALUES (1, ?)", (json.dumps(legacy),))
        restored = load(self.db, initial)
        self.assertEqual(restored["cash"], "100")
        with closing(connect(self.db)) as connection, connection:
            version = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        self.assertEqual(version, SCHEMA_VERSION)

    def test_save_appends_pending_records_once_and_restores_sequence(self):
        state = initial()
        record(state, "decision", {"outcome": "ABSTAIN", "reason": "test"})
        save(self.db, state)
        save(self.db, state)
        records = list(iter_ledger(self.db))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["payload"]["reason"], "test")
        restored = load(self.db, initial)
        self.assertEqual(restored["ledger_seq"], 1)
        self.assertEqual(restored["_journal"], [])

    def test_ledger_rejects_update_and_delete(self):
        state = initial()
        record(state, "equity", {"equity": "100"})
        save(self.db, state)
        with closing(connect(self.db)) as connection, connection:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                connection.execute("UPDATE ledger SET kind = 'fill'")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                connection.execute("DELETE FROM ledger")

    def test_jsonl_export_is_sequence_ordered_and_machine_readable(self):
        state = initial()
        record(state, "decision", {"outcome": "BUY"})
        record(state, "order", {"side": "BUY"}, "ledger-00000000000000000001")
        save(self.db, state)
        output = io.StringIO()
        export_jsonl(self.db, output)
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([row["sequence"] for row in rows], [1, 2])
        self.assertEqual(rows[1]["decision_id"], rows[0]["record_id"])


    def _ledger_with(self, count):
        state = initial()
        for n in range(count):
            record(state, "decision", {"outcome": "ABSTAIN", "reason": f"r{n}"})
        save(self.db, state)

    def test_tail_returns_newest_records_oldest_first(self):
        self._ledger_with(7)
        tail = list(iter_ledger(self.db, tail=3))
        self.assertEqual([r["payload"]["reason"] for r in tail], ["r4", "r5", "r6"])
        self.assertEqual([r["sequence"] for r in tail], sorted(r["sequence"] for r in tail))
        self.assertEqual(list(iter_ledger(self.db, tail=0)), [])
        self.assertEqual(len(list(iter_ledger(self.db, tail=50))), 7)

    def test_streaming_crosses_batch_boundaries_in_order(self):
        self._ledger_with(5)
        streamed = list(iter_ledger(self.db, batch=2))
        self.assertEqual([r["payload"]["reason"] for r in streamed], [f"r{n}" for n in range(5)])
        self.assertEqual(streamed, list(iter_ledger(self.db)))

    def test_tail_rejects_invalid_values(self):
        self._ledger_with(1)
        for bad in (-1, 1.5, "3", True):
            with self.assertRaises(ValueError):
                list(iter_ledger(self.db, tail=bad))

    def test_operations_close_connections(self):
        import gc
        with tempfile.TemporaryDirectory() as directory, warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            path = Path(directory) / "closed.sqlite3"
            state = load(path, initial)
            record(state, "equity", {"equity": "100", "cash": "100"})
            save(path, state)
            list(iter_ledger(path))
            list(iter_ledger(path, tail=1))
            next(iter_ledger(path))  # abandoned mid-stream
            gc.collect()
        self.assertFalse([w for w in caught if issubclass(w.category, ResourceWarning)])

if __name__ == "__main__":
    unittest.main()
