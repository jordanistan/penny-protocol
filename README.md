# Penny Protocol

A local-first paper-trading game: an eight-character trading office, a $100 simulated wallet, and public Coinbase market snapshots. The experiment is whether a strategy can produce net returns after modeled costs, not a promise of profit.

## Run on Omarchy / Linux

Install Docker with the Compose plugin, then:

```sh
docker compose up --build -d
```

Open <http://localhost:8080>. The container polls every 30 seconds; allow about six minutes of observations before a potential entry. The browser can be closed without stopping the backend. `docker compose logs -f` shows service logs. `docker compose down` stops it while preserving the ledger; `docker compose down -v` irreversibly resets the virtual wallet. Alternatively run `python3 app.py` from this directory (Python 3.12 recommended); no third-party Python packages are required. Stop the native server with Ctrl+C. Do not run multiple processes against the same ledger.

## Implemented in v0.1

- Persistent $100 paper wallet, simulated long-only buys/sells, Decimal accounting, equity curve and recent fills.
- Public Coinbase Exchange REST ticker (BTC, ETH, SOL, LINK, AVAX against USD). No account, API keys or authenticated endpoints. [Ticker documentation](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-ticker).
- Eight named **rule-based roles**, animated desks, and live event messages tied to actual engine activity. These are not independent LLM agents yet.
- No purchases, withdrawals, real order routes, leverage, or live-trading mode. Operator may pause new entries while exits continue.
- SQLite snapshot persistence, loopback-only Docker publishing, non-root runtime, read-only root filesystem, CPU and memory ceilings. Hidden tabs skip refresh and pause CSS character animation.
- Transactional append-only SQLite records for decisions, simulated orders, fills and equity marks. Existing v0.1 databases migrate automatically.
- Unit tests and GitHub Actions CI configuration.

## Experimental strategy, not financial advice

A 12-sample momentum threshold of 0.8%, maximum quoted spread 0.3%, 10% of equity per position (minimum $5), maximum three concurrent positions. The engine assumes 0.6% fee and 0.1% slippage per side in addition to the quoted spread; these are illustrative values, not actual Coinbase account pricing. It attempts exits at +3% or -2.5% net liquidation return, or 60 engine cycles. Stops are not guaranteed. Entry halts on incomplete data, 2% UTC-day loss or 10% peak-to-current equity drawdown. Current positions can still lose money during a halt. Missing quotes are not used for fills; displayed equity may use cached marks and is only an estimate. No order-book depth, exchange precision constraints, partial fills or tax modeling yet. The wallet compounds by using current equity for sizing, not by forcing daily returns. No validated odds or claimed profitable edge.

The starter polls rather than streams to keep dependencies and resource consumption low. Full market WebSocket, replay, out-of-sample validation, authentic multi-agent reasoning and news research are roadmap items. No risk-free strategy is assumed. Limited to recent events/trades/curve points in the snapshot; append-only ledger is a planned upgrade. Resource caps are configured, not measured usage.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Export the scientific ledger as sequence-ordered JSON Lines without changing it:

```sh
python3 storage.py --db data/penny.sqlite3 > penny-ledger.jsonl
```

See [Roadmap](docs/ROADMAP.md), [Agent instructions](AGENTS.md), [Security](SECURITY.md), and [Codex implementation prompt](docs/CODEX.md).
