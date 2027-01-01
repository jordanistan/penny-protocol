# Release readiness report: Penny Protocol

**Rehearsal date:** 2027-01-01
**Release candidate:** `main` @ `03b14d7`, which includes the Dependabot bump to `python:3.15-slim`
**Rehearsal branch:** `claude/release-rehearsal` (pushed: **no**; merged: **no**)

| Commit | Content |
|---|---|
| `feb8432` | Rehearsal fixes with regression tests |
| `6948105` | Follow-up fixes after independent review |
| *(report commit)* | This report and `release-evidence/` |

## Recommendation

| Target | Status |
|---|---|
| `main` @ `03b14d7` as it stands | **NO-GO** |
| `claude/release-rehearsal` @ `6948105` | **CONDITIONAL GO → GO** (2027-01-01 17:16 UTC; conditions below met, owner approved the merge) |

**Why `03b14d7` is NO-GO:**

- On the live public feed, it dropped **17 of 36** WebSocket ticker updates in 45 s (QA-6).
- A host clock just **1 s** behind Coinbase stops all trading (QA-5). This is common on Docker Desktop VMs.
- The controls, including **Emergency stop**, return 403 whenever the dashboard is published on any port other than 8080 (QA-1).
- The image ships Python 3.15 but CI still tests 3.13 (REL-1). Bumping CI alone would also have switched Bandit off silently (SEC-8).

**Conditions for GO on `6948105`.** Each needs owner approval.

1. **Met (PR #16, run 53171646696):** Python 3.15, 279 tests OK, Bandit 1.9.4 with 0 scan errors and the guard active, Docker build, Trivy 0 vulnerabilities (debian 13.8). Evidence: `release-evidence/32-ci-pr16-log.txt`. Original condition: push the branch and open a PR. GitHub CI must pass on **Python 3.15**, with Bandit 1.9.4, the fail-closed guard, the Docker build and **Trivy 0 HIGH/CRITICAL** on the fixed image. None of these has run in GitHub yet: they were verified locally, except Trivy, which ran only in CI on `03b14d7`.
2. ~~The independent re-review of `6948105` has no REJECT.~~ **Met:** no REJECT remains (see [Independent review](#independent-review)).
3. **Met:** the owner approved the merge on 2027-01-01 and asked for the remaining bugs to be fixed next (follow-up branch).

## Executive summary

- **Paper-only boundary holds.** Security review found no path that can place a real order or use credentials. No finding lets anyone move real money.
- **Security:** 0 Critical, 0 High, 1 Medium (SEC-1, left for the owner to decide), 9 Low, 11 Informational. Five Low findings are fixed: SEC-2, SEC-4, SEC-5, SEC-6 and SEC-8.
- **QA:** 17 confirmed defects (1 High) and 2 suspected. Seven are fixed: QA-1, QA-3, QA-5, QA-6, QA-7, QA-8 and QA-9, plus PERF-1 (the same as QA-17) and REL-1. The rest are documented.
- **Tests:**

  | Stage | Host, Python 3.14.10 | Shipped image, Python 3.15.3 |
  |---|---|---|
  | Before the rehearsal | 252 OK | — |
  | After the fixes | **279 OK** | 271 OK, 6 skipped, 2 errors |

  - The 6 skips and 2 errors are environment-only. The runtime image has no `node` (office-routing tests) and no `git` (repo-hygiene tests), and those same tests pass on the host.
  - **27 new regression tests**, each confirmed failing before its fix.
- **End-to-end** against the rebuilt hardened container: **29/29**, covering the controls on a remapped port, negative cases, archiving and restart recovery.
- **Performance:** `/api/state` went from **270 KB to 12 KB** per 2 s poll (up to ~60 KB once the 720-point equity curve is full). The p50 fell from 25.5 ms to 9.1 ms (single client) and from 375 ms to 169 ms (10 concurrent). Idle CPU is 0.05–0.17% of a core.
- **The owner's live game** (`penny-protocol-penny-1` on port 8080, volume `penny-protocol_ledger`) was **not touched**. All testing used ports 18080, 18081 and 18090 with throwaway volumes.

## What was tested, inferred, or unknown

| Area | Status | Evidence |
|---|---|---|
| Unit and integration tests (host 3.14) | **Tested**: 279 OK | `26-review-followup-after.txt` |
| Tests in the shipped 3.15 image | **Tested**: 271 OK, 8 env-only | `29-tests-in-image-py315-final.txt` |
| E2E against the hardened container | **Tested**: 29/29 | `30-e2e-final.txt`, `e2e.py` |
| Clean-environment deploy (`git archive` → `compose up --build`) | **Tested** on 03b14d7: up in 1 s. Non-root, read-only, caps dropped, loopback only, 256 MB / 0.5 CPU | `06-cleanroom-deploy.txt` |
| Upgrade in place (old ledger → new image) | **Tested**: rehearsal volume from `rc` reused by `rc2` and `rc3` | `19-`, `30-e2e-*.txt` |
| Restart recovery | **Tested** | E2E "state survives restart" |
| Market-data outage | **Tested** by QA (`--network none`): engine abstains, no fabricated prices | `qa-report.md` |
| Read-only or corrupt storage | **Tested** by QA: clean 503; recovery through New company | `qa-report.md` |
| Live feed A/B (old vs fixed code) | **Tested**: 17/36 tickers dropped → 0/36 | `22-wsprobe-old-vs-new.txt` |
| Performance and light load | **Tested** | `05-`, `31-performance*.txt` |
| SAST (Bandit) on Python 3.15 | **Tested locally**: 1.8.6 fails open, 1.9.4 scans every file, the guard fails closed on 1.8.6 | `12-` to `15-`, `23-` |
| Dependency scan | **Tested**: pip-audit clean on CI tools; runtime is stdlib-only | `security/pip-audit-ci-tools.txt` |
| Container scan (Trivy) | **Inferred**: CI on 03b14d7 found 0 vulns (Debian 13.8). Not re-run on the fixed image | `02-ci-main-log.txt` |
| Accessibility | **Partly tested**. Reduced motion and keyboard navigation work (QA). News labels fail contrast at 3.1:1 (computed). No screen-reader session | `24-contrast-check.txt` |
| Browser behaviour | **Partly tested**: QA used headless Chromium. No visible-browser session | `qa-report.md` |
| Installers | **Partly tested**: `bash -n install.sh` passes. shellcheck and pwsh are not installed | `07-installer-static.txt` |
| Windows and macOS install | **Unknown**: not executed, no such hosts | — |
| GitHub CI on the fixed branch | **Unknown**: not pushed | — |
| Long-run soak, ledger growth, disk full | **Unknown**: not executed | — |
| Trading edge | **Not claimed.** No simulated result here supports a performance claim | — |

## Defects fixed

Each fix followed the same steps: expected vs actual → failing test → fix → test passes → full regression run → independent review.

| ID | Sev. | Expected | Actual (before) | Fix | Tests |
|---|---|---|---|---|---|
| PERF-1 (QA-17) | Med | Poll payload holds only what the UI needs | 255 KB of hourly bars in every 2 s poll, never read by the UI | `/api/state` omits `bars`; they stay in saved state | `test_state_omits_hourly_bars_the_browser_never_reads` |
| REL-1 (SEC-9) | Med | CI tests the shipped Python | CI 3.13, image 3.15 | CI uses 3.15; a test keeps the two in step | `test_ci_tests_the_python_version_the_image_ships` |
| SEC-8 | Med* | SAST fails if it cannot scan | Bandit 1.8.6 on ≥3.14 skips every file and exits 0 | Bandit 1.9.4, plus a JSON `errors` guard that exits non-zero | `SastGateTests`, `23-ci-bandit-guard-py315.txt` |
| QA-1 (SEC-16) | High | Controls work wherever the dashboard is published | 403 on any port but 8080 | `PENNY_PUBLIC_PORT` (validated, default 8080); same-origin rule kept; self-probe uses the configured port | `ControlPortTests` |
| QA-3 | Med | Archive, never delete | Two resets in the same second overwrote the first archived ledger | Suffix `-2`, `-3`… when the name is taken; `exists()`, not glob | `ArchiveTests`, `ArchiveNameTests`; E2E |
| QA-5 | Med | Small clock skew tolerated | 1 s host lag rejected every quote; trading stopped | 5 s future tolerance, matching the parser; max age unchanged | `ClockSkewTests` |
| QA-6 | Med | Batched tickers accepted | Heartbeats advanced the shared sequence; 47% of tickers dropped live | Sequences tracked per (message kind, product) | `SequenceTests`, live A/B |
| QA-7 | Med | Bad data rejects one quote, not the cycle | `1e-999999999` overflowed Decimal in `step()`, losing the cycle and any emergency exit | Prices, sizes and product rules bounded to 1e-12…1e12 | `ExtremeQuoteTests` (including the reviewer's repro) |
| QA-8 / SEC-5 | Low | 400 for bad numbers | `²` passed `isdigit()`; `int()` raised; no reply, and the research poll aborted | ASCII-only digit checks (3 sites) | `UnicodeDigitTests` |
| QA-9 / SEC-4 | Low | Stalled clients release their threads | Thread held forever; a timeout or hang-up was reported as a **storage failure** | 30 s socket timeout; client errors are not storage errors | `SlowClientTests`, `ClientDisconnectTests` |
| SEC-2 | Low | Dashboard cannot be framed | No anti-framing headers (clickjacking) | `X-Frame-Options: DENY`, CSP `frame-ancestors 'none'` | `FramingTests`; E2E |
| SEC-6 | Low | Prompts go only to the validated local model | `http_proxy` was honoured; the full prompt reached a proxy | `ProxyHandler({})` | `ModelProxyTests` |

\* The security report rated SEC-8 Low. I rated it Medium because it silently disables a release control.

**Before-fix evidence:** `08-`, `10-`, `16-` and `25-*-before*.txt` (15 of 20, then 4 of 25, failing).
**After-fix evidence:** `09-`, `11-`, `17-` and `26-*-after*.txt`.

## Independent review

Reviewer: a separate agent that wrote none of the fixes. Full text: `release-evidence/independent-review.md`.

**Round 1 (`feb8432`):**

- 10 APPROVE (5 with notes) and **1 REJECT** (QA-7).
- All new tests failed on `03b14d7`.
- 22 mutations: 20 caught. The 2 survivors were the SEC-8 string check and the QA-1 self-probe.
- No behaviour regressions.

**Actions on its findings (`6948105`):**

- QA-7: bounded the product-rule fields. The reviewer's repro now stops at `parse_product` with `ValueError`.
- QA-1: the probe attacks the configured port.
- QA-3: `exists()` instead of glob.
- QA-9: `ConnectionError` is no longer counted as a storage failure. The flaky log line seen in 2 of 3 runs appeared in 0 of 10.
- SEC-8: the test now requires a live, uncommented guard line, and commenting it out is caught.
- Renamed a misleading test.

**Round 2 (`6948105`): no REJECT remains.**

| Item | Verdict |
|---|---|
| QA-7 | APPROVE (reject cleared) |
| QA-3 | APPROVE |
| QA-9 | APPROVE |
| Research-test rename | APPROVE |
| QA-1 | APPROVE WITH NOTES |
| SEC-8 | APPROVE WITH NOTES |

- The 4 tests that should fail on `feb8432` do. The full suite passes (279).
- 9 mutations were tried, and a QA-7 fuzz ran 1,774 extreme in-range price, size and rule combinations through `step` and `equity` with **0 exceptions**.
- **Open test-strength notes (not defects):**
  - QA-1: a single attack reverted to port 8080 survives. Per-attack tests would close this.
  - SEC-8: the test checks the guard's text; deliberate sabotage such as `e=0` would pass. Executing the one-liner on sample Bandit output would be stronger.
- **Correction to the review:** it says the 18080 instance still ran `rc2`. It ran `rc3` (`sha256:18b4394…`, started 16:58 UTC), which is what `30-e2e-final.txt` exercised.

**Reviewer notes accepted without change:**

- `Content-Length: abc` returns 413, not 400.
- `screenshots.yml` still pins Python 3.13.
- `sequence_gaps` is noisy with `ticker_batch` (display-only).

## Security findings by severity

| Severity | Finding | Status |
|---|---|---|
| Medium | SEC-1: releasing the drawdown halt is one unconfirmed POST, which also resets the peak | **Open: owner decision.** The clickjacking route is closed by SEC-2; any local process can still call it (accepted threat model) |
| Low | SEC-2 framing headers; SEC-4 slow clients; SEC-5 Unicode digits; SEC-6 model proxy; SEC-8 Bandit fail-open | **Fixed** |
| Low | SEC-3: GET APIs skip the Host check, so a DNS-rebinding page can read game data (read-only, paper data) | Open: recommended next fix |
| Low | SEC-7: the XML DOCTYPE guard can be bypassed with UTF-16 or a long prologue. Expat still stops billion-laughs; needs a compromised pinned TLS feed | Open |
| Low | SEC-9: CI/image Python mismatch | **Fixed** (REL-1) |
| Low | SEC-10: `test_repo_hygiene` is easy to evade (split strings, `importlib`, top-level files only, weak compose checks) | Open |
| Info | SEC-11 to SEC-21: SBOM scope, model-adapter edge cases, NAT64/multicast, unescape, `INSERT OR REPLACE`, hardcoded 8080 (**fixed** as QA-1), installer checksums, REST size cap, `screenshots.yml` token, version banner, 0.0.0.0 bind inside the container | Open (SEC-16 fixed) |

## Remaining limitations and unresolved risks

- **Not fixed (QA):**
  - QA-2: control errors are mislabelled "confirmation did not match" and vanish after 2 s.
  - QA-4: emergency stop freezes valuation with no warning. This is documented design.
  - QA-10: New company overwrites the day's report.
  - QA-11: New company silently clears an emergency stop.
  - QA-12: stale billboard for 30 s.
  - QA-13: status text and duplicate events.
  - QA-14: drawdown-latch reason misattributed.
  - QA-15: a just-above-minimum position that can't be sold holds a slot. Unlikely, because the −15% exit fires first.
  - QA-16: README start-up note claim.
  - QA-18: news-label contrast 3.1:1 (WCAG AA fail) and the live roster is re-announced to screen readers.
  - QA-19: UI shows STALE at 120 s, engine stops at 90 s.
- **Technical debt:**
  - Every GET re-reads and re-parses the whole state snapshot from SQLite under the global lock. This is why small endpoints cost about 20 ms.
  - The ledger has no rotation and grows without bound.
  - The `sequence_gaps` metric is noise.
- **Not executed:** Windows/macOS installers, visible-browser and screen-reader checks, long-run soak, disk-full behaviour, Trivy on the fixed image, GitHub CI on the fixed branch.
- **Unfinished features:** the roadmap items not yet done (ledger metrics in the dashboard, the probability model, strategy plug-in) are not exposed in the UI. No feature needed disabling.

## Files and configuration changed (`03b14d7..6948105`)

| File | Change |
|---|---|
| `app.py` | `bars` omitted from `/api/state`; `PENNY_PUBLIC_PORT`/`public_port()`; self-probe uses the port; archive suffixing; `ascii_int`; `Handler.timeout=30`; client-error handling; anti-framing headers |
| `engine.py` | `CLOCK_SKEW_SECONDS=5`; `PRICE_FLOOR`/`PRICE_CEILING` for prices, sizes and rules |
| `competition.py` | same skew tolerance for sandboxes |
| `websocket_feed.py` | per-(kind, product) sequence tracking |
| `research.py` | ASCII `Content-Length` check |
| `inference.py` | proxy-free opener |
| `.github/workflows/ci.yml` | Python 3.15; Bandit 1.9.4; fail-closed error guard |
| `compose.yaml` | `PENNY_PUBLIC_PORT: "8080"` with a comment (no behaviour change at the default) |
| `README.md` | port-remapping instructions |
| `docs/DEVLOG.md` | rehearsal entry |
| `tests/` | `test_rehearsal_defects.py` (new); one test each in `test_app_storage.py` and `test_repo_hygiene.py` |

**New configuration:** `PENNY_PUBLIC_PORT`, optional, default `8080`. Invalid values fall back to 8080.

## Rollback

Nothing has been merged, pushed or deployed, so there is nothing to roll back today.

**If the branch is merged and needs reverting:** `git revert -m 1 <merge-commit>` on `main`, then rebuild with `docker compose up --build -d`.

**Per change:** each fix is independent except for the shared `ascii_int` helper. For example, `git revert 6948105` undoes the review follow-ups only.

**State compatibility:**

- The saved state format is unchanged. `bars` is still stored; it is only omitted from the HTTP response.
- A ledger written by the new build loads in the old build, and vice versa. This was tested by reusing the rehearsal volume from `rc` through `rc3`.
- Archives with a `-2` suffix are plain SQLite files that the old code simply never creates.

**Schema v2 (bug-fix sweep, PR #17):** the first start of the new build upgrades the ledger to schema 2, and older builds then refuse it with `RuntimeError: database schema 2 is newer than 1`. To roll back past PR #17, either restore the pre-upgrade backup, or downgrade the database in place:
```sh
docker compose stop penny
docker run --rm -v penny-protocol_ledger:/app/data --entrypoint python penny-protocol-penny -c "import sqlite3; c=sqlite3.connect('/app/data/penny.sqlite3'); c.execute('DROP TRIGGER IF EXISTS ledger_no_replace'); c.execute('DELETE FROM schema_migrations WHERE version=2'); c.commit()"
```
Then check out the older commit and `docker compose up --build -d`.

**Config:** if `PENNY_PUBLIC_PORT` is set to something other than the published port, the controls return 403. Remove it or match it to the `ports:` entry.

**Live container:** the owner's container runs its own image. Back up the ledger first, as the README documents:
```sh
docker compose cp penny:/app/data/penny.sqlite3 ./penny-backup.sqlite3   # backup
python3 storage.py --db penny-backup.sqlite3 > ledger.jsonl             # optional readable copy
```
Then rebuild from the chosen commit. To restore, use `docker compose cp ./penny-backup.sqlite3 penny:/app/data/penny.sqlite3`.

## Decisions requiring human approval

1. **Push `claude/release-rehearsal` and open a PR**, so GitHub CI, including Trivy, runs on the fixed build.
2. **Merge into `main`** after CI and the re-review pass.
3. **Rebuild the live container on port 8080.** It still runs pre-rehearsal code; the DEVLOG notes a planned New Year company reset.
4. **SEC-1:** require a typed phrase to release the latched drawdown halt. This is a UX change to a risk-raising control.
5. **SEC-3:** apply the Host allowlist to GET requests too. Recommended; would change `tools/capture-screenshots.py` expectations only if it used another host.
6. Accept or schedule the open QA and security items listed above.

## Recommended next step

Approve pushing `claude/release-rehearsal` and opening a PR, so GitHub CI runs the unverified checks on the fixed image: Python 3.15 tests, Bandit 1.9.4 with the fail-closed guard, and the Trivy scan. That is the one remaining gap between local evidence and GO.
