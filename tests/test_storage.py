import io
import json
import sqlite3
import tempfile
import unittest
import warnings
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
        with sqlite3.connect(self.db) as connection:
            connection.execute("CREATE TABLE state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
            connection.execute("INSERT INTO state VALUES (1, ?)", (json.dumps(legacy),))
        restored = load(self.db, initial)
        self.assertEqual(restored["cash"], "100")
        with connect(self.db) as connection:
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
        with connect(self.db) as connection:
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


    def test_operations_close_connections(self):
        import gc
        gc.collect()  # discard connections left by tests that call connect() directly
        with tempfile.TemporaryDirectory() as directory, warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            path = Path(directory) / "closed.sqlite3"
            state = load(path, initial)
            record(state, "equity", {"equity": "100", "cash": "100"})
            save(path, state)
            list(iter_ledger(path))
            gc.collect()
        self.assertFalse([w for w in caught if issubclass(w.category, ResourceWarning)])

if __name__ == "__main__":
    unittest.main()
