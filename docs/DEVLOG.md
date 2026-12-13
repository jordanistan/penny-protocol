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

### Public market WebSocket
- Added one dependency-free TLS WebSocket connection to Coinbase's fixed public `ws-feed` host. It subscribes once to `ticker_batch` and `heartbeat` for the five allowlisted USD products; the single request stays far below Coinbase's documented client-message rate limits.
- Validated and bounded the WebSocket handshake, frames, fragmented JSON, product IDs, quote values and quote age. Out-of-order sequence values are ignored; gaps and reconnects are observable in `feed_health` but are not presented as missing trades or reconstructed data.
- Added capped exponential reconnect delay, observable five-second heartbeat health and a conservative 90-second local quote window (inside the existing 120-second exchange-time rejection). If all five WebSocket quotes are not fresh, the engine fetches the existing public REST snapshots and still refuses entries on an incomplete result.
- Architectural decision: use a small stdlib implementation instead of adding a third-party WebSocket package, preserving the existing image footprint and optional-inference boundary. Compression is deliberately not negotiated; messages are capped at 1 MiB.
- Assumption: batched best bid/ask messages are self-contained market snapshots. Sequence gaps are recorded for diagnostics, not fabricated or replayed.
- Limitation: live order-book depth is not maintained yet, and REST fallback adds up to five public requests per engine cycle during startup or feed failure.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 23 tests passed.
- Live verification (2026-12-12): an eight-second unauthenticated public-feed probe connected with zero reconnects and returned fresh quotes for all five allowlisted products. Sequence-gap telemetry was 36; no missing messages were invented.
- Container verification (2026-12-12): final `docker build -t penny-protocol:test .` passed as image `sha256:2a2efd194311ef85efc63f2112987a2f0f10c5b6deb1afb5652c16e179b96ce3`. A temporary read-only container on loopback returned HTTP state with the $100 wallet and five public quotes; it was then stopped and removed.
- Failure encountered: the first live probe was sandboxed from DNS and recorded four reconnect attempts with no quotes. Retrying with explicit network permission succeeded.
