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

### Deterministic historical replay
- Refactored the engine's clock boundary so initial state, events, decisions, fills, day changes, curve points and quote-age checks all use an injected timezone-aware UTC simulation time during replay. Live mode still defaults to the real UTC clock.
- Added a streaming JSONL adapter that requires ordered timestamps, allowlisted products, valid bid/ask values and explicit source provenance. Same-timestamp products form one frame; duplicate, unknown, oversized, timezone-free and backward records are rejected instead of repaired or fabricated.
- Replay exposes only the current frame to the engine, applies the existing incomplete-feed gate, and refuses a backward clock. Optional observers receive state only after that frame is processed.
- Added optional append-only JSONL output for replay decisions/orders/fills/equity. Records stream per frame and are cleared from working memory; the destination must not already exist.
- Architectural decision: historical data acquisition is separate from replay. This increment consumes operator-supplied real data and does not silently download, interpolate or manufacture a dataset.
- Assumption: all rows with an identical timestamp are one simultaneous observation frame. Cross-product timestamps are not rounded or aligned because doing so could introduce future leakage.
- Limitation: the replay currently consumes top-of-book bid/ask only. Depth, exchange precision, partial fills and realistic configurable fee schedules are the next roadmap task.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 29 tests passed.
- Container verification (2026-12-12): `docker build -t penny-protocol:test .` passed as image `sha256:effc1966dbd9b44c6d0d4077b60bca9327ec93f90613bdf8798b76863a9035df`.
- Test fixtures use values explicitly labeled `synthetic unit-test fixture; not real market data`; no performance claim is derived from them.
- Failures encountered: none.

### Conservative execution model
- Added deterministic paper-fill functions with configurable fee, adverse slippage and maximum quote-age inputs. Defaults remain the documented illustrative 0.6%, 0.1% and 90 seconds; assumptions are persisted in state and replay output.
- Live quotes now carry observed best bid/ask sizes. Public product metadata supplies base/quote increments, minimum notional and current market restrictions; metadata is refreshed hourly and missing/failed refreshes disable fills instead of retaining or inventing rules.
- Buy and sell quantities round down to base precision. Modeled buy prices round up and sells round down to quote precision. Fills are capped at observed level-one size and recorded as `FULL` or `PARTIAL`; partial exits preserve proportional cost basis and the remaining position.
- The REST fallback now reads the public level-one book rather than a size-free ticker. Auction or restricted-product states block simulated market fills. The WebSocket and REST paths remain unauthenticated and fixed to the five allowlisted products.
- Replay now requires depth, precision, minimum-notional and boolean trading-status fields. It accepts explicit fee/slippage options and never supplies missing execution inputs.
- Architectural decision: model only observed level-one liquidity. The simulator does not infer deeper book volume; a marketable paper order can therefore remain partially filled even though a real market order might continue through additional levels.
- Assumption: the public `min_market_funds` value is the minimum submitted paper-order notional. A valid buy order may record a smaller observed partial fill when level-one size is insufficient.
- Limitation: equity still marks the full position at best bid with modeled fee/slippage and does not haircut unobserved depth. Latency, queue position, deeper price levels and tax remain unmodeled.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 40 tests passed in 0.045s.
- Test result (2026-12-12): `python3 -m py_compile app.py engine.py execution.py marketdata.py replay.py storage.py websocket_feed.py tests/test_engine.py tests/test_execution.py tests/test_marketdata.py tests/test_replay.py tests/test_storage.py tests/test_websocket_feed.py` — passed with no output.
- Container verification (2026-12-12): `docker build -t penny-protocol:test .` passed as image `sha256:8a4edf92ae99a4e00009b9cf2df08aae5b45671f8c6734dc5db8f2d6705c23f8`.
- End-to-end verification (2026-12-12): a temporary read-only container returned the untouched `$100` wallet, five fresh public WebSocket quotes, five active heartbeats, zero reconnects, public BTC precision/minimum fields, and the configured execution assumptions. The container was stopped and removed.
- Live schema verification (2026-12-12): public `BTC-USD` product and level-one book responses passed the new validators; observed metadata reported base increment `1E-8`, quote increment `0.01`, minimum notional `1`, and enabled trading. Values are recorded only as verification output, not hard-coded.
- Failures encountered: the sandboxed live check could not resolve DNS; the first permitted request received HTTP 403 without an identifying User-Agent; the application-equivalent retry with `PennyProtocol/0.2` succeeded.

### Timestamp-matched replay benchmarks
- Added a $100 cash comparator and a five-product equal-weight buy-and-hold comparator to deterministic replay output.
- The buy-and-hold baseline starts only on a complete five-product frame, uses the same configured entry fee/slippage and product constraints, keeps rejected or unfilled allocations as cash, and marks liquidation with the same modeled costs as strategy equity.
- Every comparison stores the exact shared timestamp, strategy equity, cash equity, buy-and-hold equity, and both strategy differences. Incomplete later frames do not mix timestamps; if no complete frame exists, the benchmark reports unavailable instead of synthesizing prices.
- Architectural decision: the benchmark uses the same conservative observed level-one entry model as the strategy. Its liquidation mark, like strategy equity, estimates the full holding at best bid and therefore does not claim executable deeper liquidity.
- Assumption: equal weighting across the five fixed products is the neutral portfolio comparator for this stage. Other weighting schemes remain possible future analysis, not silently selected alternatives.
- Limitation: the result currently retains the latest comparison plus observation count rather than a full benchmark curve. Statistical split and walk-forward tooling is the next roadmap task.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 43 tests passed in 0.047s.
- Test result (2026-12-12): `python3 -m py_compile app.py benchmarks.py engine.py execution.py marketdata.py replay.py storage.py websocket_feed.py tests/test_benchmarks.py tests/test_engine.py tests/test_execution.py tests/test_marketdata.py tests/test_replay.py tests/test_storage.py tests/test_websocket_feed.py` — passed with no output.
- Test fixtures are explicitly synthetic and support accounting checks only; no benchmark result or edge is claimed.
- Failures encountered: none.

### Ledger performance and risk metrics (Claude Code, branch `claude/risk-metrics`)
- Added `metrics.py`: stdlib-only Decimal metrics computed from append-only ledger records (storage export or replay output). Covers compound growth from realized returns, period returns, maximum drawdown with peak/trough times, sample Sharpe, Sortino, trade statistics (win rate, expectancy, profit factor, win/loss ratio), the EV formula, net fees, turnover, average exposure, realized P&L and an unrealized P&L estimate.
- Architectural decision: metrics are a read-only, offline consumer of the ledger. They do not touch `engine.py`, `replay.py` or the container image, avoiding conflict with Codex's in-progress benchmark work on `codex/m1-scientific-simulation`.
- Scientific guardrails: Sharpe/Sortino require an explicit `--periods-per-year` (engine marks are not guaranteed evenly spaced) and at least 30 returns. Zero variance, no losing exits or no exits produce `value: null` with a reason, never infinity, zero or an estimate. `expected_value` requires a supplied probability and never derives one.
- Assumption: unrealized P&L = final equity − initial capital − realized P&L. Because equity marks at estimated best-bid liquidation with modeled costs, this inherits the existing mark limitation. Initial capital defaults to the $100 starting wallet and is treated as the first drawdown peak.
- Limitation: exposure is an unweighted mean over equity marks, not time-weighted. Metrics are not yet shown in the dashboard or replay summary.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 61 tests passed in 0.029s (40 existing at base `1c8899e` + 21 new).
- Test result (2026-12-12): `python3 -m py_compile metrics.py tests/test_metrics.py` — passed with no output.
- CLI smoke check on a synthetic fixture (labeled; not market data) returned the expected reconciled fees, P&L and drawdown.
- Failures encountered: first CLI run reported the initial-capital peak time as `null`; it is now labeled `initial`.

### Structured agent message protocol (Claude Code, branch `claude/agent-protocol`)
- Added `protocol.py`: immutable, validated `Message`/`Evidence` types, a role permission matrix, and a bounded thread-safe `MessageBus` with reply threads and per-sender/per-decision history.
- Deterministic guardrails: only Guardian may send VERDICT and only Ace EXECUTION; model-origin messages can never send either, and parsed payloads cannot claim deterministic origin. Non-idle messages need evidence; `confidence` needs calibration evidence; unknown fields, control characters and oversized text are rejected.
- Added `messages_from_journal`: turns genuine engine ledger records into a linked conversation (Newton analysis → Guardian verdict → Ace execution → Penny report; Sage exit proposals and idle notices). Every message cites the ledger record it came from; nothing is generated to fill silence.
- Architectural decision: the protocol is a pure module and is not yet wired into `engine.py`, `app.py` or the UI, keeping this change reviewable and clear of Codex's uncommitted `replay.py` edits. The existing free-text `events` stream is unchanged.
- Assumption: a decision record's `decision_id` equals its own `record_id` (current engine behavior); replies are omitted if the referenced message has been evicted from the bounded log.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 77 tests passed in 0.036s (61 prior + 16 new), including engine-generated journals and a 4-thread concurrent post test.
- Failures encountered: none.

### Message bus wired into the live app (Claude Code, branch `claude/agent-protocol`)
- `app.py`: the worker copies each cycle's journal before `save` clears it, then publishes messages; translation faults are logged and never block trading. On start, the bus is rebuilt from the latest 2,000 ledger records. New read-only `GET /api/messages` (sender/decision/limit filters, strict allowlisted parameters) and `GET /api/messages/thread`.
- `web/index.html`: Decision threads panel, desk click-to-filter, click-to-trace reply chains, verdict highlighting and evidence references. All dynamic text is set with `textContent`; polling every 5 s pauses while the tab is hidden.
- `Dockerfile`: copies `protocol.py` (required now that `app.py` imports it).
- Fixed pre-existing defect: `storage.py` used `with sqlite3.connect(...)`, which commits but never closes, opening an unclosed connection on every 2-second state poll. Added a `session()` context manager that commits/rolls back and always closes. Remaining ResourceWarnings in the test run come from older tests that call `connect()` directly.
- Limitation: the idle Sage notice and Penny equity report are emitted every cycle, so 500 retained messages cover about two hours of quiet 30-second cycles. `iter_ledger` still fetches all rows before the tail is taken; acceptable now, worth a bounded query as the ledger grows.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 83 tests passed (77 prior + 5 app message tests + 1 storage close test).
- End-to-end (2026-12-12): app served on a spare loopback port against a scratch DB with the live public WebSocket; 3 cycles produced 6 ledger-cited messages; thread, filter and 400-on-bad-sender endpoints and the UI panel verified.
- Container (2026-12-12): `docker build` passed; read-only, cap-dropped container with writable `/app/data` served messages with no errors; one `docker stats` sample: 28.65 MiB, 0.09% CPU. Image and container removed afterwards.
- Failures encountered: port 8080 was already in use by the owner's running instance (not touched), so verification used ports 18080/18081. A first container run without a writable `/app/data` failed with SQLite errors as expected for a read-only root; Compose mounts a volume there.

### Read-only research gateway (Claude Code, branch `claude/agent-protocol`)
- Added `research.py`: an opt-in (`PENNY_RESEARCH=1`) gateway over four fixed official RSS sources (Federal Reserve press, Coinbase Status, Ethereum Foundation blog, Bitcoin Core). Sources are code constants; nothing accepts a URL from agents, API callers or feed content.
- Transport: HTTPS only on pinned hosts, no redirects, no URL credentials, DNS answers must all be globally routable, and the socket connects to the vetted IP with TLS verified for the hostname (no DNS-rebinding window). 1 MiB/10 s caps and an RSS/Atom content-type allowlist.
- Parsing: DOCTYPE/ENTITY declarations rejected before ElementTree (billion-laughs and XXE tests), malformed XML rejected, 20 items per feed, 7-day window, timezone-aware publication time required. Undated, naive, future-dated, too-old, off-site/non-HTTPS links and empty titles are counted per source, never repaired.
- Prompt-injection defenses: markup, control and bidi/zero-width characters stripped; titles truncated to 160 characters; instruction-like patterns in title or description flag the item, which is counted and withheld. Accepted titles are quoted inside Oracle OBSERVATION messages marked "unverified relevance; not a trading signal", with `research` evidence (link, publication time, retrieval time). Oracle cannot send verdicts; `engine.py` does not import research (tested).
- Rate limits: one fetch per source per 15 minutes; failures back off 15 min, 30 min, 1 h, ... capped at 6 h; duplicates suppressed by link. `/api/research` exposes per-source health, request counts and drop counts.
- `protocol.py`: evidence reference limit raised from 120 to 300 characters to hold full article URLs.
- Architectural decision: SEC press releases were excluded because SEC fair-access policy asks automated clients to declare a contact email in the User-Agent; adding one would require the owner's explicit choice. BLS returned HTTP 403 to automated requests. Opt-in default keeps background egress at zero unless the operator enables it.
- Assumption: the injection pattern list is a tripwire, not a complete classifier. The structural defense is that research text never reaches decision code and no language model consumes it yet.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 103 tests passed (83 prior + 20 new).
- Live verification (2026-12-12): one poll via the pinned transport succeeded for all four sources: Fed 4/20 accepted (16 older than 7 days), Coinbase Status 5 accepted (1 future-dated scheduled maintenance dropped), Ethereum 2 accepted, Bitcoin Core 0 within 7 days; 11 Oracle messages produced.
- Container (2026-12-12): read-only, cap-dropped container with `PENNY_RESEARCH=1` reported all four sources healthy with one request each and 11 Oracle messages, no tracebacks; one `docker stats` sample: 32.62 MiB, 0.06% CPU. Image removed afterwards.
- Failures encountered: a test fixture containing a raw ESC byte was (correctly) rejected as malformed XML; control-character stripping is now tested on `clean_text` directly. Probe of `blog.ethereum.org/feed.xml` returned a 301; the allowlist uses the final `/en/feed.xml` URL because redirects are refused.

### Optional shared local model (Claude Code, branch `claude/agent-protocol`)
- Added `inference.py`: an Ollama-compatible `/api/chat` adapter behind one worker thread and one bounded queue (4), shared by all employees. Each persona keeps 6 recent notes. Limits: 120 output tokens, 60 s timeout, 64 KiB response cap, 20,000 tokens per rolling hour. Enabled only by `PENNY_MODEL_URL` + `PENNY_MODEL`.
- Endpoint safety: http(s) without credentials, path or query; every resolved address must be loopback or private (not link-local); redirects refused. Invalid configuration logs an error and disables the model rather than falling back.
- Authority boundary: the model sees only quoted message-bus text (no evidence, ledger or quotes) and must return exactly `{kind, summary}` matching a JSON schema (sent as Ollama `format`). Code attaches the reviewed message's evidence and reply link, then `Message.parse(origin="model")` validates it. VERDICT, EXECUTION, PROPOSAL, extra fields, confidence, oversized or multi-line text and non-JSON are rejected and counted. Model text never reaches `engine.py`.
- Scheduling: `ReviewScheduler` sends every Guardian APPROVE to Newton, and a REJECT to Sage only when the reason changes and at most once per 15 minutes. This matters because the live engine rejects every cycle once warmed up; reviewing each would keep a CPU model busy continuously.
- `/api/inference` reports submitted, dropped, budget-skipped, completed, rejected and failed counts, tokens in the last hour, and latency.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 117 tests passed (103 prior + 14 new).
- Live verification (2026-12-12): against the owner's local Ollama (`127.0.0.1:11434`, the only installed model, a 3.6B F16 Llama 3 variant), synthetic-quote engine threads (plumbing only, not market data) produced one APPROVE and one REJECT verdict. Both reviews returned schema-valid CHALLENGE messages, for example Newton: "No win probability provided, despite approved entry". Stats: 2 completed, 0 rejected, 580 tokens, last latency 37 s.
- Container (2026-12-12): image builds with `inference.py`; with no model configured `/api/inference` returns `{"enabled": false}` and no tracebacks.
- Limitation: Ollama on the host binds 127.0.0.1, which the default container cannot reach. A Compose model service is documented but not added, to keep the default install light. Model latency on CPU (37 s observed) means reviews lag decisions; they are commentary, not gates.
- Failures encountered: one scheduler test had a wrong timeline (it advanced past the interval before the "too soon" check); the test was corrected, not the code.

### Walk-forward validation and calibration (Claude Code, branch `claude/milestone-completion`)
- Added `validation.py`: chronological train/validation/test split, rolling and anchored walk-forward windows (strict time-ordering assertion against look-ahead), per-window fresh-$100 replay summarized with `metrics.summarize_ledger`, cross-window consistency with a Wilson interval and a seeded percentile bootstrap, and a calibration report (Brier, ECE, reliability bins with Wilson intervals, 30-sample minimum).
- Added replay outage integration tests: a valid signal during a partial outage is not traded and is recorded as `incomplete feed`; a total outage records `feed unavailable` per frame and entries resume after recovery.
- Coordination note: Codex's handoff listed walk-forward as its next item, but Codex has made no commits since the uncommitted benchmark work. The owner asked to finish the project, so this was implemented as a separate module that does not edit `replay.py`.
- Assumption: the current strategy has no fitted parameters, so the default `fit` returns nothing and walk-forward evaluates out-of-sample stability of a fixed rule. A pluggable `fit`/`evaluate` supports future parameterized strategies.
- Limitation: "multiple market regimes" needs real historical datasets that the operator must supply; none are bundled or synthesized.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 130 tests passed (117 prior + 13 new).
- Failures encountered: the Wilson lower bound at zero successes came out as Decimal 1E-28 instead of 0; extremes are now exact.

### Strategy competition, Guardian rules and promotion gate (Claude Code, branch `claude/milestone-completion`)
- Added `guardian.py`: pure deterministic entry checks in a fixed order (pause, incomplete feed, daily loss, drawdown, positions, daily entry cap, spread, minimum order) and a stop-loss exit rule. Strategies only request; Guardian sizes and approves. Exits are never blocked.
- Added `competition.py`: 8 sandboxes ($100 each) sharing one bounded mid-price history and the existing `execution.py` fill model. Strategies: cash, BTC buy-and-hold, BTC DCA, momentum, mean reversion, breakout, trend following, volatility squeeze. State is JSON with Decimal strings, persisted in the engine snapshot (curve sampled every 10 observations, 288 points), with incremental max-drawdown tracking so sampling cannot hide a trough. Per-strategy rejection counts make "no trade" visible.
- Promotion checklist: 30 exits, 2,880 observations, beats cash and BTC hold after fees, ≤15% drawdown, profit factor > 1, and a walk-forward bootstrap interval lower bound > 0 supplied from `validation.py`. Benchmarks are never eligible. Eligibility never changes the main portfolio. Architect cannot deploy, and switching the main strategy remains an owner-approved, reviewed code change.
- App: sandboxes step after the main engine each cycle using the engine's freshness rule (`fresh_quotes`); faults are logged without blocking trading. `/api/competition` provides the leaderboard and checklists. Architect posts a leaderboard REPORT every 120 cycles (~1 h) with calculation evidence and a small-sample caveat.
- Not implemented: statistical arbitrage (needs pair research and guaranteed cross-product alignment).
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 147 tests passed (130 prior + 17 new). Fixtures are synthetic and labeled; no strategy result is claimed.
- Failures encountered: one app test built quotes after taking `now`, so the engine correctly rejected them as future-dated; the test was reordered.

### Progression, achievements, emergency stop and new-company archive (Claude Code, branch `claude/milestone-completion`)
- Added `progression.py`: six levels keyed to peak equity (never lost) with unlock lists, and nine achievements computed only from ledger records and state. None reward trade count: they cover outage abstention, 1,000-cycle no-trade streaks, Guardian rejections, day-long drawdown ≤5%, capital preserved, beating BTC hold, uptime, and the first fully costed fill.
- `app.py`: the cycle body is now a testable `cycle()`. Progress persists in the snapshot. Penny announces milestones as REPORTs citing the cycle's equity ledger record, with "not a forecast" wording. `/api/progress` added.
- Emergency stop: `POST /api/halt` sets `halted`, which skips the engine step and all sandboxes (no simulated orders of any kind). Release needs `{"confirm":"RESUME"}`. `POST /api/new-company` needs `{"confirm":"NEW COMPANY"}` and moves the database (with WAL/SHM) into `data/archive/` rather than deleting it; the message bus is cleared. Bodies are capped at 256 bytes. The existing loopback Origin/Host check applies to all controls.
- Assumption: emergency stop also suspends exits. The operator asked for everything to stop; positions stay marked at last prices and their risk continues. This is shown in the status line and documented.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 157 tests passed (147 prior + 10 new).
- Failures encountered: none.

### Canvas pixel office (Claude Code, branch `claude/milestone-completion`)
- Replaced the CSS desk grid in `web/index.html` with a dependency-free 480×270 canvas office scaled with pixelated rendering. Eleven rooms: CEO, research lab, mathematics, server room, market intelligence, trading floor, conference room, risk office, engineering, strategy and break room. Eight procedurally drawn sprites walk, type, jump and show speech bubbles. Furniture is added at levels 2–4.
- Behavior comes only from message-bus events: IDLE sends an employee to the break room; CHALLENGE moves challenger and challenged to the conference room; VERDICT, EXECUTION and REPORT animate the desk with colored bubbles; model output shows violet bubbles; achievements make everyone celebrate. Messages present at page load set positions silently, with no replayed bubbles.
- Performance: frames are processed at most every 33 ms; `requestAnimationFrame` is not rescheduled while `document.hidden`, and all polling (state 2 s, messages 5 s, competition/progress 30 s) skips hidden tabs.
- Accessibility: reduced-motion teleports instead of walking; the canvas is focusable with arrow-key employee selection; a visually hidden live roster describes every employee's activity; messages are keyboard-activatable. All dynamic text uses `textContent` or canvas `fillText`.
- Added leaderboard, progress (level, next milestone, achievements), worst drawdown, emergency stop / release / new-company controls. Release and new company require typing the confirmation phrase, and the server re-checks it.
- Verification (2026-12-12): extracted script passed `node --check`. The app served on a spare loopback port against a scratch DB with the live public WebSocket; headless Chromium screenshots showed the office, inspector, live leaderboard (BTC hold $98.62 and DCA $99.86 after modeled entry costs, others $100 with no signals), progress badges and engine log, with no console errors and no server tracebacks.
- Limitation: walking is straight-line between rooms (no pathfinding). Headless Chromium advances few animation frames under virtual time, so motion was verified by partial displacement rather than a full walk. Manual check in a real browser is recommended.
- Failures encountered: a `pkill -f` cleanup pattern matched its own shell and aborted that command; it was rerun without it.

### Hardening, performance measurement and documentation set (Claude Code, branch `claude/milestone-completion`)
- Supply chain: Dockerfile base pinned to `python:3.12-slim@sha256:5b5fe805…` (registry index digest, 2026-12-12). CI actions pinned to commit SHAs (checkout v4.4.0, setup-python v5.6.0, upload-artifact v4.6.2, trivy-action 0.35.0), staying on the major versions CI already used. Dependabot covers actions and the Docker base. `persist-credentials: false` on checkout.
- CI now runs the tests, Bandit 1.8.6 (medium severity and confidence), the `tools/sbom.py` CycloneDX 1.5 SBOM (base image digest plus SHA-256 of every runtime file; zero third-party packages) as an artifact, a Docker build, and a Trivy HIGH/CRITICAL scan ignoring unfixed issues.
- `tests/test_repo_hygiene.py`: no private keys or tokens in tracked files; no authenticated Coinbase headers, brokerage URLs, `/orders`, HMAC, subprocess/eval/exec or Docker socket in runtime code; Compose stays loopback, read-only, cap-dropped and memory-limited; CI actions SHA-pinned; SBOM covers runtime files.
- Bandit could not be run locally: the session's permission system declined downloading and running it. Expected medium findings (B310 `urlopen` on fixed HTTPS hosts, B314 ElementTree after DOCTYPE/ENTITY rejection) carry justified `# nosec` annotations. **The first CI run of Bandit and Trivy has not been observed and may need tuning.**
- Measured resources (see docs/PERFORMANCE.md): ~3 minutes, 11 samples, live WebSocket and research enabled: 0.03–0.13% of one core steady state after a 51.6% startup sample; 33.7 MiB memory; ≈1.6 MB network in, mostly the first research downloads. Image 119.6 MB.
- Docs added: ARCHITECTURE, SECURITY-ARCHITECTURE (threat model), TRADING-STRATEGIES, QUANTITATIVE-RESEARCH, GAME-DESIGN, PERFORMANCE, TESTING, BACKLOG and five ADRs in `docs/decisions/`. The README no longer claims "v0.1 only" or CSS desks, and documents backup/restore.
- Test result (2026-12-12): `python3 -m unittest discover -s tests -v` — 162 tests passed (157 prior + 5 hygiene).

## 2026-12-12 — First CI run: Bandit findings fixed

- Pushed to GitHub. The first Bandit run on `claude/milestone-completion` failed with two High findings that the local suite could not see:
  - B613 (Trojan Source, CWE-838): the research sanitizer regex in `research.py` held literal zero-width and bidi control characters instead of escapes. The editor tooling had converted typed escapes into real characters. Rewritten as `\uXXXX` escapes; behaviour unchanged.
  - B324: `websocket_feed.py` uses SHA-1 for the RFC 6455 `Sec-WebSocket-Accept` check. The protocol requires it; it is not a security hash. Now passes `usedforsecurity=False`.
- New hygiene test rejects zero-width/bidi characters in tracked source and docs. Verified it flags the previous `research.py`.
- Test result (2026-12-12): `python3 -m unittest discover -s tests` — 163 tests passed.
- Second CI run: Bandit passed; Trivy failed on 9 HIGH, already-fixed Debian CVEs in the pinned `python:3.12-slim` image (glibc CVE-2026-136270, OpenSSL CVE-2026-107494/124709, zstd CVE-2026-124851). The newest upstream digest was still the pinned one (built 2026-11-24), so the Dockerfile now runs `apt-get upgrade` at build time. Verified locally: libc6 2.41-12+deb13u6, libssl3t64/openssl 3.5.10-1~deb13u1, libzstd1 1.5.7+dfsg-1+deb13u1; container still runs as uid 10001, read-only, and `/api/state`, `/api/competition`, `/api/progress` and `/api/research` returned 200 with no tracebacks. Trade-off: package versions now depend on build date; the base digest stays pinned.

## 2026-12-13 — Hardening pass (Claude Code, branch `claude/hardening-pass`)

- Python 3.13: Dependabot #1 (3.12 → 3.13 base image) failed Trivy on CVE-2025-47273 (setuptools) and CVE-2026-97687/97689 (urllib3), which come from pip's vendored packages, not from the app. The app is stdlib-only, so the image now uninstalls pip, setuptools and wheel; a hygiene test keeps that line in the Dockerfile. CI tests run on 3.13 to match the container. Local check on `python:3.13-slim@sha256:168d3a5d…`: 164 of 166 tests passed with `-W error::DeprecationWarning`; the 2 errors were the hygiene tests calling `git`, which that throwaway container lacks. The built image runs as uid 10001 with an empty site-packages; all six APIs returned 200 with no tracebacks. Image is 151.9 MB uncompressed.
- Ledger restart: `iter_ledger` streams rows in batches instead of `fetchall()`, and `tail=N` reads only the newest N rows through `ORDER BY sequence DESC LIMIT ?` (yielded oldest first). The app's bus rebuild uses `tail=2000`. On a synthetic 100,000-record ledger (labelled; not market data): full read + deque 1626 ms, tail 32 ms. `tail` must be a non-negative int; the first version accepted `True` (bool is an int subclass) and a new test caught it.
- Test connection leaks fixed: storage tests wrap direct `connect()` calls in `contextlib.closing`. `python3 -X dev -m unittest discover -s tests` reports 0 ResourceWarnings. An abandoned, half-read `iter_ledger` generator also closes its connection.
- Message window: the running app posted three messages per 30 s cycle (Newton analysis, Guardian REJECT, Penny equity report), measured on the live container: 102 retained messages = 34 cycles, mostly the same AVAX rejection and an unchanged $99.50 equity line. The 500-message window therefore held about 83 minutes. `MessageBus.post(message, coalesce=key)` now folds an exact repeat (same sender, kind and summary under a bounded key) into the newest copy, with `repeats` and `first_time`. When a REJECT folds, the old Newton analysis it replied to (same decision) goes too. Only Sage IDLE, unchanged Penny equity reports and per-coin Guardian REJECTs use keys. Approvals, fills, proposals, research, model output and milestones never fold. Messages with retained replies, or held for a model review, are never folded. `InferenceService.submit` holds the target before queueing (holding after enqueue raced with the worker) and `run_once` releases it. A drop on a full queue releases immediately.
- Tests: folding, per-coin interleaving, changed reason/equity not folded, approvals and milestones kept, replied and held messages kept, `clear()` reset, and 24 h of synthetic quiet cycles (2,880 × 5 coins) fitting in ≤ 13 lines with an earlier approval still retained. Both hold tests fail when `bus.hold` is disabled. Live check on this branch (real public WebSocket data, 5 s interval): 10 messages folded into 2 lines (`×5`), no tracebacks. The office log shows `×N since HH:MM:SS`, and repeats move employees without new speech bubbles.
- Disk-full behaviour, measured: a 2 MB tmpfs data volume filled to 100 %. Before: `/api/state` dropped the connection (HTTP 000, so the dashboard said only "offline"), the worker logged a full traceback every cycle, and `storage.connect` leaked its handle when `PRAGMA journal_mode=WAL` failed. The ledger was safe: no cycle committed during the outage, so no trade ran on unsaved state; after freeing space it resumed by itself and `PRAGMA integrity_check` returned `ok`. After the fix: storage errors return `503 {"error":"storage unavailable","storage":{…}}`, the worker logs one ERROR per outage and one WARNING on recovery, `connect` closes on failed setup, startup survives a failing `rebuild_bus`, `/api/state` reports `storage` health and no longer exposes the internal `_journal`, and the office status line says why the simulation paused. Re-measured live: 503 with reason, 0 tracebacks, automatic recovery logged as "storage recovered after 2 failed attempts". Tests: `tests/test_app_storage.py` (closed handle on failed setup, log-once health, 503 on three endpoints with an unopenable DB, healthy state).
- Office routing: walking used to be a straight line, so employees crossed walls, and `spot()` put break-room slots 4–7 outside the 120 px room (x+128). Every shared wall now has a doorway (18 doorways), and the old bottom gaps that opened onto the canvas edge are removed. Employees follow a breadth-first route on a 6 px grid that avoids walls, without cutting corners, shortened to the farthest visible waypoint. With reduced motion they still teleport. `spot()` wraps by room width. `tests/test_office_paths.py` runs the pure `<office-paths>` block in Node: all 704 desk→room-slot routes exist, none crosses a wall, every slot stays inside its room, same-room moves are direct, and the 704 routes take 216 ms in total. The first version sampled line of sight every 2 px and clipped 94 wall corners out of 2,821 segments; it now samples every 1 px. Headless Chromium screenshot: doorways render, an employee was mid-route, no console errors. A real visible-browser check was not possible because the Chrome extension was not connected.
- Dependabot: PRs #2–#5 (action bumps) passed CI. Merging them through `gh pr merge` was declined by the session's permission system, so they are left for the owner. #1 is superseded by the Python 3.13 change above.

- Cleanup (2026-12-13, owner-approved): after #1–#6 merged, deleted the merged local and remote feature branches and the `penny-protocol-claude` worktree. Each was confirmed an ancestor of `main` first. Also removed stale local images (`penny:313`, `penny-protocol:test`, `python:3.12-slim`) and `__pycache__`. The `penny-protocol_ledger` volume was kept.

## 2026-12-13 — NES-style office (Claude Code, branch `claude/nes-office`)

- Owner feedback: employee names and room labels were hard to read and "too blocky". Two causes. First, text was drawn with the browser's 6–7 px monospace font, then upscaled. Second, the 480×270 canvas was stretched by a fractional factor (≈1.67× in the old two-column layout), so logical pixels were 1 or 2 device pixels wide, unevenly.
- Rendering:
  - The canvas is now sized to a whole-number device-pixel scale (`floor(available × devicePixelRatio / 480)`), and the office takes the full page width (the inspector moved below it), so 1080p gets 2× and HiDPI gets 3–4×.
  - Frames are drawn at 1× into a buffer and scaled once with nearest-neighbour sampling.
  - The canvas uses `box-sizing: content-box`, because the global border-box rule would otherwise shrink the drawing area by the border width and bring back fractional scaling.
- Art:
  - Colours come only from the NES hardware palette.
  - An original 5×7 bitmap font (generated from a hex table by a script, then previewed as ASCII before use).
  - 16×22 outlined sprites with two walk frames, and tiled floors with wall bands.
  - Doorways for top walls moved to the right end, so they no longer split room names such as "RISK OFF|ICE".
  - Employees sit behind their desks, with depth sorting.
  - NES dialog boxes, a selection cursor, hover highlighting, and an emergency-stop banner.
- Name plates never overlap: in the crowded break room, colliding plates shrink to an initial. The first render showed the break room's second row and its plates cut off at the canvas edge. `spot()` rows moved to y+16/y+46, and `tests/test_office_paths.py` now also requires sprite plus plate to fit below the wall band and inside the room.
- Performance: headless Chromium, software rendering, 300 frames (an upper bound).
  - 2×: 1.0–1.2 ms without bubbles, 1.3–1.6 ms with 8 bubbles.
  - 4×: 3.1 ms without bubbles, 3.4–4.3 ms with 8 bubbles.
  - Per-glyph drawing first cost 4.4 ms (2×) and 7.7 ms (4×) with 8 bubbles; caching each text line as one image fixed that.
  - The frame rate drops to ~8 FPS when nobody is moving.
  - A first text-cache helper was named `line`, which silently replaced the page's existing `line()` log helper. The benchmark broke, which exposed it, and it was renamed.
- Verified by screenshots at device pixel ratios 1 and 2, plus a scripted preview with a crowded break room, two speech bubbles, a selected employee and the emergency-stop banner. No console errors. Not checked in a visible browser session.

## 2026-12-13 — Staff meetings and role audit (Claude Code, branch `claude/staff-meeting`)

- Owner request: Penny holds a meeting so every employee states their role and needs, and anything needed gets done; Penny must know about hiring needs. Audit of the live container before building, from 27 retained messages: Newton 13, Guardian 13, Penny 1. Findings:
  - **Scout:** never posted a message; it only wrote engine-log lines, so its job was invisible.
  - **Oracle:** idle, because research is off by default (`PENNY_RESEARCH=0`).
  - **Engine log:** credited "No fresh market data" to Oracle, though market data is Scout's job. Fixed.
  - **Model reviewers:** off (no `PENNY_MODEL_URL`).
- Added `meeting.py`:
  - Each employee's job, live status and needs, computed from state and health (feed freshness, research, model queue, storage, emergency stop or pause, Guardian's limits, sandbox leader and promotion eligibility).
  - `DUTIES` maps the brief's duties to runtime employees; a duty with no owner is reported as a staffing gap. Today's gap: continuous adversarial testing of our own defences, which only CI tests cover.
  - Meetings are one reply thread: Penny's call, 7 reports, Penny's close.
  - Every role may now send `REPORT`. Models still can't, and `VERDICT`/`EXECUTION` remain deterministic-only.
- App:
  - Meetings run once per UTC day (`last_meeting_day` in state) and on `POST /api/staff-meeting`, which is loopback-only (cross-origin returned 403 in a live check).
  - Scout posts an `OBSERVATION` only when the feed source or freshness changes.
- Office:
  - Everyone walks to the conference room and speaks in turn (4.5 s each) in wider 5-line bubbles: status and need only (`data.say`); the full report stays in the log.
  - Everyone returns to their desk about 45 s later.
  - Bubbles without a delay now show immediately. Gating them on the frame timestamp hid them when that timestamp predated the speech.
- Live check (real public data): the startup daily meeting produced 9 messages with 2 open items (Oracle needs the owner to enable research; Newton needs a calibrated probability model, which is backlog) and the staffing gap. Scout reported REST fallback, then the WebSocket. 0 tracebacks.
- Office movement was checked with a simulated clock: all 8 in the conference room by 15 s, all heading back by 52 s. Headless Chromium runs too few animation frames to show the walk itself.
- Tests: `tests/test_meeting.py` (roll call, needs from real problems, thread structure, no folding, daily schedule, Scout on change only, endpoint).

## 2026-12-13 — Hired Hex, the red team (Claude Code, branch `claude/red-team`)

- Owner chose to hire the "hacker", scoped as a security tester for our own office. It has no network, shell or file access, and no permission beyond `REPORT`/`CHALLENGE`/`IDLE`.
- `redteam.py` has 10 core probes; `app.py` adds 2 (control-request origin, API parameters). `allowed_origin()` was factored out of the POST handler so it can be probed.
- **First sweep: 8 of 10 held. Two real defence-in-depth findings.**
  - **Guardian** (`guardian.entry_check`) approved crossed and negative-price quotes, and crashed on zero, NaN and non-numeric prices: `ask/bid - 1` is negative for a crossed book and divides by zero for a zero bid.
  - **Engine** (`engine.step`) paper-bought on a crossed book (bid 102 / ask 101, 1.5 % mid rise) and crashed on zero, NaN and non-numeric prices.
  - Neither was reachable from live data: both feed parsers validate through `engine.quote()`. The inner layers simply trusted them.
  - Fix: `guardian.quote_problem()` (never raises). Guardian rejects with "invalid quote: …", and the engine treats such quotes as missing. The strategy sandboxes use the same Guardian check. Sweep after the fix: 12 of 12.
- Probe bugs found while building:
  - The engine probe's control run didn't trade: the engine picks the highest-momentum coin, and all coins rose equally. Now only the target coin moves, and a failed control marks the probe invalid instead of passing.
  - The first crossed quote had too little momentum to test anything.
- Hiring Hex closed the last staffing gap, which exposed a bug: with no gaps, the meeting crashed on an empty `staffing_gaps` message field. It now says "none", and is tested.
- Tests (`tests/test_redteam.py`):
  - every probe holds today;
  - each probe fails against a planted weakness (12 mocks);
  - the sweep runs with sockets and DNS forbidden;
  - a crashing probe counts as a failure;
  - repeated clean sweeps fold;
  - failures challenge the right employee;
  - Hex cannot send VERDICT, EXECUTION, PROPOSAL, ANALYSIS or OBSERVATION;
  - `quote_problem()` reasons.
- Office: Hex sits in the server room (two racks instead of four). The conference table moved right and room spots use 22 px spacing, so all 9 staff fit (routing test: 891 routes).
- Live check: startup sweep 12 of 12, `/api/redteam` served, a 10-message meeting with "Staffing: every duty is covered", 0 tracebacks.

## 2026-12-13 — Daily company report for Obsidian (Claude Code, branch `claude/daily-report`)

- **Why:** the owner asked who documents the employees' findings. Until now the message board lived only in memory and vanished on restart.
- **What:** `reports.py` builds one Markdown note per UTC day from:
  - the ledger, covering the last 24 hours of decisions, fills, fees, realized P/L, equity range and the top reasons to stand aside;
  - the live state;
  - the sandbox leaderboard and promotion checks;
  - Hex's last sweep;
  - the staff-meeting minutes;
  - up to 3 distinct recent findings per employee.

  The note is written atomically after the daily meeting, and served at `/api/reports[/<date>]` with a strict date regex. `POST /api/daily-report` rewrites it on demand. `scripts/pull-reports.sh` copies the notes into `docs/reports/` for Obsidian (the folder is git-ignored).
- **Safety:**
  - Message text is untrusted (it can include research headlines). `_cell()` strips pipes, newlines, brackets, backticks and angle brackets, so a headline cannot add Obsidian links or embeds, Markdown links or HTML to a note. This is tested.
  - Missing data is stated as missing, never filled in.
- **Bug found while testing:** `bus.thread()` walks the reply chain upwards, so it returned only Penny's call. Minutes are now collected by meeting ID.
- **Ledger observation (read-only, real company):** in the first ~5 hours (00:00–05:00 CST), all 566 entry decisions abstained: 561 for "signal or spread filter" and 5 for "incomplete feed". That reason does not say which check failed; recording momentum-versus-spread separately would make the reports more useful (backlog).
- **Tests:** `tests/test_reports.py` (7). Live container: a note was written at start-up and served, path traversal returned 404, 0 tracebacks.

## 2026-12-13 — Office redesign: central conference room, locked server corridor, idle hobbies (Claude Code, branch `claude/office-redesign`)

- **Owner request:**
  - a central conference room reachable without going through other rooms;
  - a server room behind a long hallway and a locked door;
  - a fun break room with games;
  - richer rooms;
  - employees who show they are idle by doing something in their own room;
  - everyone happy.
- **Routing:**
  - Hall areas (`HALLS`) join each other. Doors exist only between a room and a hall.
  - There are two walk grids, public and badge. The locked door is open only in the badge grid, and `findPath(p, q, key)` picks one.
  - **Bug the new test caught:** the conference room has three doors, so the first version routed CEO to Risk straight through it. Routes are now limited to halls plus their own start and goal rooms (`ZONE` per cell).
  - **Mutation check:** unlocking the door fails `test_server_room_is_locked_to_badge_holders`.
- **Idle and mood rules:**
  - Idle is derived from real message times. Replayed history uses each message's own timestamp, so a page load does not show stale work as current.
  - Mood comes only from staff-meeting reports ("Need: nothing" or not).
- **Tests:** routing tests now cover 1,089 routes and check:
  - no wall crossings and no passing through other rooms;
  - everyone except badge holders locked out;
  - hobby and game spots inside their rooms and reachable.

  Full suite OK.
- **Checks:** staged headless screenshots (working, idle, game break), plus a live container. Real meeting needs showed **!** on Oracle and Newton. No page errors, 0 server tracebacks. A real-browser check is still left to the owner.

## 2026-12-14 — Penny News Network billboard (Claude Code, branch `claude/news-billboard`)

- **Owner request:** a live billboard in the game with "breaking news" labels that shows the daily summary.
- **Design:** `news.py` builds headlines from the same sources as the daily report (ledger, message board, Hex's sweep, sandboxes) and reuses its helpers and sanitizing. `GET /api/news` caches for 30 s because each build reads up to 20,000 recent ledger records.
- **Labels:** BREAKING covers only the last hour (fills, failed probes, trading stops), capped at 5. The paper-only notice is always the last item.
- **Decision found while checking live data:** counting coalesced repeats made Penny the "busiest" employee (3,478 copies of her per-cycle equity line). Staff activity now counts distinct messages, so routine heartbeats do not look like work.
- **Live data check (copy of the container ledger, 2026-12-14 ~11:50 UTC):** 2,849 decisions in 24 h, 3 buys and 3 sells, 3 closed paper trades all lost (realized $-0.27, fees $0.26); Oracle quietest with 1 distinct message (research is switched off).
- **Tests:** `tests/test_news.py` (10 tests): breaking window and cap, summary figures, unmet needs only, distinct-message activity, missing data, markup stripping, ledger-backed endpoint, cache. Full suite: 225 tests OK.
- **Checks:** headless Chromium screenshot against a static copy of the live data: billboard renders above the office, rotates and shows the crawl. A real-browser check is left to the owner.


## 2026-12-14 — Owner enabled Oracle's research (Claude Code, branch `claude/enable-research`)

- **Owner decision:** turn on `PENNY_RESEARCH` in `compose.yaml` so Oracle reads the fixed official RSS allowlist (Federal Reserve, Coinbase Status, Ethereum Foundation, Bitcoin Core).
- **What it does not do:** research stays context only. It becomes Oracle messages and never reaches the engine or the risk gate, so it cannot cause or prevent a trade and is not expected to change P/L.
- **Context:** the 3 closed paper trades on 2026-12-14 lost $0.27 in total, of which $0.26 was fees. At a 0.6% fee per side plus 0.1% slippage, a round trip needs roughly a 1.4% move just to break even.
- **Tests:** full suite OK (no code change).


## 2026-12-16 — Cross-platform Docker onboarding and README screenshots

- Windows launcher (`install.cmd`, `install.ps1`) uses winget when Docker Desktop is missing; Mac/Linux launcher (`install.sh`) uses the official Mac DMG or compatible distro packages. All launch through the existing Compose configuration, preserve the named ledger volume, and check the local API.
- No changes to the trading engine, container hardening, or research settings. Docker Desktop terms, Windows virtualization/WSL 2 prompts, restart and troubleshooting instructions are documented.
- Corrected the README research default to match the owner's current Compose setting.
- Added a main-only GitHub Actions screenshot job and development-only capture helper. It uses a fresh temporary ledger, no model or RSS research, and writes actual UI screenshots to docs/screenshots; no fabricated quotes or returns.
- Tests: `bash -n install.sh` and `python -m py_compile tools/capture-screenshots.py` passed. Existing test suite: Ran 225 tests in 1.976s, OK. Native Windows/macOS and Docker smoke tests were not available in this environment. Local Chromium binary is unavailable; screenshot capture and publication await the GitHub Actions job. The live Coinbase feed was unavailable here.

- Follow-up: installer smoke test with a mocked Docker CLI confirmed `compose up --build -d` is invoked on an already-installed engine. The first screenshot job failed because Playwright 1.55.0 does not support the current Ubuntu 26.04 runner; pinned the workflow to Ubuntu 24.04 and reran. GitHub Actions screenshot job #2 and paper engine CI run #55 both succeeded; verified both PNGs are present in `docs/screenshots/` and visually inspected them. The capture showed an actual fresh paper company with public REST fallback market data. Windows/macOS installation remains untested on physical systems.
## 2026-12-30 — Dust positions froze trading for six days (Claude Code, branch `claude/dust-writeoff`)

- **Owner report:** no visible progress during a week away; return -7.56%.
- **Live finding (container state, 2026-12-30 ~21:10 UTC):** equity $92.44, all of it cash, yet every cycle since 2026-12-24 15:53 UTC was rejected with `position limit`. Three dust positions held all 3 slots: AVAX 0.00007031 (cost $0.00041), ETH 2E-8 ($0.000028), SOL 1.2E-7 ($0.0000074).
- **Root cause:** `buy_fill` compared the *budget* with the product minimum, not the filled value. When top-of-book ask size was tiny, it filled a fraction of a cent. `sell_fill` correctly checks the filled value, so these positions could never be sold, and the 60-cycle time exit retried forever.
- **Fix:** `buy_fill` also rejects when the gross fill is below `min_notional`. The engine writes off any position whose whole value at the bid is below the minimum, recording a `WRITE_OFF` decision with quantity and cost. Cash is unchanged (conservative: the value is treated as zero). Guardian posts the write-off as a message.
- **Not the cause of the loss:** the -$7.56 came from 61 closed round trips (2 winners) before the freeze. The sandbox leaderboard shows the same picture: cash $100.00, DCA $98.38, BTC hold $97.45, and every active strategy $89.88–$92.19, having paid $6.93–$8.90 in modeled fees. At ~1.4% round-trip cost, none of the short-horizon signals cleared costs over this period. No edge is claimed or implied.
- **Tests:** `test_thin_depth_buy_below_minimum_is_rejected_not_dust`, `test_dust_remainders_are_written_off_and_free_position_slots`, `test_thin_book_entry_does_not_open_dust_position`. All 3 fail on the previous code; full suite 228 tests OK.
- **Not done:** the running container still has the old code until the owner rebuilds it.

## 2026-12-30 — Slow trend rule for the 2027 company (Claude Code, branch `claude/dust-writeoff`)

- **Owner request:** improve the strategy, then restart the company for a final run starting at the new year. Owner decisions (2026-12-30): slow trend rule, 10% per position, dry run now and a reset at local midnight on 2027-01-01.
- **Study:** see [decision 0006](decisions/0006-slow-trend-rule.md). Two years of public hourly candles. The candidate families were fixed first, one was chosen on 2025, and the 2026 holdout was run once. Slower rules lost much less to costs in both years. The chosen rule at 10% returned +5.9% in 2025 and −7.7% in 2026, against BTC hold at +3.2% and −46.2%. **It lost money in the holdout year and does not beat cash.** No edge is claimed.
- **Assumption:** candles have no bid/ask, so the study assumes a 0.05% half-spread on top of the 0.6% fee and 0.1% slippage. The live engine uses real quoted spreads.
- **Engine:** daily check on hourly bars (28-day return > 0 and above the 50-day average, top 3). Holdings that still qualify are kept. −15% net emergency stop on any cycle. Entries now go through `guardian.entry_check`, the same gate the red-team probes test. The drawdown halt latches (`risk_review`, paused) until the owner resumes; resume resets the peak. Before this, an all-cash wallet 10% below peak could never trade again. Dust write-off runs before the daily check.
- **History:** `candles.py` seeds hourly closes from the public Coinbase Exchange candles endpoint at startup (fixed host, validated, provenance in `bar_sources`). Live mids win over seeded closes. Missing hours are never interpolated: below 90% coverage of the 50-day window, or no bar in the last 3 h, the coin is not traded, and a held coin is never sold for missing history.
- **Failures found while checking:**
  1. The first engine version sold any holding that fell out of the top 3 even when it still qualified, which the study never did. An hourly parity run of the real engine over the holdout made 56 round trips vs the study's 41. After the fix: 41 round trips, −7.1% (halts off). With real limits: −8.2%, stopping at the latched drawdown halt.
  2. Dust positions counted as "still qualifying" before they were written off.
  3. A new-company state could have read "no coin passes" during a partial feed; it now says the daily check is waiting for a complete feed.
- **Live check (2026-12-30 ~22:00 UTC):** all 5 products seeded (1,246–1,247 bars). No coin qualifies: 28-day returns −5.1% to −17.2%, all below their 50-day averages. The new company starts in cash.
- **Snapshot size:** ~390 KB with full history (single overwritten row, not appended).
- **Tests:** 249 OK. New: engine trend tests, `tests/test_candles.py`, `tests/test_trend_backtest.py`, drawdown-resume and meeting tests. Tests that assumed the old 12-sample rule now seed an in-memory rising history (`redteam.rising_bars`, labeled synthetic).
- **Follow-up fixes before deploying:**
  - History reload is now decided from the company's state (`needs_history`), not per process, so **New company** and long outages reload it. It retries every 5 min.
  - A daily check that ran before history arrived is retried hourly (`signal_incomplete`), instead of leaving the day with no targets.
  - 251 tests OK.

## 2027-01-01 — Release rehearsal (Claude Code, branch `claude/release-rehearsal`)

- **Scope:** release candidate `main` @ `03b14d7` (includes the Dependabot bump to `python:3.15-slim`). Independent QA, security and review agents; evidence and the full report are in `release-evidence/` and `RELEASE_READINESS.md`. The owner's running container on port 8080 and its ledger volume were not touched; all testing used port 18080 (and 18081/18090 briefly) with throwaway volumes.
- **Baseline:** 252 tests OK on host Python 3.14.10. Inside the shipped 3.15.3 image: 244 OK, 6 skipped (no `node`), 2 errors only because the runtime image has no `git` (hygiene tests). CI on `main` green; Trivy 0 HIGH/CRITICAL on debian 13.8.
- **Failures found:**
  1. CI tested Python 3.13 while the image ships 3.15 (the Dependabot bump only touched the Dockerfile).
  2. Bandit 1.8.6 cannot parse any file on Python ≥ 3.14 yet exits 0, so moving CI to 3.15 alone would have silently disabled SAST. Verified in the pinned 3.15 image; 1.9.4 scans all files and still catches a medium canary.
  3. `/api/state` was ~270 KB, 255 KB of it the hourly bar history the UI never reads, polled every 2 s.
  4. Live public feed: the old code dropped 17 of 36 `ticker_batch` updates in 45 s because heartbeats advanced the shared sequence; the fixed code dropped 0 of 36 in the same window.
  5. Controls 403 on any host port but 8080; same-second New company overwrote an archive; 1 s host clock lag blocked all trading; absurd finite prices overflowed Decimal and aborted the cycle; Unicode digits (`²`) crashed handlers; stalled POST bodies held threads forever, and a socket timeout was misreported as a storage failure; the page could be framed; the model adapter honoured `http_proxy`.
- **Assumptions:** 5 s future tolerance for quote timestamps (the parser already used −5 s); plausible price/size range 1e-12 to 1e12; a 30 s per-request socket timeout is ample for a loopback dashboard.
- **Tests:** 22 new regression tests (`tests/test_rehearsal_defects.py`, plus one each in `test_app_storage.py` and `test_repo_hygiene.py`), all failing before the fix. After: **274 tests OK** on host 3.14.10; in the 3.15 image 266 OK with the same 6 skipped / 2 env-only errors. End-to-end script against the rebuilt container: 29/29.
- **Not done / left for the owner:** see "Remaining limitations" and "Decisions requiring human approval" in `RELEASE_READINESS.md` (notably SEC-1, the one-click drawdown release, and SEC-3, unauthenticated GET reads via DNS rebinding).

## 2027-01-01 — Bug-fix sweep after the rehearsal (Claude Code, branch `claude/bugfix-sweep`)

- **Owner request:** merge the rehearsal to `main` (done as PR #16; live container rebuilt after a verified backup) and fix the remaining bugs.
- **Method:** three engineer agents in separate worktrees (engine; HTTP/UI; inputs/storage/hygiene), each fix test-first, with before/after evidence in `release-evidence/followup/`. One merge conflict (`app.py` `cycle()`) resolved by keeping the valuation-only `engine.mark()`. A separate reviewer challenged the combined diff: no REJECT, no regressions (`release-evidence/followup/independent-review-sweep.md`).
- **Fixed:** QA-2, QA-4, QA-10–QA-16, QA-18, QA-19, SEC-1, SEC-3, SEC-7, SEC-10 (partly), SEC-12–SEC-15, SEC-18–SEC-20, sandbox drawdown reason, and a review finding: a disk error while moving reports during New company left the new company unhalted (halt is now re-applied straight after the ledger rename).
- **Assumptions:** the four research feeds are UTF-8 (checked live: all parse, one with a BOM); `REVIEWED` as the phrase for resuming after a latched drawdown halt; 1 MiB cap on public REST responses.
- **Migration:** ledger schema v1 → v2 adds a trigger that blocks `INSERT OR REPLACE`. Tested on a copy of the owner's 10,321-row ledger: row hash identical before/after, save and reload work, UPDATE and REPLACE rejected. **Rollback to an older build needs a step** (see `RELEASE_READINESS.md`, Rollback): the old code refuses schema 2.
- **Tests:** 356 OK on host Python 3.14.10 (plus the disk-error test: 357). In the 3.15 image 342 OK, 12 skipped (no `node`), 2 errors (no `git`). E2E against the rebuilt container 34/34. My first E2E payload bound (40 KB) was wrong: the 720-point equity curve legitimately reaches ~46 KB; bound corrected to 80 KB.
- **Not done:** SEC-10 items 2, 4 and 7 (URL/host allowlist scan, request-method scan, Bearer/JWT ban) and string-splitting evasions of the hygiene test; the compose port check pins `127.0.0.1:8080:8080`, so a user following the remap instructions will see that hygiene test fail locally; Playwright on Python 3.15 in `screenshots.yml` is unproven until its first run; sandboxes are not re-valued during a halt; the drawdown-latch event says "exits continue" even during a stop.

## 2027-01-01 — Hi-bit office redesign (Claude Code, branch `claude/modern-office`)

- **Owner request:** replace the "too old school NES" look with a more modern video-game look for the office and the agents, without using much CPU or RAM. The owner chose hi-bit pixel art (decision 0007).
- **Change:** only the renderer block of `web/index.html` changed, plus the canvas size and CSS:
  - a 960×540 buffer over the unchanged 480×270 layout;
  - new palette and shading, textured floors, windows, cached furniture shadows and lighting;
  - new 32×44 employee sprites with faces, blinking, role accessories, a 6-frame walk and breathing;
  - rounded plates, bubbles and stop banner.

  Routing, hit testing and the `<office-paths>` and `<ui-logic>` blocks are untouched.
- **Failures found while building:** the first build's window panes overlapped the room names ("RESEARCH LAB"); they are now narrower and set further right. Synthetic frame timing rose from 0.9 ms to 3.2 ms. Measuring per-part cost showed the rasterization happens at the blit, so animated props are now composed into a base image at most 8 times a second.
- **Measured:** see `docs/PERFORMANCE.md`: renderer busy time +1.2 points idle and +1.0 walking; JS heap 2.5–3.2 MB, up from 2.3 MB. Screenshots: `docs/screenshots/redesign/before-nes.png` and `after-hibit.png`. No console errors in headless Chromium.
- **Tests:** `tests/test_hibit_renderer.py` adds 6 tests. 4 of them (3 failures and 1 error) failed against the old page; the other 2 already held there. **363 tests OK** on host Python 3.14.10.
- **Not done:** no check yet in a visible, GPU-composited browser or on a HiDPI screen. The screen-reader text is unchanged apart from the canvas label.
- **Independent review** (approve with nits) found 2 must-fix items, both now fixed:
  - A: `fit()` stepped in 960 device pixels, so at 150% and 250% scaling the office was a third smaller than before. It is back to 480-px steps. A new Node test checks every pixel ratio against the old sizes; it failed at DPR 1.5, 2.5, 3 and for a 700 px window before the fix.
  - B: PERFORMANCE.md listed the new figures under "Not measured yet" and left out about 5–6 MB of canvas memory.

  Also fixed: blinking now stops with reduced motion; design-doc wording on outlines and walk poses. A CodeQL alert (`py/bad-tag-filter`) on the new test's `<script>` regex was fixed by slicing instead. **364 tests OK.**
