# Penny Protocol: security review (release rehearsal)

- **Reviewer role:** Security Engineer (report only; no repo files changed)
- **Target:** branch `claude/release-rehearsal`, commit `03b14d7`; image `penny-rehearsal:rc` (Python 3.15.3)
- **Date:** 2027-01-01
- **Live testing:** only `http://127.0.0.1:18080` (container `penny-rehearsal`). I sent no requests to port 8080 and did not touch `penny-protocol-penny-1` or its volume. Additional containers were throwaway `docker run --rm --network none --read-only --cap-drop ALL` runs of `penny-rehearsal:rc` with the repo mounted read-only. I did not mount the Docker socket.
- **Outbound checks:** run offline. I imported the validators and used mocked resolvers and transports. The only socket was a local listener on 127.0.0.1 acting as a proxy. The only external hosts contacted were PyPI (to install bandit and pip-audit) and pip-audit's vulnerability lookup.
- **Threat model:** one user on their own machine (docs/SECURITY-ARCHITECTURE.md). The realistic attackers are a malicious web page in the owner's browser, a hostile or compromised upstream feed, a hostile local model server, and supply-chain compromise.

## Summary

| Severity | Count | IDs |
|---|---|---|
| Critical | 0 | none |
| High | 0 | none |
| Medium | 1 | SEC-1 |
| Low | 9 | SEC-2 to SEC-10 |
| Informational | 11 | SEC-11 to SEC-21 |

**Paper-only boundary: holds.** There are no credentials, no authenticated endpoints, no order paths and no POST to any exchange. Outbound hosts are fixed code constants. The model's output cannot produce VERDICT, EXECUTION or PROPOSAL messages, and cannot reach the engine or Guardian. The most important weaknesses are elsewhere:
- **Browser-facing hardening (SEC-1 to SEC-3).** There are no anti-framing headers. Releasing a drawdown halt takes one click with no confirmation. GET requests do not check Host.
- **Guard tests that fail open or are easy to evade (SEC-8, SEC-10).**

No finding lets anyone move real money.

Raw evidence files are in `release-evidence/security/`:

| File | Contents |
|---|---|
| `bandit-ci-flags-py311.txt`, `bandit-full-low-py311.txt`, `bandit-full-incl-tests-tools-py311.json` | Valid Bandit runs |
| `bandit-ci-flags.txt`, `bandit-full-low.txt` | Bandit runs on Python 3.14, where every file was skipped (kept as evidence for SEC-8) |
| `pip-audit-ci-tools.txt` | pip-audit of the CI tools |
| `http-checks-1..6.txt`, `http-checks-slowclient.txt` | Live checks against 18080 |
| `ssrf-offline-py314.txt`, `offline-checks-2-py314.txt`, `offline-checks-py315-image.txt` | Offline SSRF and XML checks |
| `unittests-py315-image.txt`, `unittests-py315-deprecation-as-error.txt`, `unittests-py314-host.txt` | Unit test runs |
| `image-inspect.txt`, `image-filesystem.txt` | Image config, history and filesystem checks |
| `sbom-generated.cdx.json`, `sbom-vs-image.txt` | SBOM and its comparison with the image |
| `hygiene-test-gaps.txt` | Hygiene test evasion checks |
| `sqlite-append-only.txt` | Append-only trigger checks |

---

## Findings

### SEC-1 (Medium, CONFIRMED in code and headers; clickjacking THEORETICAL): Releasing a drawdown halt takes one unconfirmed POST

- **Where:**
  - `app.py:245-251`: `set_paused(s, False)` pops `risk_review` and resets `s['peak']=s['equity']`.
  - `app.py:329-332`: `/api/pause` and `/api/resume` need no body and no confirmation.
  - `engine.py:149-150`: the drawdown halt sets `paused=True` and `risk_review`.
- **Description:** Guardian's deterministic drawdown halt, a 10% fall from peak, is released by the same one-click `POST /api/resume` as an ordinary pause. Releasing it also resets the drawdown baseline. This is a risk-raising action. It contradicts the stated rule in `control()` (`app.py:254`: "Destructive or risk-raising actions need a typed confirmation phrase"), which is applied to `/api/resume-trading` and `/api/new-company` but not here. Because the dashboard can be framed (SEC-2), a malicious page can overlay the "Resume entries" button and get one click from the owner. The framed request carries `Origin: http://localhost:8080`, so the Origin/Host check lets it through.
- **Evidence:** `http-checks-6.txt`
  ```
  $ curl -X POST -H 'Host: localhost:8080' -H 'Origin: http://localhost:8080' http://127.0.0.1:18080/api/pause   -> {"ok":true} [200]
  $ curl -X POST ... /api/resume -> {"ok":true} [200]          # no body, no phrase
  ```
  `risk_review` was `None` on the rehearsal, so only the plain toggle was exercised and state was restored (`paused now: False`). The peak-reset branch is plain code at `app.py:248-250`.
- **Exploitability:** The owner must visit a hostile page and click inside it while a drawdown halt is active. Modern Chromium "Local Network Access" prompts may reduce framing of localhost. The money is paper only; the damage is to the integrity of the experiment's risk control.
- **Fix:** When `risk_review` is set, require a typed phrase in the body, for example `{"confirm":"REVIEWED"}`, or route the release through `CONFIRMATIONS`. Add SEC-2's headers. Add a test that `/api/resume` with a pending `risk_review` and no phrase returns 400.

### SEC-2 (Low, CONFIRMED): No CSP, anti-framing or other browser-hardening headers

- **Where:** `app.py:285` (`Handler.send` sets only `Content-Type`, `Content-Length`, `Cache-Control`, `X-Content-Type-Options`).
- **Evidence:** `http-checks-5.txt`
  ```
  $ curl -sS -D - -o /dev/null http://127.0.0.1:18080/ | grep -iE 'x-frame-options|content-security-policy|referrer-policy|cross-origin'
  NONE of X-Frame-Options / CSP / Referrer-Policy / COOP / CORP present
  ```
- **Exploitability:** Clickjacking of Pause/Resume (SEC-1), Emergency stop and Staff meeting. The confirmation prompts for release and new company are native `prompt()` dialogs and are harder to clickjack. There is no XSS sink today (see the XSS controls below), so the missing CSP is defence in depth only.
- **Fix:** Send the following on every response:
  - `X-Frame-Options: DENY`
  - `Content-Security-Policy: default-src 'none'; script-src 'sha256-<inline>'; style-src 'sha256-<inline>'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`. Alternatively, move the inline script and style into `/app.js` and `/app.css` and use `'self'`.
  - `Referrer-Policy: no-referrer`
  - `Cross-Origin-Opener-Policy: same-origin`
  - `Cross-Origin-Resource-Policy: same-origin`

  Add a test asserting these headers.

### SEC-3 (Low, CONFIRMED): GET APIs do not check the Host header, so DNS rebinding can read all game data

- **Where:** `app.py:294-323`. `route_get` has no `allowed_origin` or Host check. It is only applied in `route_post` (`app.py:326-328`).
- **Evidence:** `http-checks-5.txt`
  ```
  $ curl -H 'Host: evil.example:8080' http://127.0.0.1:18080/api/state      -> [200] 272738 bytes
  $ curl -H 'Host: evil.example:8080' .../api/research                      -> [200] {"enabled": true, "sources": {...}}
  ```
  With no rebinding, a cross-origin read is blocked: there is no `Access-Control-Allow-Origin` header.
- **Exploitability:** A page on `evil.example:8080` that rebinds to 127.0.0.1 can read `/api/state`, `/api/messages`, `/api/reports/*`, `/api/inference` (model name, last error) and `/api/research`. The data is paper-trading state, so confidentiality impact is low. The threat-model table says DNS rebinding is blocked, but only POSTs are protected.
- **Fix:** Check `Host in ('localhost:8080','127.0.0.1:8080')` for every method (in `do_GET` too) and return 421 or 403 otherwise. Add a GET case to `probe_control_origin` and to the tests.

### SEC-4 (Low, CONFIRMED; OOM extrapolation THEORETICAL): Slow clients can exhaust threads and memory

- **Where:**
  - `app.py:347`: `ThreadingHTTPServer` creates one thread per connection with no cap.
  - `Handler` has no `timeout`, so sockets block forever.
  - `compose.yaml` sets no `pids_limit`; the container's `pids.max` is 18997. `tmpfs: ["/tmp"]` has no size limit.
- **Evidence:** `http-checks-slowclient.txt`. I opened 300 connections that each sent a partial header and never finished it.
  ```
  before:                           VmRSS: 54444 kB Threads: 9
  300 partial-header connections:   VmRSS: 60576 kB Threads: 309
  after 45s idle: 300/300 still held open by server (no read timeout)
  legit request still served in 0.036s
  after close (+5s):                VmRSS: 100828 kB Threads: 9     # RSS not returned
  ```
- **Exploitability:** This needs a local process or another container on the Docker network. A web page cannot send partial headers, and browsers cap connections per host. Extrapolating, a few thousand such connections could push past the 256 MiB limit and trigger an OOM kill and restart. I did not push that far on the shared rehearsal. The worker thread and ledger would survive a restart.
- **Fix:**
  - In `Handler`, set `timeout = 10` (the stdlib applies it to the socket).
  - Cap concurrent connections with a `BoundedSemaphore`, for example 32, in a `ThreadingHTTPServer` subclass.
  - In compose, add `pids_limit: 128` and `tmpfs: ["/tmp:size=16m,noexec,nosuid"]`.

### SEC-5 (Low, CONFIRMED): `str.isdigit()` accepts non-ASCII digits, causing unhandled `ValueError`

- **Where:**
  - `app.py:75` (`limit.isdigit()` then `int(limit)`)
  - `app.py:334-335` (`Content-Length`)
  - `research.py:129` (feed `Content-Length`)
- **Description:** `'²'.isdigit()` is `True`, but `int('²')` raises. `'٣'` (Arabic-Indic 3) passes and parses.
- **Evidence:**
  - `http-checks-2.txt`, `http-checks-3.txt`, `http-checks-4.txt`:
    ```
    GET /api/messages?limit=%C2%B2           -> curl: (52) Empty reply from server
    POST ... Content-Length: \xb2            -> empty reply
    container log: File "/app/app.py", line 75, in messages_api / line 335, in route_post
                   ValueError: invalid literal for int() with base 10: '²'
    GET /api/messages?limit=%D9%A3           -> 200 (accepted as 3)
    ```
  - `offline-checks-2-py314.txt` (research):
    ```
    poll raised ValueError | sources attempted: 1 of 4 | fed failures recorded: 0
    ```
    A hostile `Content-Length` from the first feed escapes `https_get` (which catches only `OSError`/`HTTPException`) and `poll` (which catches only `ResearchError`). The remaining three sources are skipped and no backoff is recorded, so this repeats every 60 s.
- **Exploitability:** Any local client can trigger the request-level crash, but it only closes that one connection. The research variant needs a compromised pinned TLS feed host.
- **Fix:** Use `re.fullmatch(r'[0-9]{1,3}', limit)` and `re.fullmatch(r'[0-9]{1,6}', length)`, or `s.isascii() and s.isdigit()`. Also catch `ValueError` in `route_get`/`route_post` and return 400. In research, parse `Content-Length` with the same ASCII check and catch `Exception` per source in `poll()` so one source cannot starve the others. Add the `'²'` cases to `probe_api_parameters`.

### SEC-6 (Low, CONFIRMED offline; deployment THEORETICAL): The model adapter honours `http_proxy`, bypassing the local-only endpoint rule

- **Where:** `inference.py:88`. `build_opener(_NoRedirect)` includes urllib's default `ProxyHandler`, which reads `http_proxy`/`HTTP_PROXY` and ignores the validated address. A related issue is at `inference.py:73-80`: validation resolves the name once, and urllib resolves it again at connect time (a DNS TOCTOU).
- **Evidence:** `offline-checks-2-py314.txt`, also identical on 3.15
  ```
  proxy got: POST http://10.9.9.9:11434/api/chat HTTP/1.1 | body contains prompt: True
  ```
- **Exploitability:** This needs a proxy variable in the container environment. Docker injects these automatically when the owner's `~/.docker/config.json` has `proxies` set, which is common on corporate machines. The prompt then leaves the host through the proxy, which breaks the documented "prompts never leave the machine" property. The message-bus text is paper-trading data.
- **Fix:** Use `build_opener(ProxyHandler({}), _NoRedirect)`. Optionally connect to the vetted IP, as `research._PinnedHTTPSConnection` does. Add a test that sets `http_proxy` and asserts the proxy is not used.

### SEC-7 (Low, CONFIRMED offline): The XML DOCTYPE/ENTITY guard can be bypassed with UTF-16 or a long prologue

- **Where:** `research.py:183-187`. The guard is a byte search, `b"<!doctype" in body[:4096].lower() or b"<!entity" in body.lower()`.
- **Evidence:** `offline-checks-2-py314.txt`
  ```
  utf-8 DOCTYPE+ENTITY (baseline)          reject: DOCTYPE/ENTITY declarations are not accepted
  utf-16 DOCTYPE+ENTITY                    PARSED titles=['ENTITY-EXPANDED']
  DOCTYPE after 4 KiB comment, no ENTITY   PARSED titles=['T']
  utf-16 billion laughs: reject by malformed XML (expat amplification limit)   expat_2.11.0
  ```
- **Exploitability:** This needs a compromised or impersonated pinned feed host, which means defeating TLS. Residual controls still hold: expat 2.11's amplification limit stops entity bombs, ElementTree does not fetch external entities, and titles are cleaned and length-capped. The documented control is still weaker than described.
- **Fix:** Enforce structurally. Build `ET.XMLParser()` and set `parser.parser.StartDoctypeDeclHandler` and `EntityDeclHandler` to raise. This is encoding-independent, and `defusedxml` does the same. Alternatively, require a UTF-8 or no encoding declaration, reject any BOM other than UTF-8, and search the whole decoded text. Add UTF-16 and long-prologue cases to `tests/test_research.py`.

### SEC-8 (Low, CONFIRMED locally): Bandit SAST fails open on Python 3.14 and later

- **Where:** `.github/workflows/ci.yml:17-20` (`bandit==1.8.6 ... -q`).
- **Evidence:** `bandit-ci-flags.txt`, `bandit-full-low.txt`, on host Python 3.14.10
  ```
  ERROR Bandit internal error running: ... AttributeError: module 'ast' has no attribute 'Num'
  Files skipped (21): ./app.py (exception while scanning file) ... ./websocket_feed.py
  ci-flags exit=0        # -q output hides the errors; job would pass
  ```
  Re-run with a Python 3.11 interpreter (`bandit-*-py311.*`): 0 files skipped, CI gate exit 0. The full low-severity run found only expected items:
  - B405 `research.py:23` (ElementTree; mitigated as discussed in SEC-7)
  - B608 ×2 `storage.py:120,122` (f-string of constant column names; parameters are bound, so a false positive)
  - B311 `validation.py:127` (seeded bootstrap; not security use)
  - In tools and tests: B404/B603/B607 (subprocess) and B310 in `tools/capture-screenshots.py:27`
- **Exploitability:** No exposure today, because CI runs Python 3.13. If `setup-python` is bumped to match the 3.15 image (see SEC-9), SAST is silently disabled.
- **Fix:** Pin a Bandit release that supports the CI interpreter. Run with `-f json -o bandit.json` and fail the job when `errors` is non-empty or any file was skipped. Drop `-q`, or keep the summary visible.

### SEC-9 (Low, CONFIRMED): CI tests Python 3.13 but the image ships 3.15.3

- **Where:** `.github/workflows/ci.yml:14` and `screenshots.yml:22` use `python-version: '3.13'`. `Dockerfile:1` uses `python:3.15-slim@sha256:0f67aa50…`, which Dependabot bumped in #14. Dependabot's `docker` ecosystem does not update workflow `python-version`. `docs/DEVLOG.md:187` ("CI tests run on 3.13 to match the container") and `docs/HANDOFF.md:7` are now stale.
- **Implications:**
  - The security-relevant stdlib behaviour the app relies on changes between versions: `ipaddress.is_private`/`is_global` tables, `http.server` parsing and limits, `urllib` proxy and redirect handling, the bundled expat limits, and `ssl` defaults. CI never checks these on the shipped version.
  - Trivy scans the 3.15 image, but no unit test runs on it.
  - SAST breaks on ≥3.14 (SEC-8).
- **Evidence I gathered on 3.15:**
  - `unittests-py315-image.txt`: 252 tests ran inside `penny-rehearsal:rc` with no network and the repo read-only. 244 passed, 6 were skipped (node absent) and 2 errored only because `git` is not in the image (the hygiene tests call `git ls-files`). The same result holds with `-W error::DeprecationWarning`.
  - `unittests-py314-host.txt`: 252 passed on host 3.14.
  - All offline SSRF and XML results were byte-identical on 3.14 and 3.15.
- **Fix:** Set CI `python-version` to the image's minor version, or better, run the test suite inside the built image (`docker run --network none penny-protocol:ci python -m unittest`) so the tested runtime is the shipped one. Add a hygiene test asserting the two versions agree. Update the DEVLOG and HANDOFF.

### SEC-10 (Low, CONFIRMED): `tests/test_repo_hygiene.py` is easy to evade and narrow in scope

- **Where:** `tests/test_repo_hygiene.py:20-22`, `:40`, `:69-78`, `:80-85`.
- **Evidence:** `hygiene-test-gaps.txt`. I ran the test's own regexes against sample code. These were missed:
  - Split strings: `'/ord' + 'ers'`, `'CB-ACCESS-' + 'SIGN'`
  - A JWT bearer header (Coinbase Advanced Trade auth)
  - `hashlib.new('sha256', …)`
  - `__import__('sub'+'process')`, `importlib.import_module`, `os.execv`/`os.spawnlp`, `getattr(__builtins__,'ev'+'al')`, `compile()`, `pickle.loads`
  - `import ccxt`, `os.getenv('COINBASE_API_KEY')`

  Scope gaps:
  - Only `ROOT/*.py` is scanned. Subpackages, `web/index.html` and the Dockerfile `CMD` are not.
  - Nothing enforces "stdlib-only" imports. The SBOM's `"third-party-python-packages": "0"` is hardcoded.
  - The compose check is substring-based. A compose file with an extra `"0.0.0.0:8081:8080"` port, `network_mode: host`, `pid: host`, `cap_add: ["SYS_ADMIN"]` and a `/:/host` bind **passes**.
  - The SHA-pin test covers only `ci.yml`, not `screenshots.yml`, which has `contents: write`.
- **Exploitability:** A reviewer mistake or hostile PR could add a live-trading path without failing CI. Current code is clean: I checked by AST import scan (no non-stdlib imports), a literal URL inventory and a grep for `method=` (only `inference.py:86`).
- **Fix:** Make the checks structural:
  1. An AST import check against `sys.stdlib_module_names` plus local modules, over every non-test `.py` recursively.
  2. An exact set-equality allowlist of URL and host literals: `api.exchange.coinbase.com`, `ws-feed.exchange.coinbase.com` and the four RSS hosts.
  3. An AST ban on `eval`, `exec`, `compile`, `__import__`, `importlib`, `pickle`, `marshal`, `ctypes`, `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, `pty`, `subprocess`.
  4. `method=` and `data=` allowed only in `inference.py`.
  5. Compose parsed line by line with exact `ports` equality, and a ban on `network_mode`, `pid`, `ipc`, `cap_add`, `devices`, `privileged` and host-path binds.
  6. The pin test run over every workflow.
  7. A ban on `Authorization`/`Bearer`/`jwt` tokens in runtime code.

---

### SEC-11 (Info, CONFIRMED): The SBOM is an app-file manifest, not an image SBOM

- **Where:** `tools/sbom.py:16-45`.
- **Evidence:** `sbom-vs-image.txt`. 21 of 21 app files match the image's `/app` SHA-256 exactly, and the base digest is recorded. However, it lists none of the image's 88 Debian packages and not the CPython 3.15.3 runtime. `apt-get upgrade` (`Dockerfile:4`) changes those at every build, so the digest pin alone does not describe the shipped OS layer.
- **Also:** `third-party-python-packages` is a constant. `build(root)` ignores `root` for file paths, because `runtime_files` uses the global `ROOT`.
- **Fix:** Also emit an image SBOM in CI. trivy-action supports `format: cyclonedx`. Compute the third-party count from the AST check in SEC-10. Pass `root` through.

### SEC-12 (Info, CONFIRMED offline): Edge cases in the model adapter

- **Where:** `inference.py:64-80`, `:103`; `app.py:33-37`.
- **Evidence:** `ssrf-offline-py314.txt`, `offline-checks-2-py314.txt`
  - `http://10.0.0.1:99999` raises an unhandled `ValueError`. `configure_model` catches only `InferenceError`, so the app crashes at start-up instead of disabling the model:
    ```
    UNHANDLED at startup: ValueError Port out of range 0-65535
    ```
  - `http://@127.0.0.1` is accepted, because empty userinfo is falsy.
  - `0.0.0.0`, `[::]`, `192.0.0.8` and `198.18.0.1` are accepted as "private" (all local or non-routable, so acceptable).
  - Decimal, octal and hex loopback forms are accepted. They resolve to loopback, so this is consistent.
  - The model server controls the reported token counts. A negative `eval_count` drives the budget negative:
    ```
    tokens_last_hour after one call: -1000000000
    ```
  - Redirects are refused (`model endpoint redirects are refused`), credentials, paths and queries are rejected, and `[::ffff:8.8.8.8]` and public DNS answers are rejected.
- **Fix:** Catch `ValueError` around `parts.port`. Reject `'@' in netloc`. Clamp usage with `max(0, min(int(...), 10**6))`.

### SEC-13 (Info, CONFIRMED offline): The research address check allows NAT64 and multicast

- **Where:** `research.py:93-95` (`is_global`).
- **Evidence:** `64:ff9b::7f00:1` (NAT64 for 127.0.0.1) and `224.0.0.1` are ALLOWED. Loopback, RFC 1918, link-local, CGNAT, 6to4 and Teredo forms of private addresses, documentation ranges, `0.0.0.0`, `::` and IPv4-mapped forms are all rejected.
- **Exploitability:** Negligible. The pinned hosts are fixed, the connection verifies TLS for the real hostname, and on a NAT64 network the internal service would need a valid public certificate.
- **Fix (optional):** Also reject `64:ff9b::/96` when the embedded IPv4 is not global, and reject `is_multicast`.

### SEC-14 (Info, CONFIRMED offline): Headline cleaning re-creates markup, which is safe only while every sink stays `textContent`

- **Where:** `research.py:146`. `html.unescape` runs after the tags are stripped.
- **Evidence:**
  ```
  clean_text('&lt;img src=x onerror=alert(1)&gt; Fed holds rates') -> '<img src=x onerror=alert(1)> Fed holds rates'   flagged: False
  ```
  `<script>` is flagged by the tripwire.
- **XSS trace:** The text flows into research evidence and the Oracle message summary, then to `/api/messages`, `/api/news` and the reports. In `web/index.html`, `msgLine` (lines 358-361), `line` (357), `showNews`/`refreshNews` (379-381), the roster, league, badges and market tables all use `textContent`, `createTextNode` or `replaceChildren`. There is no `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `new Function` anywhere. Report links are built from a `DAY`-validated name with `encodeURIComponent`. Reports are served as `text/plain; charset=utf-8` with `nosniff`. Model summaries take the same `textContent` path: `<img src=x onerror=alert(1)>` was accepted as an ANALYSIS and is rendered inert.
- **Fix:** Unescape before stripping tags, then strip `<` and `>`. Add a test. SEC-2's CSP would backstop any future `innerHTML` regression.

### SEC-15 (Info, CONFIRMED offline): Append-only triggers do not cover `INSERT OR REPLACE`

- **Where:** `storage.py:57-64`.
- **Evidence:** `sqlite-append-only.txt`
  ```
  blocked: UPDATE ... -> ledger is append-only        blocked: DELETE ... -> ledger is append-only
  INSERT OR REPLACE (recursive_triggers off) rewrote row 1 -> {"pnl":"+500"}
  with recursive_triggers=ON: blocked -> ledger is append-only
  ```
  The app never issues REPLACE or DROP. All SQL is parameterized (`storage.py:88-105`, `:116-126`). The only f-string is constant column names, and `tail` is type-checked as an `int`.
- **Fix:** Run `PRAGMA recursive_triggers=ON` in `connect()`, or add `BEFORE INSERT` triggers rejecting an existing `sequence` or `record_id`. Document that the triggers guard against code defects, not against someone with file access. A hash chain would make tampering detectable.

### SEC-16 (Info, CONFIRMED): The Host allowlist hardcodes port 8080

- **Where:** `app.py:126`; port 8080 is also hardcoded at `app.py:347`.
- **Evidence:** `http-checks-1.txt`, case 5. On the rehearsal, which publishes on 18080, the dashboard's own same-origin POST (`Origin: http://127.0.0.1:18080`) gets 403. The check fails closed. The effect is functional (controls stop working when the port is remapped), not a vulnerability.
- **Fix:** Add a `PENNY_PUBLIC_PORT` setting used by both the bind and the allowlist.

### SEC-17 (Info, THEORETICAL): Installer integrity checks

- **Where:** `install.sh:23-27`.
  - The macOS download uses HTTPS only (`--proto '=https' --proto-redir '=https'`). `spctl --assess` confirms Gatekeeper acceptance, which any notarized Developer ID app passes, but does not check that the signer is Docker Inc. It then runs `sudo …/install`.
  - Linux uses distro packages with interactive `sudo`. It never adds the user to the `docker` group (good) and falls back to `sudo docker`.
  - `install.ps1:18`: `winget install --id Docker.DockerDesktop --exact --source winget`. winget verifies the manifest's installer hash. `ExecutionPolicy Bypass` applies to that process only.
  - The project ZIP from GitHub `main` (README) has no checksum or signature.
  - The readiness probes (`install.sh:78`, `install.ps1:52`) can be satisfied by any other service on :8080.
- **Fix:**
  - On macOS, before the `sudo` step, run `codesign --verify --deep --strict "$mount/Docker.app"` and require `TeamIdentifier=9BNSXJN65R`.
  - Publish tagged releases with SHA-256 sums.
  - Have the probe check a Penny-specific field in the `/api/state` response.

### SEC-18 (Info, THEORETICAL): Public REST responses are read without a size cap

- **Where:** `app.py:44-45`, `app.py:49` and `candles.py:45-47` call `json.load(r)` with no byte limit. The WebSocket client (1 MiB), research (1 MiB) and the model adapter (64 KiB) are all capped.
- **Exploitability:** Requires a compromised `api.exchange.coinbase.com` over verified TLS. The effect would be memory pressure in the 256 MiB container.
- **Fix:** Use `json.loads(r.read(MAX+1))` with a length check, for example 256 KiB for book and product responses and 2 MiB for candles.

### SEC-19 (Info): Third-party code runs with a write token in `screenshots.yml`

- **Where:** `.github/workflows/screenshots.yml:13-25`. The job has `permissions: contents: write`. Checkout runs with the default `persist-credentials: true`. It then runs `pip install playwright==1.55.0` without `--require-hashes` and `playwright install --with-deps`, which downloads browsers and installs apt packages with sudo.
- **Mitigating factors:** The job runs only on `main`, triggered manually or by pushes to two paths. pip-audit found no known vulnerabilities in `bandit==1.8.6` or `playwright==1.55.0` (`pip-audit-ci-tools.txt`).
- **Fix:** Capture the screenshots in a `contents: read` job and upload them as an artifact. Commit them in a second minimal job with no third-party code. Use hash-pinned requirements.

### SEC-20 (Info, CONFIRMED): Version disclosure and default error pages

- **Evidence:** Responses carry `Server: BaseHTTP Python/3.15.3`. Malformed requests get the stdlib HTML error page (`400 Bad request syntax ('BOGUS')`, 431, 501). Tracebacks go only to the container log, never to the client (`http-checks-2.txt`, `http-checks-3.txt`). `storage_failure` returns `str(exc)[:160]`, which may include a path.
- **Fix (optional):** Override `version_string()`, and set `error_content_type` to `text/plain`.

### SEC-21 (Info): The API listens on 0.0.0.0 inside the container

- **Where:** `Dockerfile:12` (`PENNY_BIND=0.0.0.0`). Compose publishes on 127.0.0.1 only, which was verified on the rehearsal (`127.0.0.1:18080->8080`).
- **Description:** Other containers on the same Docker network can reach `:8080` directly. Non-browser clients can forge Host and Origin, as shown in `http-checks-1.txt` case 7: forged headers get a 200. This is accepted as a residual risk in SECURITY-ARCHITECTURE.md for a single-user host.
- **Fix (optional):** Give the service an `internal` network when no model container is used.

---

## Controls verified as working

| Area | Control | Evidence |
|---|---|---|
| Paper-only | No non-stdlib imports in any runtime module; no credentials, `CB-ACCESS-*`, brokerage or order paths; only `inference.py:86` sends a non-GET request (POST to the validated local model) | AST import scan; URL literal inventory (Coinbase Exchange public REST and WebSocket, four RSS hosts); grep |
| Paper-only | Model output: VERDICT, EXECUTION and PROPOSAL rejected; extra keys (`verdict`) rejected; summaries over 280 characters or with control characters rejected; non-JSON rejected; evidence attached by code; origin forced to `model` | `ssrf-offline-py314.txt` "model output cannot escalate" |
| Paper-only | The engine and Guardian never read the bus. Research and model text reach only Oracle or Newton/Sage messages. `guardian.entry_check` is pure and deterministic | code review: `guardian.py`, `engine.py:202`, `protocol.py:139-142` |
| HTTP | POST requires an exact loopback Host plus matching Origin. Missing, `null`, evil, rebinding and mismatched origins all got 403 | `http-checks-1.txt` cases 2-6 |
| HTTP | Typed confirmations for `resume-trading` and `new-company`; non-dict JSON rejected; 256-byte body limit; negative and non-numeric Content-Length rejected; invalid JSON gets 400; unknown POST paths (including `/api/orders`) get 404 | `http-checks-1.txt` cases 8-13 |
| HTTP | Path traversal on `/api/reports/<day>`: `../`, `%2f`, `%2e%2e`, `%00`, `.md`, `//`, and a raw newline all got 404. The path is not URL-decoded and is checked against an ASCII-only `DAY` regex | `http-checks-2.txt` |
| HTTP | Query validation: out-of-range `limit`, unknown sender, repeated parameters, SQL-like `decision`, and extra parameters all got 400. The stdlib rejects more than 100 headers or header lines over 64 KiB with 431. PUT, DELETE, OPTIONS, TRACE and HEAD get 501 | `http-checks-2.txt`, `http-checks-3.txt` |
| HTTP | `nosniff` and `Cache-Control: no-store` on all app responses; no CORS headers | `http-checks-1.txt`, `http-checks-5.txt` |
| XSS | Every DOM sink uses `textContent` or `createTextNode`. No `innerHTML`, `eval` or external scripts. Report links use `encodeURIComponent` | grep of `web/index.html` |
| Outbound | Research: exact host allowlist (case-normalised), HTTPS on port 443 only, userinfo rejected, lookalike and trailing-dot hosts rejected, every resolved address must be global, connection pinned to the vetted IP, TLS `CERT_REQUIRED` and `check_hostname=True` with TLS 1.2 minimum, 3xx refused, content type allowlisted, 1 MiB cap on both declared and actual size | `ssrf-offline-py314.txt` |
| Outbound | Model endpoint: scheme, userinfo, path, query and fragment restrictions; public and IPv4-mapped public addresses rejected; link-local and metadata addresses rejected; redirects refused | `ssrf-offline-py314.txt`, `offline-checks-2-py314.txt` |
| Outbound | WebSocket: fixed `wss` host, default TLS verification, 16 KiB handshake cap, accept-key check, 1 MiB frame and message limits, masked server frames rejected, JSON-object-only messages, product allowlist, sequence checks | code review: `websocket_feed.py` |
| Container | Runs as uid 10001 with read-only root, `cap_drop ALL`, `no-new-privileges`, 256 MiB and 0.5 CPU limits, a named volume only, no Docker socket, loopback-only publish. pip, setuptools and wheel are absent. App files are root-owned and read-only to the app user | `docker inspect` output, `image-filesystem.txt` |
| Container | No secrets in image config, environment or history (only the upstream `PYTHON_SHA256`). No `.env`, key, `.git` or `.netrc` files in the image. Base image pinned by digest | `image-inspect.txt`, `image-filesystem.txt` |
| Supply chain | All CI actions pinned by 40-character SHA. Dependabot runs weekly for actions and docker. `contents: read` in CI. `persist-credentials: false` in CI. Bandit's CI gate is clean on a supported interpreter. pip-audit is clean for the CI tools | `ci.yml`, `bandit-ci-flags-py311.txt`, `pip-audit-ci-tools.txt` |
| SQLite | All statements parameterized; UPDATE and DELETE on `ledger` aborted by triggers | `sqlite-append-only.txt` |
| Tests | 252 of 252 pass on host 3.14. On image 3.15: 244 pass, 6 skipped (node), and 2 error only because `git` is absent | `unittests-*.txt` |

## Addendum: changes that appeared in the working tree during this review

These changes were made by another party and are uncommitted. I observed them with `git diff` after the review. I did not make or change them.

- **`.github/workflows/ci.yml`:** `python-version: '3.13'` changed to `'3.15'`.
- **`tests/test_repo_hygiene.py`:** adds `test_ci_tests_the_python_version_the_image_ships`. This addresses SEC-9.
- **`app.py`:** `/api/state` now drops `bars` (about 255 KB). This does not affect any finding. The line numbers cited above are from commit `03b14d7` and may be off by one after `app.py:296`.

**Impact on SEC-8 (now ACTIVE, not latent):**
- With CI on 3.15, the unchanged step `pip install bandit==1.8.6; bandit -q …` will hit the `ast.Num` error on every file, skip all 21 runtime files and exit 0. I reproduced this on 3.14 (`bandit-ci-flags.txt`), and `ast.Num` is also absent in 3.15.
- The SAST gate would pass while scanning nothing.
- Treat this as a release blocker for that change: bump Bandit to a release that supports 3.15 in the same PR, and make the job fail on any Bandit `errors` or skipped files.

## Notes and limitations

- I did not load the dashboard in a real browser, so the clickjacking in SEC-1 and SEC-2 and the browser-side DNS rebinding in SEC-3 are inferred from headers and code. I simulated the requests with curl.
- I stopped the slow-client test at 300 connections so I would not crash the shared rehearsal.
- I ran Bandit's valid pass on Python 3.11 (via uv), because no 3.13 interpreter was available offline and 1.8.6 cannot scan on 3.14 or later.
- I did not run Trivy locally. It runs only in CI, as documented.
- The rehearsal instance received my test requests: one staff meeting, one pause/resume pair, and malformed requests. These added journal events and error log entries to the rehearsal ledger only.
