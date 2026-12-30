# 0006 Main wallet runs the slow trend rule
Status: accepted by the owner on 2026-12-30, for the 2027 company.

**Context.** The 30-second momentum rule lost $7.56 (−7.56%) over 61 paper round trips from 2026-12-13 to 2026-12-24, with 2 winners. At ~1.4% modeled round-trip cost, moves over a few minutes rarely pay for themselves. Every active sandbox strategy also lost $8–10, almost all of it fees; cash led the leaderboard.

**Study.** Two years of public Coinbase hourly candles (2024-12-30 to 2026-12-30), 5 coins. Costs: 0.6% fee + 0.1% slippage + an assumed 0.05% half-spread per side. The candidate families were fixed before running, and the first year was used to choose. One candidate (28-day momentum + 50-day average filter) was chosen before the holdout year was run once. Reproduce with `python3 tools/trend_backtest.py`.

| | 2025 (development) | 2026 (holdout) |
|---|---|---|
| Cash | 0.0% | 0.0% |
| BTC buy-and-hold | +3.2% (max DD 34.9%) | −46.2% (max DD 57.8%) |
| Chosen rule, 33%/position | +15.7% (18.1%) | −25.2% (41.0%) |
| **Chosen rule, 10%/position (adopted)** | **+5.9% (6.6%)** | **−7.7% (14.5%)** |
| 7-day signals (fastest tested) | −34.2% | −43.4% |

The engine itself, run hourly through the holdout year, made the same 41 round trips and returned −7.1% with halts disabled. With the real limits it returned −8.2% and stopped at the latched 10% drawdown halt, waiting for the owner.

**Decision.** The owner chose the slow trend rule at 10% per position, knowing it lost money in the holdout year and fails the promotion checklist's "beats cash" check. The robust finding is narrower than "this makes money": slower rules lost far less to costs in both years, and the trend filter avoided most of a 46% decline. There is no claimed edge.

**Consequences.** Few trades; on 2026-12-30 no coin qualifies, so the office starts in cash. The drawdown halt now latches until the owner resumes. History is seeded from public candles at startup and never interpolated.
