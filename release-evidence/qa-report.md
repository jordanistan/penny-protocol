# QA report: Penny Protocol release rehearsal

- **Role:** QA Engineer (report only; no code changed)
- **Build under test:** image `penny-rehearsal:rc`, branch `claude/release-rehearsal`, commit `03b14d7`
- **Instance:** `penny-rehearsal` at http://127.0.0.1:18080 (volume `penny-rehearsal-ledger`). Port 8080 and the owner's container and volume were never contacted.
- **Date:** 2027-01-01, about 16:12 to 16:30 UTC
- **Extra throwaway containers** (all removed afterwards, along with their volumes): `penny-rehearsal-offline` (`--network none`), `penny-rehearsal-corrupt` (garbage DB on port 18081) and `penny-rehearsal-ro` (read-only data volume on port 18081).
- **Scripts:** `/tmp/claude-1000/s/152203149174/scratchpad/qa/`: `p.sh`, `direct.py`, `direct2.py`, `direct3.py`, `wsprobe.py`, `cdp.mjs`, `cdp2.mjs` and `proxy.py`.
  - `p.sh` POSTs to 18080 with the Host and Origin headers the real dashboard sends (`127.0.0.1:8080`). The connection still goes only to 18080.
  - `proxy.py` is a forward proxy used by headless Chromium. It sends every request to 18080 only.
- **Line references** are to commit `03b14d7`. Someone changed `app.py` in the working tree while this test ran (the `/api/state` now drops `bars`). That change was not tested.

---

## Summary

| ID | Sev | Confirmed? | Title |
|---|---|---|---|
| QA-1 | **High** | Confirmed (curl and headless browser) | Every dashboard control returns 403 if the page is served on any port other than 8080, and the UI misreports the failure |
| QA-2 | Medium | Confirmed | Control error messages are wrong ("confirmation did not match" for any failure) and are overwritten within 2 s |
| QA-3 | Medium | Confirmed | Two "New company" resets within one UTC second overwrite the first archive, so a ledger is lost |
| QA-4 | Medium | Confirmed | During an emergency stop, equity, quotes, curve and cycle freeze with no "stale valuation" warning |
| QA-5 | Medium | Confirmed (code run) | A clock 1 s behind Coinbase makes every fresh quote "unavailable", and the engine abstains forever |
| QA-6 | Low–Med | Confirmed (live public feed) | The WebSocket feed drops about 25% of ticker updates as "out of order", and `sequence_gaps` is noise |
| QA-7 | Low–Med | Confirmed (code run) | A finite but extreme quote raises `decimal.Overflow` in `engine.step`, so the whole cycle (including exits) is lost each time |
| QA-8 | Low | Confirmed | Unicode-digit `limit` or `Content-Length` drops the connection with an unhandled `ValueError` |
| QA-9 | Low | Confirmed | A POST with a short body hangs its handler thread forever (no socket timeout) |
| QA-10 | Low | Confirmed | New company overwrites today's daily report of the archived company, and old reports stay listed |
| QA-11 | Low | Confirmed | New company silently clears an engaged emergency stop (no typed RESUME) |
| QA-12 | Low | Confirmed | After New company, the billboard shows the old company's data for up to 30 s |
| QA-13 | Low | Confirmed | After release, status still says "EMERGENCY STOP … entries enabled" until the next cycle; repeated halt or release are logged as real events |
| QA-14 | Low | Confirmed | A drawdown-latch rejection is recorded in the ledger as "operator paused entries" |
| QA-15 | Low | Confirmed (code run) | A position just above the product minimum at bid but below it after slippage is never sold and never written off |
| QA-16 | Low | Confirmed | README says a daily note is written at start-up. It is not, once today's meeting has happened |
| QA-17 | Low | Confirmed | `/api/state` is about 270 KB and is polled every 2 s; the UI never reads most of it (`bars`) |
| QA-18 | Low | Code reading | Accessibility: 12 px news labels at 3.1:1 contrast; the `aria-live` roster is re-rendered on every message |
| QA-19 | Low | Code reading | The market table marks quotes STALE only after 120 s, but the engine treats them as stale after 90 s |

---

## CONFIRMED defects

### QA-1 (High): controls are refused unless the browser URL uses port 8080; the emergency stop can't be engaged from the UI

**Steps**
```sh
# What the browser sends when the dashboard is opened at http://127.0.0.1:18080
curl -s -w ' [%{http_code}]\n' -X POST -H 'Origin: http://127.0.0.1:18080' -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:18080/api/halt
# -> Forbidden [403]
# Headless Chromium on http://127.0.0.1:18080, clicking every control:
node /tmp/claude-1000/s/152203149174/scratchpad/qa/cdp.mjs http://127.0.0.1:18080/
# -> 403 for /api/halt, /api/resume-trading, /api/pause, /api/staff-meeting
```

**Expected:** The dashboard's own controls work wherever the app is reached. At minimum, they work on any loopback port the operator publishes.

**Actual:** `allowed_origin` hard-codes `host in ('localhost:8080','127.0.0.1:8080')`, so every POST from a remapped port gets 403.
- Any user who changes the Compose port mapping is affected. That is a natural fix for "port 8080 already in use", and this rehearsal setup is one example.
- For those users, Emergency stop, Pause, Staff meeting, Release and New company all fail.
- The UI then says "Emergency stop request failed" (QA-2), and the message disappears after about 2 s.

**Responsible:** `app.py:124-126`. The listen port is also hard-coded at `app.py:347`, so the two can't be configured together.

### QA-2 (Medium): misleading and vanishing control error messages

**Steps:** Use headless Chromium via `cdp.mjs` at 18080 (403 case), or `cdp2.mjs` through the proxy (400 case). Click Release and type `RESUME` correctly.

**Actual:**
- The status line shows "Release refused: confirmation did not match" for any non-2xx response, including 403 (origin) and 503 (storage). New company does the same.
- About 2.8 s later the periodic `refresh()` overwrites the status line, because `post()` calls `refresh()` only on success.
- So a user whose emergency stop failed sees the normal "entries enabled" status again after a moment.

**Expected:** The message reflects the server's error body or status, and it stays visible until the user dismisses it or the next action.

**Responsible:** `web/index.html:387-392` (`post()` throws a generic `Error()`; the handlers hard-code the text), and `web/index.html:369` (status is overwritten every 2 s).

### QA-3 (Medium): a same-second New company overwrites an archived ledger

**Steps**
```sh
cd /tmp/claude-1000/s/152203149174/scratchpad/qa
./p.sh /api/new-company -d '{"confirm":"NEW COMPANY"}'   # archived: penny-20270101T162847Z.sqlite3
./p.sh /api/halt                                          # saves a new DB (any POST or worker save does)
./p.sh /api/new-company -d '{"confirm":"NEW COMPANY"}'   # archived: penny-20270101T162847Z.sqlite3  (same name)
docker exec penny-rehearsal ls /app/data/archive          # only one file with that name
python3 -I direct.py   # section C: the archive holds the second company (cash=7); the first (cash=42) is gone
```

**Expected:** The design promises "Archive, never delete". Each archive gets a unique name, or the reset refuses to overwrite.

**Actual:** The archive name has one-second resolution, and `Path.rename` silently replaces an existing target on POSIX.

**Responsible:** `app.py:275-279`.

### QA-4 (Medium): the emergency stop freezes valuation and market data with no warning

**Steps:** `./p.sh /api/halt`, then watch `/api/state` for more than 60 s (three cycles).

**Actual:**
- `tick`, `equity`, `curve`, `quotes` and progression stay exactly as they were at the stop (checked at 16:15:00 and again at 16:16:06).
- `cycle()` returns before `step()`, so open positions are no longer marked.
- The UI keeps showing the old equity. Only the market table eventually shows "STALE".
- During the halt the staff meeting still has Scout report "5 of 5 quotes fresh", based on frozen quotes that are up to 90 s old.

**Expected:** Halt blocks orders but keeps observing and marking: update quotes and equity, and record no orders. Failing that, the UI should clearly label equity as "frozen at stop time".

**Responsible:** `app.py:108-109`.

### QA-5 (Medium): host clock skew of even 1 s stops all trading

**Steps:** `python3 -I /tmp/claude-1000/s/152203149174/scratchpad/qa/direct.py`, section A.

**Actual:**
- Quotes stamped 1 s in the future produce `status='feed unavailable — no new fills'` and the decision `ABSTAIN feed unavailable`.
- The same quotes stamped 1 s in the past are accepted.
- `engine.step` and `competition.fresh_quotes` require `0 <= age`. The REST book `time` is Coinbase server time, so a host clock even slightly behind Coinbase rejects every REST quote. Docker Desktop VMs on Windows and macOS often drift.
- The feed parser already tolerates -5 s (`engine.quote`), so the two checks disagree.

**Expected:** Use the same small tolerance, for example `-5 <= age`, everywhere, or tell the user about the clock problem.

**Responsible:** `engine.py:130` and `competition.py:305`.

### QA-6 (Low–Medium): ticker_batch updates are dropped as out of order

**Steps:** `timeout 70 python3 -I /tmp/claude-1000/s/152203149174/scratchpad/qa/wsprobe.py`. This runs live public Coinbase messages through the app's own `CoinbaseWebSocketFeed.process`.

**Actual (45 s sample):**
- 28 tickers accepted and **10 dropped**. For example, a LINK-USD ticker with seq 33080508226 was dropped because the previous heartbeat had seq 33080508352.
- `sequence_gaps` reached 244 in 45 s. The rehearsal instance showed 1750 after a few minutes.
- Heartbeats and batched tickers share one per-product sequence counter, and heartbeats run ahead, so valid tickers are discarded.
- The engine then falls back to REST polling: in 8 consecutive samples, `source` was "Coinbase public REST fallback" while the WebSocket was connected with 5 heartbeats.

**Expected:** Track ticker and heartbeat sequences separately (or order tickers only against tickers), and report gaps only where they are meaningful.

**Responsible:** `websocket_feed.py:176-183`.

### QA-7 (Low–Medium): an extreme finite quote crashes the engine cycle

**Steps:** `python3 -I /tmp/claude-1000/s/152203149174/scratchpad/qa/direct2.py`.

**Actual:**
- `parse_book` accepts bid `1e-999999999` (finite and positive).
- `engine.step` then raises `decimal.Overflow` in the spread calculation (`ask/bid`). The worker logs "worker cycle failed" and saves nothing.
- A held coin's emergency (-15%) exit computed earlier in the same `step` is lost. This repeats every cycle while the quote persists.
- `guardian.entry_check` raises the same way. `quote_problem` is documented as making the gate "safe on their own", but it does not bound magnitude.
- The threat model lists "malformed or hostile data" at this boundary.

**Expected:** Reject absurd prices, spreads or ratios at parse time, or catch `ArithmeticError` per coin so exits still run.

**Responsible:** `engine.py:32`, `engine.py:201`, `guardian.py:26-41` and `guardian.py:62-63`.

### QA-8 (Low): Unicode digits pass `str.isdigit()` and crash the request handler

**Steps**
```sh
curl -s -w '%{http_code}\n' 'http://127.0.0.1:18080/api/messages?limit=%C2%B2'   # -> 000 (connection closed, no response)
python3 - <<'EOF'
import socket; s=socket.create_connection(('127.0.0.1',18080)); s.sendall(b'POST /api/halt HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nOrigin: http://127.0.0.1:8080\r\nContent-Length: \xb2\r\n\r\n'); print(s.recv(100))   # b''
EOF
docker logs penny-rehearsal 2>&1 | grep "invalid literal"
```

**Actual:** `ValueError: invalid literal for int() with base 10: '²'` is raised at both sites, with a traceback in the logs and no HTTP response. `①` does the same. Fullwidth `５` is silently accepted. Hex's `api-parameters` probe does not cover this.

**Expected:** Return 400.

**Responsible:** `app.py:75` and `app.py:335`. Use `value.isascii() and value.isdigit()` or a regex. Related: `Content-Length: abc` or `-1` returns 413 "body too large" instead of 400.

### QA-9 (Low): a slow or short POST body hangs its thread forever

**Steps:** Send a POST with `Content-Length: 10` and only `{}` as the body (the second raw request in the QA-8 snippet). The client times out and the server thread never returns.

**Actual:** `Handler` sets no `timeout`, and `self.rfile.read(int(length))` blocks indefinitely. The same applies to a GET connection that sends nothing. Any local process can pile up threads against the 256 MB memory cap.

**Responsible:** `app.py:283` and `app.py:336`. Setting `timeout = 10` on `Handler` would fix it.

### QA-10 (Low): New company overwrites today's report from the archived company

**Steps**
1. Note `/app/data/reports/2027-01-01.md` (generated 16:15).
2. Run `./p.sh /api/new-company -d '{"confirm":"NEW COMPANY"}'` (16:16:22).
3. The next cycle rewrites the report at 16:16:25 with the new company's $100 and 0 positions.

**Actual:**
- The old company's report for the day is gone, because `last_meeting_day` resets with the new state.
- Reports are not moved to `archive/`.
- The old company's notes on earlier days stay listed in the new company's "Daily reports" panel, mixed in with the new company's.

**Responsible:** `app.py:273-281` (reports directory not archived), `app.py:162-166` and `reports.py:156-164`.

### QA-11 (Low): New company releases an engaged emergency stop

**Steps:** `./p.sh /api/halt` then `./p.sh /api/new-company -d '{"confirm":"NEW COMPANY"}'`. `/api/state` now shows `halted: None`.

**Notes:** The new company starts trading without the typed `RESUME` that the security architecture requires to release a stop. This may be intended, but it is undocumented. Keeping the halt, or mentioning it in the confirmation prompt, would be safer.

**Responsible:** `app.py:273-281`.

### QA-12 (Low): stale billboard after New company

**Steps:** GET `/api/news`, then reset with New company, then GET `/api/news` immediately.

**Actual:** The identical body (same `at`, "9 decisions: 0 buys…") is served from the old company for up to 30 s. `NEWS_CACHE` is not cleared on reset, and the UI reloads straight into this stale data.

**Responsible:** `app.py:176-184` and `app.py:273-281`.

### QA-13 (Low): status text after release, and duplicate events

**Steps:** `./p.sh /api/halt`, then `./p.sh /api/resume-trading -d '{"confirm":"RESUME"}'` twice.

**Actual:**
- `status` stays "EMERGENCY STOP — no simulated orders" until the next cycle. The UI shows "EMERGENCY STOP — no simulated orders · … · entries enabled" (confirmed in headless Chromium).
- Releasing when not halted logs a second "Emergency stop released by operator." event. Halting while already halted logs a second halt event in the same way.

**Responsible:** `app.py:259-266`.

### QA-14 (Low): the drawdown-latch reason is misattributed in the ledger

**Steps:** `python3 -I /tmp/claude-1000/s/152203149174/scratchpad/qa/direct3.py` (peak $112, equity $100).

**Actual:** The latch sets `paused=True`, and the BTC entry decision is then recorded as `reason: 'operator paused entries'`. The operator did nothing; Guardian's drawdown halt paused entries. The scientific ledger and the Sage and Guardian messages therefore blame the operator. Resume itself works: the peak resets to $100 and the next cycle buys.

**Responsible:** `engine.py:149-150` and `guardian.py:47-48`.

### QA-15 (Low): unsellable but not "dust" positions hold a slot forever

**Steps:** `direct.py` section B. Position qty 0.01 at bid $100, so qty × bid = $1.00, which equals `min_notional`.

**Actual:**
- `dust()` is false, because it compares at the bid.
- `sell_fill` compares after slippage and price rounding ($0.999 < $1), so it returns "fill is below product minimum".
- The result is an ABSTAIN every cycle, no write-off, and a position slot used permanently.

**Responsible:** `engine.py:52-56` versus `execution.py:87-92`. `dust()` should use the same execution price as the sell.

### QA-16 (Low): README claims a note is written at start-up

**Steps:** `docker restart penny-rehearsal` at about 16:18:50. `reports/2027-01-01.md` keeps its 16:16:25 mtime.

**Actual:** A note is written only by the daily meeting or by `POST /api/daily-report`.

**Responsible:** `README.md:252`, or add the missing behaviour in `app.py:219-244`.

### QA-17 (Low, performance): `/api/state` is about 270 KB every 2 s

**Steps:** `curl -s -o /dev/null -w '%{size_download}\n' http://127.0.0.1:18080/api/state` returns 269522 bytes once history is seeded.

**Actual:** `index.html` polls this every 2 s, which is about 135 KB/s (about 11 GB/day) of loopback traffic plus JSON work under `LOCK`. The UI never reads `bars`, `bar_sources`, `competition` or `history`.

**Responsible:** `app.py:295-298`. A working-tree change that drops `bars` appeared during this test and has not been verified here.

---

## SUSPECTED (code reading only)

### QA-18 (Low, accessibility)
- The `#news .label.LIVE`, `.TODAY` and `.SECURITY` labels are 12 px bold `#fcfcfc` on `#00A800` or `#6888FC`, which measures about 3.1:1. That fails WCAG AA 4.5:1 (`web/index.html:22-23`). Other checked pairs pass: muted text is 7.0:1 and the accent is 12.4:1.
- `#roster` is `aria-live="polite"`, and `renderRoster()` replaces all 9 items on every message and on every staff-meeting turn. A screen reader may re-read the whole roster repeatedly (`web/index.html:38` and `web/index.html:352`).
- `#status` (`role=status`) is rewritten every 2 s.

### QA-19 (Low)
The market table labels a quote STALE only when it is more than 120 s old (`web/index.html:374`). The engine treats anything over 90 s (`PENNY_MAX_QUOTE_AGE`) as unusable, so quotes aged 91–120 s look fresh in the UI but are not traded on.

### Other observations (not filed as defects)
- `initial()` sets `source='Coinbase public REST'` before any data arrives, so the status line shows "warming up · Coinbase public REST" (`engine.py:16`).
- After New company, history reseeding waits for `SEED_RETRY` (up to 5 min) and the signal check then waits for the top of the hour. Observed: seeded at the 4th cycle, about 95 s after reset.
- `news_api`, `daily_report` and `rebuild_bus` read the ledger outside `LOCK`. A New company rename that races with an open reader connection is theoretically possible. This was not reproduced.
- `/favicon.ico` returns 404, which logs a console error in every browser session.
- The message bus after restart keeps only ledger-derived messages: 12 became 2, and meeting, Oracle and Hex messages are lost. This is documented.
- `HEAD`, `PUT`, `DELETE`, `OPTIONS` and `PATCH` return 501 from BaseHTTPRequestHandler. That is acceptable.

---

## Tested and working (coverage)

**First run**
- `/` returns 200 HTML (50 KB). `/api/state` starts at $100 cash and equity, `storage.ok=true` and a `feed_health` block.
- The first trend check on seeded candles made one $10 (10%) ETH buy. Fees and costs are consistent: cash $90.00 and equity $99.86.
- Headless Chromium load: no JS exceptions (only the favicon 404). Status, equity, drawdown, level, market (5 rows), league (8 rows), messages and billboard all render.

**Market-data outage (`--network none`)**
- `quotes={}`, status "feed unavailable — no new fills" and `ABSTAIN feed unavailable` decisions.
- Scout reports "0 of 5 fresh", Oracle sources show DNS failures, and the NEEDS headlines appear.
- No fabricated prices, and cash and equity stay at $100.

**GET endpoints**
- `/api/state`, `/api/messages`, `/api/messages/thread`, `/api/competition`, `/api/progress`, `/api/inference`, `/api/redteam`, `/api/reports`, `/api/reports/<day>`, `/api/news` and `/api/research` all return well-formed JSON or text.
- Input validation works:
  - `limit` values 0, 501, -1, `1e3` and empty return 400.
  - Unknown or empty sender, a lower-case sender, repeated parameters and a bad `decision` or thread `id` return 400.
  - An unknown thread id returns an empty list.
  - Report path traversal (`../app.py`, `%2e%2e%2f`), an invalid date and the `.md` suffix return 404.
  - Unknown paths, a trailing `/` and query strings on exact-match routes return 404.

**POST checks**
- Origin/Host checks correctly refuse a missing Origin, an evil Origin, `null`, a localhost/127 mismatch and DNS-rebinding hosts.
- Unknown POST paths return 404, and a body over 256 bytes returns 413.
- Confirmation is case- and whitespace-exact:
  - `resume`, `RESUME `, a list, a bare string, `{"confirm":["RESUME"]}` and `{}` return 400, and invalid JSON returns 400.
  - Extra keys alongside the correct confirmation are accepted.
  - The same rules apply to `NEW COMPANY`.

**Controls**
- Pause and resume flip `paused` and log events. The UI toggle label updates (checked through the 8080-Host proxy).
- Halt sets `halted` and the status; an `ABSTAIN` or no order occurs while halted. Release with `RESUME` works, and the UI prompt with a wrong phrase is refused.
- The staff meeting produces 10 messages and reports the emergency stop as Guardian's need. The daily report is written, listed and served.
- New company:
  - moves the DB to `archive/` (integrity_check ok, 12 ledger rows preserved) and clears the message bus;
  - the UI reloads to $100, cycle 0, with an empty message panel;
  - ledger history reseeds afterwards.

**Restart**
- `docker restart` preserves tick, cash, paused, `ledger_seq` and events. The meeting does not repeat the same day.

**Corrupt DB**
- GETs return 503 with `storage.error="file is not a database"`, and the UI shows the storage-unavailable banner. Halt returns 503.
- New company archives the corrupt file and the app recovers ("storage recovered after 7 failed attempts").

**Read-only data volume**
- Everything returns 503 cleanly. New company returns 503 with EROFS, and there is no crash.

**Direct function calls**
- Guardian with negative equity or cash, or a negative budget, refuses correctly. The drawdown latch and owner resume work.
- `cycle()` skips `step()` while halted.
- `ExecutionConfig` validation and quote freshness and crossed-book handling were read and behave as documented.

**Reduced motion**
- `prefers-reduced-motion` disables the BREAKING blink, the crawl, walking (teleport) and jumps.
- Keyboard: the canvas accepts arrow keys, the billboard accepts Enter and Space, and message lines can be focused and accept Enter.
