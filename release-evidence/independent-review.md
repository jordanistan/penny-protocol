# Independent review of feb8432 (release-rehearsal fixes on 03b14d7)

Reviewer: independent agent (did not write the fixes). Date: 2027-01-01.
Method:
- Read `git diff 03b14d7 feb8432`.
- Old-code check: made a worktree at 03b14d7 and copied in the feb8432 versions of `tests/test_rehearsal_defects.py`, `tests/test_app_storage.py` and `tests/test_repo_hygiene.py`. Ran them there: 33 tests, **13 failures and 5 errors**. Every new test failed or errored on the old code, except the parts noted under QA-1.
- New-code check: full suite on feb8432 in the main tree (host Python 3.14.10): `Ran 274 tests in 12.824s OK`.
- Mutations: made 22 one-line reverts or weakenings in a feb8432 scratch worktree and ran the full suite after each. 20 were caught by a failing test and 2 were not ("survived").
- Adversarial scripts: extra inputs beyond the tests, run against the scratch worktrees.
- Live checks: run against the rehearsal instance at 127.0.0.1:18080 (`PENNY_PUBLIC_PORT=18080`). Port 8080 and the owner's container were not touched.

Scratch worktrees were removed afterwards. I did not modify the main working tree apart from writing this file. Note: `docs/DEVLOG.md` shows as modified in the main tree. I did not change it; it was probably edited by the fixing engineer.

## Verdicts

| Fix | Verdict | Fails before? | Passes after? | Mutation and adversarial attempts | Issues found |
|---|---|---|---|---|---|
| PERF-1 `/api/state` drops `bars` | APPROVE | Yes (`test_state_omits_hourly_bars…` FAIL) | Yes | Removed `s.pop('bars')`: caught. `web/index.html`, `install.sh` and `tools/capture-screenshots.py` do not read `bars`. Live: `/api/state` has no `bars` key and is 32.8 KB. | None. The test also checks that bars are still saved. |
| REL-1 / SEC-8 CI Python 3.15, bandit 1.9.4, fail-closed guard | APPROVE WITH NOTES | Yes (hygiene version test and SastGate test FAIL) | Yes | Reverting `python-version` to 3.13: caught. **Commenting out the guard line survived**: `SastGateTests` only checks that the string `["errors"]` appears in ci.yml. The guard itself is sound. Without pipefail, empty or garbage bandit output makes `json.load` fail, so the step exits non-zero. Evidence file 23 shows the guard exits 1 on bandit 1.8.6 and 0 on 1.9.4. | (1) The test passes for the wrong reason (it is a substring match). (2) `.github/workflows/screenshots.yml` still pins `python-version: '3.13'`, and the hygiene test only reads the first match, in ci.yml. |
| QA-1 `PENNY_PUBLIC_PORT`, `allowed_origin`, `probe_control_origin` | APPROVE WITH NOTES | Yes (3 ERRORs: attributes missing on the old code) | Yes | `allowed_origin` still requires a loopback Host on the configured port **and** `Origin == http://{Host}`. CSRF and DNS-rebinding protection are not weakened. Removing the Origin comparison is caught by the unit tests. Removing the `str(int(v))==v` round-trip survived; the effect is harmless, because a value like `08080` just fails closed. Live at 18080: own origin → 400 (confirmation checked, so the origin was accepted). `localhost:18080` origin with a `127.0.0.1` host → 403. 8080 origins, `evil.example`, `null`, no origin, and a rebinding Host `evil.example:18080` → all 403. | **The runtime red-team probe is vacuous when PUBLIC_PORT≠8080.** Three of its five attacks still hard-code Host `localhost:8080`, so they are refused because of the port, not because of the Origin check. Repro: with `PENNY_PUBLIC_PORT=18080`, replace `allowed_origin` with a host-only check (no Origin check at all). `probe_control_origin()` still returns `(True, 'refused all 5 forged control requests')`; at 8080 the same mutation returns `(False, …)`. The protection itself is intact; only the self-test loses its power on remapped ports. Fix: build the attack hosts from `PUBLIC_PORT`. |
| QA-3 archive name uniqueness | APPROVE WITH NOTES | Yes (FAIL) | Yes | Removing the loop: caught. Three resets in the same second give `…Z`, `…Z-2` and `…Z-3`, with all ledgers kept. The code runs under `LOCK`, so there is no request race. | (1) `archive.glob()` is passed the raw `db.stem`. A `PENNY_DB` name with glob metacharacters, e.g. `penny[1].sqlite3`, never matches itself, so 3 same-second resets leave **1** archive, because `rename` overwrites. The default name is unaffected, but use `glob.escape` or `exists()`. (2) `…Z-2` sorts before `…Z`, so lexical order is not chronological order. |
| QA-5 `CLOCK_SKEW_SECONDS` in `engine.step` and `competition.fresh_quotes` | APPROVE | Yes (2 FAIL) | Yes | Reverting either site: caught. Setting skew to 60: caught by the red-team and far-future tests. Harm analysis: the upper bound (`max_quote_age`) is unchanged, so a stale quote is not treated as fresh. The worst case is a quote that stays usable 5 s longer in wall time (95 s instead of 90 s), and only when it is stamped in the future. Bars are bucketed by `now`, not by the quote time. Replay groups frames by exact timestamp and calls `step` at `frame.time`, so quote age is always 0 and there is no look-ahead across frames. The feed parser already allowed −5 s, so behaviour is now consistent. | None blocking. |
| QA-6 sequences keyed by (kind, product) | APPROVE WITH NOTES | Yes (`test_batched_ticker_behind_heartbeat_is_kept` FAIL) | Yes | Reverting the key: caught. Changing `<=` to `<` (duplicates allowed): caught. A duplicate or older ticker is still rejected against the last ticker. A far-ahead heartbeat can no longer block tickers, which also removes a DoS. The ticker `time` is still freshness-checked by `quote()`. | `sequence_gaps` is still mostly noise. With `ticker_batch`, ticker sequences naturally skip numbers, so nearly every ticker counts as a gap. QA-6 asked for gaps to be "reported only where meaningful". The counter is display-only (`health()`), so this does no harm, but it should not be used for decisions. |
| QA-7 PRICE_FLOOR / PRICE_CEILING in `engine.quote` | **REJECT** (incomplete) | Yes (FAIL) | Yes | Removing the range, removing the floor, or removing the rule ceiling: each caught. Legitimate values still parse: prices of about 1e-5 to 1e5, BTC `base_increment` 1e-8, `quote_increment` 0.01, `min_market_funds` 1, sizes up to 1e12. Tiny `bid_size`, `ask_size` or `min_notional` (1e-999999999) run through `step` without error. | **`base_increment` and `quote_increment` have a ceiling but no floor. A tiny value passes `marketdata.parse_product` and still raises `decimal.Overflow` inside `step`**, which loses the whole cycle including emergency exits. That is exactly the QA-7 failure mode, and the fix touched these very fields. Repro below. |
| QA-8 / SEC-5 `ascii_int` | APPROVE WITH NOTES | Yes (2 ERROR, 1 FAIL) | Yes | Reverting each of the 3 sites (messages limit, Content-Length, research): each caught. Live: `limit=%C2%B2` → 400. | (1) `test_research_non_ascii_length_is_a_research_error` actually asserts success (`body == b"<rss/>"`); the name is misleading. (2) `Content-Length: abc` or `-1` still returns 413 "body too large" instead of 400. That was noted in QA-8 and is not fixed; it is cosmetic. |
| QA-9 / SEC-4 `Handler.timeout=30`, `except TimeoutError` | APPROVE WITH NOTES | Yes (2 FAIL) | Yes | `timeout=None`: caught. Removing the `except TimeoutError` clause: caught. `TimeoutError` is a subclass of `OSError`, so without the clause a stall is misreported as a storage failure; the clause order is correct. The timeout applies to each socket operation, not the whole response. The server speaks HTTP/1.0 (no keep-alive), so idle keep-alive clients are not misreported. A GET-path timeout is handled by `BaseHTTPRequestHandler.handle_one_request`, which closes the connection. Live at 18080: a stalled POST is dropped after 30.0 s, storage stays ok, and no halt is applied. | Adjacent, pre-existing and **not fixed**: `do_POST` still maps every other `OSError` to `STORAGE.failed`. A client that resets while the server writes the reply, e.g. `ConnectionResetError` on the 413, logs "storage unavailable" and shows STORAGE UNAVAILABLE until the next worker save (up to 30 s). It is reproduced intermittently by the new `test_post_with_non_ascii_content_length_gets_a_reply` (2 of 3 isolated runs log `storage unavailable … [Errno 104] Connection reset by peer`). I could not trigger it live in 5 attempts. It only affects reporting; trading is unaffected. Fix: catch `(ConnectionError, TimeoutError)` before `OSError`. |
| SEC-2 X-Frame-Options / CSP frame-ancestors | APPROVE | Yes (FAIL) | Yes | Removing XFO or removing CSP: each caught. No flow frames the app: `web/` has no iframe, and `tools/capture-screenshots.py` uses a top-level `page.goto`. Live: both headers are present on `/`. | None. |
| SEC-6 `ProxyHandler({})` in `inference.ollama_chat` | APPROVE | Yes (FAIL: proxy was hit) | Yes | Reverting to `build_opener(_NoRedirect)`: caught. `ollama_chat` is the only model opener. The Coinbase and candles `urlopen` calls still honour a proxy, which is fine for public HTTPS. | None. |

## QA-7 reject: repro

```python
# run from a feb8432 checkout, with tests/ on sys.path
from datetime import datetime, timezone, timedelta
from engine import COINS, initial, quote, step
from marketdata import parse_product, attach_rules
from redteam import rising_bars
NOW = datetime.now(timezone.utc)
rule = parse_product({"id": "BTC-USD", "quote_currency": "USD", "base_increment": "1e-999999999",
                      "quote_increment": "0.01", "min_market_funds": "1", "status": "online"}, "BTC-USD")
# -> accepted: {'base_increment': '1E-999999999', ...}
good = {c: quote(dict(bid="100", ask="100.01", bid_size="100", ask_size="100", base_increment="0.00000001",
                      quote_increment="0.01", min_notional="1", time=NOW.isoformat()), NOW) | {"trading_enabled": True} for c in COINS}
s = initial(NOW); s["bars"] = rising_bars(NOW); step(s, good, NOW)      # holds BTC, ETH, SOL
crash = dict(good); crash["BTC-USD"] = good["BTC-USD"] | {"bid": "80", "ask": "80.01"}  # -20%: emergency exit due
step(s, attach_rules(crash, {"BTC-USD": rule}), NOW + timedelta(seconds=30))
# -> decimal.Overflow; the emergency exit and the whole cycle are lost (same result with quote_increment=1e-999999999)
```

Suggested fix: apply a floor to the rule fields too, e.g. `PRICE_FLOOR <= value <= PRICE_CEILING` for `base_increment`, `quote_increment` and `min_notional`. Also add this repro as a test. Catching `ArithmeticError` per coin in `step` would be stronger defence in depth.

## New regressions found

No behaviour regressions were introduced by feb8432: the full suite passes, the fixes preserve default-port behaviour, and the controls are not weakened. Weaknesses introduced or exposed by the change:

1. **The QA-1 self-test lost its power on remapped ports.** `probe_control_origin` passes even with the Origin check removed when `PUBLIC_PORT≠8080`; repro is in the table.
2. **The SEC-8 test passes for the wrong reason.** It checks only for a substring, so commenting out the guard still passes.
3. **The new QA-8 test exposes a pre-existing misreport.** It intermittently triggers the OSError→"storage unavailable" path, so the suite logs false storage-failure errors.

## Mutation summary (full suite after each mutation)

Caught (a test failed): PERF-1; QA-1 Origin check removed; QA-3 loop removed; QA-5 engine site; QA-5 competition site; QA-5 skew set to 60; QA-6 key reverted; QA-6 duplicates allowed; QA-7 range removed; QA-7 floor removed; QA-7 rule ceiling removed; QA-8 ×3; QA-9 timeout; QA-9 except clause; SEC-2 XFO; SEC-2 CSP; SEC-6; REL-1.

Survived (no test failed): the QA-1 `public_port` round-trip check (harmless) and the SEC-8 guard commented out (test weakness).

## Re-review of 6948105

Method:
- Reviewed `git diff feb8432 6948105`; it changes app.py, engine.py and the tests.
- Old-code check: copied the 6948105 `tests/test_rehearsal_defects.py` into a feb8432 worktree and ran the 7 new or changed tests there. 4 failed, as expected. The other 3 are a regression guard, a stricter text check and a rename, and they pass on both commits, which is also expected.
- New-code check: full suite on 6948105 in a worktree gave `Ran 279 tests in 19.951s OK`. In the main tree, which is at 6948105, it gave `Ran 279 tests in 26.591s OK`.
- Mutations: ran 9 one-line mutations and repeated the full suite after each.
- Fuzz: fed 1,774 in-range extreme QA-7 cases through `step`.
- Scratch worktrees were removed afterwards. I made no live checks, because the rehearsal instance at 18080 runs the rc2 image, not 6948105.

| Item | Verdict | Fails on feb8432? | Passes on 6948105? | Mutation and adversarial attempts | Notes |
|---|---|---|---|---|---|
| QA-7 rule and size fields bounded to 1e-12..1e12 | **APPROVE** (the earlier REJECT is cleared) | Yes (`test_product_rules_reject_absurd_increments` FAIL) | Yes | Restoring the `0<value` floor: caught. My original repro now raises `ValueError` in `parse_product`. Fuzz: every combination of bid, ask, bid_size, ask_size, base_increment, quote_increment and min_notional drawn from {1e-12, 1e-6, 1, 1e6, 1e12}, with bid ≤ ask. 1,500 random combinations were used for BTC-USD, both with no position and after holding positions at normal prices, running `step`×2 plus `equity`. That is 1,774 step cases, with **0 exceptions of any type**; ValueError was counted too. So no combination inside the range overflows the fee, fill, spread or equity arithmetic under the default Decimal context. | No per-coin `ArithmeticError` catch was added in `step`. Given the fuzz result I accept this, but a catch would still be cheap defence in depth. The new floor also applies to `bid_size` and `ask_size`; real sizes are ≥ base_increment (1e-8), so no legitimate value is rejected. |
| QA-1 probe uses PUBLIC_PORT | APPROVE WITH NOTES | Yes (`test_probe_detects_a_missing_origin_check_on_any_port` FAIL) | Yes | My earlier host-only mutation is now detected at both 8080 and 18080. Two mutations survived: reverting only the `missing origin` and `origin/host mismatch` attacks to a hard-coded 8080, and reverting only the `cross-site page` attack. The test injects a total Origin bypass, which any one of the three attacks catches, so a regression in a single attack is not caught. | Optional: add a test per attack, e.g. an `allowed_origin` that accepts an empty Origin must be reported as `missing origin`. The protection itself is unchanged. |
| QA-3 `exists()` instead of glob | APPROVE | Yes (`test_glob_characters…` FAIL) | Yes | Reverting to glob: caught. Checking only the main file, not `-wal` and `-shm`, survived. That only matters if an archive holds a `-wal` or `-shm` with no main file, which the code never produces, because it always moves the main file when the DB exists. | None blocking. |
| QA-9 `except (TimeoutError, ConnectionError)` | APPROVE | Yes (`test_client_disconnect…` FAIL) | Yes | Dropping `ConnectionError` from the clause: caught. The false "storage unavailable" log from `test_post_with_non_ascii_content_length_gets_a_reply` did not appear in 6 isolated runs (it appeared in 2 of 3 on feb8432). Real storage errors, which are `sqlite3.Error` or ENOSPC `OSError`, are not `ConnectionError` and still reach `storage_failure`. POST paths that call the model wrap network errors in `InferenceError`, so a model outage is not silently swallowed by the new clause. | None. |
| SEC-8 test requires a live bandit `-f json` / `["errors"]` / `sys.exit` line | APPROVE WITH NOTES | No (passes on feb8432, as it should, since the guard exists there) | Yes | Commenting out the guard: now caught (it survived before). Replacing `sys.exit` with `print(e)`: caught. A deliberate sabotage survived: `e=0; sys.exit(0)` keeps all three tokens. | The test is still a text check. A stronger version would extract the one-liner and run it on sample bandit JSON, with and without errors. I accept it for release. |
| Research test renamed | APPROVE | n/a (rename only) | Yes | n/a | The name now matches what the test asserts. |
| Documented as not changed: Content-Length `abc`→413, screenshots.yml on 3.13, `sequence_gaps` noise | Accepted as notes | n/a | n/a | n/a | None of these affect safety or the risk checks. |

**Re-review result:** no REJECTs remain and the full suite passes (279 tests). Remaining notes are test strength only: the QA-1 per-attack coverage and the SEC-8 text check. I found no new regressions in 6948105.
