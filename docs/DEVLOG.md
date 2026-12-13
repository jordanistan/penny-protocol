# Development log

## v0.1 starter
- Initial stdlib Python engine, local CSS office, public REST adapter and Docker configuration.
- Rule-based roles, not LLM agents. Strategy unvalidated; simulated fills approximate.
- Eight engine unit tests and local HTTP state/pause smoke checks passed in authoring environment. Docker daemon and live network verification unavailable there; run local verification before relying on the service.

## Milestone 1: scientific simulation

### Append-only scientific ledger
- Added schema-versioned SQLite migration while preserving existing v0.1 state snapshots.
- Decisions, simulated orders, fills and equity marks are now appended transactionally with monotonically increasing IDs and decision/order provenance. Database triggers reject ledger updates and deletes.
- Added deterministic, read-only JSONL export with `python3 storage.py --db data/penny.sqlite3`.
- Assumption: one engine process owns a ledger, as documented for v0.1. The database sequence is generated from the atomically saved state; multi-writer support remains out of scope.
- Limitation: this records the current illustrative fee/slippage fill model. Depth, partial fills, precision and configurable fees remain a later Milestone 1 task and these records do not establish a trading edge.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 13 tests passed in 0.025s.
- Test result (2026-12-12): `python3 -m py_compile app.py engine.py storage.py tests/test_engine.py tests/test_storage.py` — passed with no output.
- Test result (2026-12-12): `docker build -t penny-protocol:test .` — passed; image ID `sha256:76bda74ae1e30c221b40609a011e9aff4eea254264e077205a40ddc5a28c9ec1`.
- Failure encountered: the first sandboxed Docker build could not access `/var/run/docker.sock`; retry with explicit local-daemon permission passed.
