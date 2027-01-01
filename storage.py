"""SQLite persistence and append-only scientific ledger."""

import argparse
import json
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path


SCHEMA_VERSION = 2
LEDGER_KINDS = ("decision", "order", "fill", "equity")


def connect(path):
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        # REPLACE conflict resolution deletes rows without firing delete triggers
        # unless recursive triggers are on (per connection, not stored in the file).
        connection.execute("PRAGMA recursive_triggers=ON")
        migrate(connection)
    except BaseException:
        connection.close()  # e.g. disk full: do not leak the half-opened handle
        raise
    return connection


@contextmanager
def session(path):
    """Transaction that commits on success, rolls back on error, and always closes."""
    connection = connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def migrate(connection):
    """Apply forward-only, idempotent schema migrations."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS state "
        "(id INTEGER PRIMARY KEY CHECK (id = 1), body TEXT NOT NULL)"
    )
    current = connection.execute(
        "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
    ).fetchone()[0]
    if current < 1:
        connection.execute(
            "CREATE TABLE ledger ("
            "sequence INTEGER PRIMARY KEY, record_id TEXT NOT NULL UNIQUE, "
            "kind TEXT NOT NULL CHECK (kind IN ('decision','order','fill','equity')), "
            "occurred_at TEXT NOT NULL, decision_id TEXT, payload TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TRIGGER ledger_no_update BEFORE UPDATE ON ledger "
            "BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END"
        )
        connection.execute(
            "CREATE TRIGGER ledger_no_delete BEFORE DELETE ON ledger "
            "BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) "
            "VALUES (1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))"
        )
    if current < 2:
        # INSERT OR REPLACE / REPLACE must not rewrite a row, even on a connection
        # without recursive_triggers. The triggers guard against code defects, not
        # against someone with write access to the file (who can drop them).
        connection.execute(
            "CREATE TRIGGER IF NOT EXISTS ledger_no_replace BEFORE INSERT ON ledger "
            "WHEN EXISTS (SELECT 1 FROM ledger WHERE sequence = NEW.sequence OR record_id = NEW.record_id) "
            "BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) "
            "VALUES (2, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))"
        )
    if current > SCHEMA_VERSION:
        raise RuntimeError(f"database schema {current} is newer than {SCHEMA_VERSION}")
    if current < SCHEMA_VERSION:
        connection.commit()  # record the migration even if the caller only reads


def load(path, initial_factory):
    with session(path) as connection:
        row = connection.execute("SELECT body FROM state WHERE id = 1").fetchone()
    state = json.loads(row[0]) if row else initial_factory()
    state["_journal"] = []
    return state


def save(path, state):
    """Atomically append pending records and update the resumable snapshot."""
    pending = list(state.get("_journal", ()))
    snapshot = dict(state)
    snapshot.pop("_journal", None)
    with session(path) as connection:
        for record in pending:
            connection.execute(
                "INSERT INTO ledger "
                "(sequence, record_id, kind, occurred_at, decision_id, payload) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record["sequence"],
                    record["record_id"],
                    record["kind"],
                    record["occurred_at"],
                    record.get("decision_id"),
                    json.dumps(record["payload"], sort_keys=True, separators=(",", ":")),
                ),
            )
        connection.execute(
            "INSERT INTO state(id, body) VALUES (1, ?) "
            "ON CONFLICT(id) DO UPDATE SET body = excluded.body",
            (json.dumps(snapshot, sort_keys=True, separators=(",", ":")),),
        )
    state["_journal"] = []


def iter_ledger(path, tail=None, batch=500):
    """Yield ledger records in sequence order.

    Rows are streamed in batches instead of loaded all at once. With ``tail``,
    only the newest ``tail`` records are read (still yielded oldest first), so
    a restart does not scan the whole append-only history.
    """
    if tail is not None and (type(tail) is not int or tail < 0):
        raise ValueError("tail must be a non-negative integer")
    columns = "sequence, record_id, kind, occurred_at, decision_id, payload"
    if tail is None:
        query, params = f"SELECT {columns} FROM ledger ORDER BY sequence", ()
    else:
        query = (f"SELECT {columns} FROM (SELECT {columns} FROM ledger "
                 "ORDER BY sequence DESC LIMIT ?) ORDER BY sequence")
        params = (tail,)
    with session(path) as connection:
        cursor = connection.execute(query, params)
        while rows := cursor.fetchmany(batch):
            for sequence, record_id, kind, occurred_at, decision_id, payload in rows:
                yield {
                    "sequence": sequence,
                    "record_id": record_id,
                    "kind": kind,
                    "occurred_at": occurred_at,
                    "decision_id": decision_id,
                    "payload": json.loads(payload),
                }


def export_jsonl(path, output):
    for record in iter_ledger(path):
        output.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Export Penny Protocol's append-only ledger")
    parser.add_argument("--db", default="data/penny.sqlite3", type=Path)
    args = parser.parse_args(argv)
    export_jsonl(args.db, sys.stdout)


if __name__ == "__main__":
    main()
