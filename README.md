# Penny Protocol

A local-first paper-trading game: an eight-character trading office, a $100 simulated wallet, and public Coinbase market snapshots. The experiment is whether a strategy can produce net returns after modeled costs, not a promise of profit.

## Quick start — Windows, macOS or Linux

Penny Protocol runs entirely in a Docker container. You do **not** need Arch Linux,
Omarchy, a Linux desktop, Python, Node.js, Git, a Coinbase account or API keys.
Open the game in any modern desktop browser.

### 1. Download

[**Download Penny Protocol (ZIP)**](https://github.com/jordanistan/penny-protocol/archive/refs/heads/main.zip)

Extract the ZIP to a regular folder. Keep all the files together. You can also
clone this repository if you already use Git.

### 2. Install and launch

| Your computer | What to run |
| --- | --- |
| Windows | Double-click `install.cmd` in the extracted folder. |
| macOS (Apple silicon or Intel) | Open Terminal in the extracted folder and run `bash install.sh`. |
| Linux (including Omarchy) | Open a terminal in the extracted folder and run `bash install.sh`. |

The installer checks for Docker and Docker Compose, installs them if needed
(on supported platforms), starts the engine, builds the Penny Protocol image
and launches it. An installation may require administrator permissions,
internet access, first-run setup and/or a restart. If prompted, finish those
steps, then run the installer again. It won't reinstall a working Docker setup
or erase your game data.

- **Windows:** uses Windows Package Manager (winget) to install Docker Desktop.
  Enable hardware virtualization and the WSL 2 backend if Docker prompts you.
  You can run it entirely from Windows; no separate Linux distribution or Linux
  terminal is required. Select Linux containers, not Windows containers.
  [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/).
- **macOS:** downloads Docker Desktop for your processor from Docker's official
  site, verifies the app with Gatekeeper, installs and opens it. Review the
  Docker Desktop agreement and finish its first-run setup.
  [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/).
- **Linux:** uses supported distribution packages on Arch, Ubuntu/Debian with
  compatible Compose v2 packages, and Fedora. If your distro doesn't provide
  the needed packages, install [Docker Engine and Compose](https://docs.docker.com/engine/install/)
  manually and rerun. The installer may use sudo to access Docker; it does not
  add your user to the root-equivalent docker group.

Docker Desktop is free for eligible personal, educational and open-source use;
review [Docker's terms](https://www.docker.com/legal/docker-subscription-service-agreement/)
for commercial or organizational use. Windows/macOS run the Linux container in
Docker's managed virtual machine; you do not have to install a Linux OS yourself.

### 3. Play

Open [**http://localhost:8080**](http://localhost:8080).

Start with $100 in virtual money. The game polls public market data every 30
seconds and checks its trend rule once a day, so entries are rare and the
office can hold cash for weeks.
No real transactions occur. If market data is unavailable, the engine waits
rather than inventing prices. Optional model commentary requires a separately
configured local model; the game runs without one.

### See the game

![Penny Protocol trading office with virtual wallet and pixel-art employees](docs/screenshots/office.png)

*The office, wallet, news billboard and employee activity in a fresh paper-trading company.*

![Penny Protocol decision threads and strategy competition dashboard](docs/screenshots/dashboard.png)

*Decision evidence, strategy competition and company progress. Screenshots are
captured from the actual UI with a temporary ledger by the screenshot workflow;
market data may be unavailable in CI.*

### Already have Docker? Manual setup

From the project folder in PowerShell or Terminal:

```sh
docker compose up --build -d
```

Then open <http://localhost:8080>. Docker Desktop must be running on Windows
and macOS. Linux users without Docker socket access can prefix commands with
`sudo`.

### Everyday commands

Run these in the same project folder:

| Task | Command |
| --- | --- |
| Start or resume | `docker compose up -d` |
| See container status | `docker compose ps` |
| Watch logs (Ctrl+C to leave) | `docker compose logs -f penny` |
| Stop temporarily | `docker compose stop` |
| Stop and remove container (keep game data) | `docker compose down` |
| Rebuild after updating source files | `docker compose up --build -d` |

You can close the browser while the backend continues running, but your
computer and Docker must stay on. Your game ledger lives in a named Docker
volume. Keep using the same folder/project name to reconnect to it.
**Do not run `docker compose down -v` unless you intend to permanently delete
the ledger.** To start over, prefer **New company…** in the UI, which archives it.

### Troubleshooting

- **Docker not running:** open Docker Desktop (Windows/macOS); complete setup
  and wait for the engine. On Linux, check `sudo systemctl status docker`.
- **WSL or virtualization error:** follow Docker's Windows requirements above
  and restart if requested. Then rerun `install.cmd`.
- **Port 8080 already in use:** stop the conflicting service and rerun, or publish
  another host port: change `127.0.0.1:8080:8080` in `compose.yaml` to, say,
  `127.0.0.1:18080:8080` and set `PENNY_PUBLIC_PORT: "18080"` in the same file.
  Without `PENNY_PUBLIC_PORT` the server refuses the dashboard and its controls
  (including Emergency stop) on the new port with 403.
  This project intentionally binds only to localhost.
- **Build or network error:** check internet access (Docker image and Debian package
  downloads are needed on first build), then rerun the installer.
- **Blank page or stalled prices:** check `docker compose ps` and
  `docker compose logs -f penny`. Public Coinbase feed availability varies.
- **Updates:** back up your ledger before replacing files, keep the same folder
  name, then rebuild. No API keys are required.

For developers only, `python3 app.py` remains a native alternative (Python 3.12+
recommended; no third-party runtime Python dependencies). Stop with Ctrl+C.
Never run two processes against the same ledger.

## What is implemented

- **Office game:** a canvas pixel office with 11 rooms and 8 employees who move, meet, take breaks and speak only in response to real engine, research and model messages. Click to inspect evidence and reply threads. It also has company levels and achievements, a strategy leaderboard, and controls for staff meetings, pause, emergency stop and new company.
- **Agents:** structured messages with provenance, permissions enforced in code, opt-in research (Oracle) and an opt-in shared local model (reviewers only). See [Agent profiles](docs/AGENT-PROFILES.md).
- **Science:** eight isolated sandbox strategies with benchmarks, walk-forward validation, uncertainty intervals, calibration scoring, risk metrics and a promotion checklist.
- **Docs:** [Architecture](docs/ARCHITECTURE.md), [Strategies](docs/TRADING-STRATEGIES.md), [Research method](docs/QUANTITATIVE-RESEARCH.md), [Game design](docs/GAME-DESIGN.md), [Security architecture](docs/SECURITY-ARCHITECTURE.md), [Performance](docs/PERFORMANCE.md), [Testing](docs/TESTING.md), [Backlog](docs/BACKLOG.md), [Handoff](docs/HANDOFF.md).

### Foundations (v0.1 and Milestone 1)

- Persistent $100 paper wallet, simulated long-only buys/sells, Decimal accounting, equity curve and recent fills.
- Public Coinbase Exchange batched WebSocket ticker with heartbeat/sequence monitoring (BTC, ETH, SOL, LINK, AVAX against USD), plus public level-one book fallback and product-rule metadata. No account, API keys or authenticated endpoints. [WebSocket documentation](https://docs.cdp.coinbase.com/exchange/websocket-feed/overview).
- Eight employees are deterministic roles; the optional local model can only add reviewed commentary.
- No purchases, withdrawals, real order routes, leverage, or live-trading mode. Operator may pause new entries while exits continue.
- SQLite snapshot persistence, loopback-only Docker publishing, non-root runtime, read-only root filesystem, CPU and memory ceilings. Hidden tabs skip polling and canvas rendering.
- Transactional append-only SQLite records for decisions, simulated orders, fills and equity marks. Existing v0.1 databases migrate automatically.
- Unit tests and GitHub Actions CI configuration.

## Experimental strategy, not financial advice

**Slow trend rule** (owner decision 2026-12-30, [decision 0006](docs/decisions/0006-slow-trend-rule.md)). Once per UTC day, on hourly closes, the office holds up to three coins whose 28-day return is positive **and** whose price is above its 50-day average, ranked by 28-day return. A holding is sold at the next daily check once it fails either condition, or on any cycle if its net liquidation return reaches −15% (emergency stop). When nothing qualifies, it holds cash. Expect a few trades a month, and long stretches with none.

On startup the engine loads up to 52 days of public hourly candles (`candles.py`, fixed Coinbase Exchange host, no credentials) so it does not wait 50 days to act; afterwards live bid/ask mids extend the history. Candle closes are last-trade prices, so seeded and live bars differ slightly. Missing hours are never filled in: a coin without at least 90% of its 50-day window is not traded, and a held coin is never sold because history is missing.

Guardian (`guardian.entry_check`) still gates every entry: 10% of equity per position (minimum $5), three positions, 0.3% maximum spread, 10 entries a day, complete fresh feed, and halts at a 2% UTC-day loss or 10% drawdown from peak. **The drawdown halt latches:** it pauses new entries until you press *Review and resume entries…* and type `REVIEWED`, which counts as your review and measures drawdown from current equity again. Exits keep running during any halt, and positions can still lose money. The default model charges 0.6% fee and 0.1% adverse slippage per side on top of the quoted spread; these are conservative illustrative inputs, not your actual Coinbase pricing (`PENNY_FEE_RATE`, `PENNY_SLIPPAGE_RATE`, `PENNY_MAX_QUOTE_AGE`).

Historical study (2 years of public hourly candles, `tools/trend_backtest.py`): at 10% sizing this rule returned +5.9% in the 2025 development year and −7.7% in the 2026 holdout year, when BTC buy-and-hold returned +3.2% and −46.2%. It lost money in the holdout year and **did not beat cash**. This is a historical simulation, not a forecast.

Paper fills use observed best bid/ask size only, round prices and quantities conservatively to public product increments, enforce the public minimum notional, and leave unfilled quantity open as a partial fill. They do not assume unobserved deeper liquidity. Displayed equity still marks a whole position at the best bid with modeled costs and is therefore an estimate, not a guaranteed liquidation value. Tax and latency modeling remain out of scope. The wallet compounds by using current equity for sizing, not by forcing daily returns. No validated odds or claimed profitable edge.

The market adapter uses one small stdlib-only WebSocket thread and falls back to REST polling when all five fresh quotes are not available. Historical replay, out-of-sample validation, authentic multi-agent reasoning and news research are roadmap items. No risk-free strategy is assumed. Resource caps are configured, not measured usage.

## Backup and restore

Stop writes first (`docker compose stop`), then copy the database out of the volume:

```sh
docker compose cp penny:/app/data/penny.sqlite3 ./penny-backup.sqlite3   # backup
docker compose cp ./penny-backup.sqlite3 penny:/app/data/penny.sqlite3   # restore
docker compose start
```

For a portable, human-readable copy of the scientific record, export the append-only ledger as JSONL (`python3 storage.py --db penny-backup.sqlite3 > ledger.jsonl`). Archived companies live in `/app/data/archive/`.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Export the scientific ledger as sequence-ordered JSON Lines without changing it:

```sh
python3 storage.py --db data/penny.sqlite3 > penny-ledger.jsonl
```

## Employee messages

Each engine cycle's ledger records are translated into structured employee messages (see [Agent profiles](docs/AGENT-PROFILES.md)). Every message cites the ledger record it came from, and only deterministic code can produce Guardian verdicts or Ace executions. The office shows a **Decision threads** panel: click a desk to filter by employee, or click a message to trace its reply chain (for example Newton analysis → Guardian verdict → Ace fill). Read-only JSON is available at `/api/messages?sender=Guardian&decision=<ledger id>&limit=50` and `/api/messages/thread?id=<message id>`. The last 500 messages are kept in memory and rebuilt from the most recent 2,000 ledger records on restart.

## Optional research (Oracle)

Enabled in the supplied Compose configuration; disabled for native runs by default. Set `PENNY_RESEARCH: "0"` in `compose.yaml` to disable it (or `PENNY_RESEARCH=1` for `python3 app.py` to enable it). Oracle can read four fixed official feeds: Federal Reserve press releases, Coinbase Status incident history, the Ethereum Foundation blog and Bitcoin Core project news. Each source is fetched at most every 15 minutes. Items from the last 7 days appear as Oracle observations citing the article link and its publication time. Undated, future-dated, off-site or instruction-like items are counted and withheld. Research is informational only: it does not influence the trading engine or Guardian. Source health is at `/api/research`.

## Optional shared local model

Off by default. Set `PENNY_MODEL_URL` (for example `http://127.0.0.1:11434`) and `PENNY_MODEL` to an Ollama-compatible server you run yourself. The URL must resolve to a loopback or private-network address, so prompts never leave your machine or Docker network; anything else disables the model. All employees share one worker and one queue (4 pending tasks, extra tasks dropped), with a 20,000-token hourly budget and 120 output tokens per reply.

The model only comments. Newton reviews every Guardian approval; Sage reviews a rejection when its reason changes, at most once per 15 minutes. Replies appear in Decision threads labeled `model output`, carry the reviewed message's evidence, and must be a valid `ANALYSIS` or `CHALLENGE`. Model output can never approve, reject or execute trades, attach confidence, or reach the engine. Usage, latency, drops and rejected outputs are at `/api/inference`. A model running on the host is not reachable from the default container on `127.0.0.1`. Either run `python3 app.py` natively, or put the model in a Compose service on the same network and point `PENNY_MODEL_URL` at it.

## Company progression and safety controls

Levels follow the highest virtual equity reached and are never lost: The Garage ($100), The Startup ($250), The Trading Firm ($1,000), The Hedge Fund ($10,000), The Institution ($100,000), The Penny Empire ($1,000,000). These are game milestones, not expected returns. Each unlocks office items. Achievements reward discipline rather than activity: honest abstention during an outage, 1,000 cycles without trading, 100 Guardian rejections, a day with drawdown under 5%, capital preserved, and beating BTC buy-and-hold. Penny announces each one with ledger evidence. See `/api/progress`.

Safety controls (loopback browser origin only). Every request, including reads and the dashboard page itself, must name `localhost` or `127.0.0.1` on the published port (`PENNY_PUBLIC_PORT`, default 8080) in its `Host` header; anything else gets 403, which blocks DNS-rebinding pages:
- `POST /api/staff-meeting` has Penny hold a **staff meeting** (also automatic once per UTC day). Each employee reports their job, live status and needs, and Penny lists open items and staffing gaps. Nothing is changed automatically.
- `POST /api/pause` and `POST /api/resume` pause and resume new entries. While a latched drawdown halt awaits your review, `/api/resume` needs `{"confirm": "REVIEWED"}` (the dashboard asks you to type it).
- `POST /api/halt` engages an **emergency stop**: no simulated orders of any kind, main or sandbox, until released. Halting again while stopped changes nothing.
- `POST /api/resume-trading` with `{"confirm": "RESUME"}` releases it.
- `POST /api/new-company` with `{"confirm": "NEW COMPANY"}` starts a fresh $100 company. The previous database and its daily reports are moved to `data/archive/` under the same time stamp, never deleted. An engaged emergency stop stays engaged in the new company until released with `RESUME`.

## Strategy competition

Eight isolated $100 sandbox portfolios trade alongside the main wallet on the same fresh public quotes: cash, BTC buy-and-hold, BTC dollar-cost averaging ($10 every 120 observations), momentum, mean reversion, breakout, trend following and volatility squeeze. All use the same fee/slippage model and pass the same deterministic Guardian rules (`guardian.py`): 10% sizing, 3 positions, $5 minimum, 0.3% maximum spread, 2% daily-loss and 10% drawdown halts, 10 entries per day and a -2.5% stop. Sandboxes never touch the main wallet. `/api/competition` returns the leaderboard and, for each non-benchmark strategy, a promotion checklist. Eligibility requires 30 exits, 2,880 observations, beating cash and BTC buy-and-hold after fees, at most 15% drawdown, a profit factor above 1, and a walk-forward mean-return interval above zero. Even then promotion is never automatic: it needs your approval and a reviewed code change. Architect posts an hourly leaderboard report. Replay: `python3 competition.py market-quotes.jsonl`. Statistical arbitrage is not implemented, because it needs pair-selection research and cross-product data alignment that this replay format does not yet guarantee.

## Walk-forward validation

```sh
python3 validation.py market-quotes.jsonl --train-frames 2000 --test-frames 500
```

Splits replay data chronologically into rolling (or `--anchored`) windows. Each test window starts strictly after its training window and is replayed from a fresh $100. The report lists per-window return and drawdown, plus cross-window consistency: the positive fraction with a Wilson 95% interval and the mean return with a seeded bootstrap interval. Consistency is reported only with at least 3 windows. `validation.calibration_report` scores recorded probability forecasts (Brier, expected calibration error, reliability bins) once 30 have resolved. Results apply only to the supplied history.

## Performance and risk metrics

Summarize any ledger JSONL (the `storage.py` export or a replay `--ledger-output` file) without modifying it:

```sh
python3 metrics.py penny-ledger.jsonl --periods-per-year 1051200
```

The report includes total return, realized P&L, an unrealized P&L estimate (final estimated liquidation mark less realized P&L), net fees, turnover, average exposure, maximum drawdown, win rate, expectancy, profit factor and win/loss ratio. Sharpe and Sortino are reported only when `--periods-per-year` states how many equity marks make a year (1,051,200 for 30-second marks) and at least 30 period returns exist; otherwise they are marked unavailable with a reason. Undefined ratios are never reported as infinity or zero. All figures describe a simulation, not a trading edge.

## Deterministic historical replay

Replay accepts chronological JSON Lines supplied by the operator. Every record must contain `time` (timezone-aware ISO-8601), one allowlisted `product_id`, positive `bid`, `ask`, `bid_size`, `ask_size`, `base_increment`, `quote_increment`, and `min_notional`, a boolean `trading_enabled`, and a non-empty `source` describing the real dataset provenance. Records sharing a timestamp form one frame. Missing products or execution fields remain missing; they are never synthesized, and the normal risk gates still apply.

```sh
python3 replay.py market-quotes.jsonl --ledger-output replay-ledger.jsonl --fee-rate 0.006 --slippage-rate 0.001
```

The command prints a final paper-only summary including a $100 cash baseline and an equal-weight buy-and-hold baseline on the same complete timestamps. The buy-and-hold comparator uses the same modeled entry fee/slippage and estimated fee/slippage on liquidation; rejected allocations remain cash and are reported. `--ledger-output` must name a new file and streams the replay's decisions, simulated orders, fills and equity records without loading them all into memory. Replay results are simulations and do not demonstrate a trading edge.

See [Roadmap](docs/ROADMAP.md), [Agent instructions](AGENTS.md), [Security](SECURITY.md), and [Codex implementation prompt](docs/CODEX.md).

## News billboard

The *Penny News Network* billboard above the office rotates through short headlines (click it, or press Enter, for the next one). It uses the same data as the daily report, recomputed every 30 seconds:

- **BREAKING**: paper fills in the last hour, a failed Hex probe, or a trading stop;
- **LIVE / TODAY**: equity, the last 24 hours of decisions and closed trades, and the top reason for standing aside;
- **SANDBOX**: the leading strategy and how close any strategy is to qualifying;
- **SECURITY**, **NEEDS** (unmet needs from the latest staff meeting) and **STAFF** (busiest and quietest employee by distinct messages in 24 hours).

Headlines are computed by code (`news.py`), never written by a model. Missing data is shown as missing.

## Daily reports (Obsidian)

Penny writes one Markdown note per day, `data/reports/YYYY-MM-DD.md`, right after the daily staff meeting. The meeting and report happen at the first cycle of each UTC day: 6 PM US Central, 7 PM in summer. If the app was not running then, they happen at the first cycle after start-up that day. A restart later the same day writes no new note, because the day's meeting is remembered; use `POST /api/daily-report` to rewrite it.

Each note covers:
- the main company and the last 24 hours of decisions and paper fills;
- the strategy sandboxes and their promotion checks;
- Hex's last security sweep;
- the meeting minutes;
- each employee's latest findings.

Every figure comes from the ledger and the message board. The notes are generated by code, not written by a language model, and the employees cannot write files.

- **In the browser:** the *Daily reports* list on the dashboard, or `GET /api/reports` and `GET /api/reports/<date>`. To write today's note again on demand, use `POST /api/daily-report` (localhost only).
- **In Obsidian:** run `scripts/pull-reports.sh` while the container is running. It copies the notes into `docs/reports/` in the vault; that folder is git-ignored because it is runtime data.

