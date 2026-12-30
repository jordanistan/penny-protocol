"""Reproduce the 2026-12-30 strategy study on public Coinbase hourly candles (research only, never live).

    python3 tools/trend_backtest.py --cache data/candles        # fetches ~2 years on first run

Development = first half of the data, holdout = second half. Candidates were fixed before the holdout
was run; see docs/decisions/0006-slow-trend-rule.md. Costs per side: fee + slippage + an ASSUMED half-spread
(candles carry no bid/ask). Floats are fine here: this is a research estimate, not the ledger.
Results are historical simulations, not evidence of a future edge.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import COINS  # noqa: E402

FEE, SLIP, HALF_SPREAD = 0.006, 0.001, 0.0005


def simulate(close, want, lo, hi, frac, maxpos=3, every=24, warm=24 * 60, stop=None, cost=FEE + SLIP + HALF_SPREAD):
    """Daily rebalance into `want(i)` (ordered coins); optional fixed stop from cost. Returns summary dict."""
    cash, pos, curve, trades = 100.0, {}, [], []
    value = lambda i: cash + sum(q * close[c][i] * (1 - cost) for c, (q, _) in pos.items())
    for i in range(max(lo, warm), hi):
        exits = [c for c, (q, b) in pos.items() if stop and q * close[c][i] * (1 - cost) / b - 1 <= -stop]
        targets = want(i) if i % every == 0 else None
        if targets is not None:
            exits += [c for c in pos if c not in targets and c not in exits]
        for c in exits:
            q, b = pos.pop(c); v = q * close[c][i] * (1 - cost); trades.append(v / b - 1); cash += v
        if targets is not None:
            equity = value(i)
            for c in targets:
                if len(pos) >= maxpos: break
                if c in pos: continue
                b = min(equity * frac, cash)
                if b < 5: continue
                pos[c] = (b / (close[c][i] * (1 + cost)), b); cash -= b
        curve.append(value(i))
    peak = mdd = 0
    for v in curve:
        peak = max(peak, v); mdd = max(mdd, (peak - v) / peak)
    return {"return": curve[-1] / 100 - 1, "max_drawdown": mdd, "exits": len(trades),
            "win_rate": sum(t > 0 for t in trades) / len(trades) if trades else None}


def sma(xs, i, n): return sum(xs[i - n + 1:i + 1]) / n


def candidates(close):
    def dual(lb, n):
        lb, n = lb * 24, n * 24
        def want(i):
            ok = [(close[c][i] / close[c][i - lb] - 1, c) for c in COINS
                  if close[c][i] > sma(close[c], i, n) and close[c][i] > close[c][i - lb]]
            return [c for _, c in sorted(ok, reverse=True)]
        return want
    def above(n):
        return lambda i: [c for c in COINS if close[c][i] > sma(close[c], i, n * 24)]
    return {
        "hold BTC": (lambda i: ["BTC-USD"], 1.0, 1),
        "trend above SMA20d": (above(20), 1 / 3, 3), "trend above SMA50d": (above(50), 1 / 3, 3),
        "7d momentum + SMA20d": (dual(7, 20), 1 / 3, 3), "14d momentum + SMA50d": (dual(14, 50), 1 / 3, 3),
        "28d momentum + SMA50d (chosen)": (dual(28, 50), 1 / 3, 3),
        "28d momentum + SMA50d at 10% (live)": (dual(28, 50), 0.10, 3),
    }


def load(cache, days):
    from candles import fetch_hourly
    cache.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    series = {}
    for coin in COINS:
        path = cache / f"{coin}.json"
        if not path.exists():
            path.write_text(json.dumps(fetch_hourly(coin, now, hours=days * 24)))
        series[coin] = dict(json.loads(path.read_text()))
    times = sorted(set.intersection(*(set(s) for s in series.values())))
    return times, {c: [float(series[c][t]) for t in times] for c in COINS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, default=Path("data/candles"))
    parser.add_argument("--days", type=int, default=730)
    args = parser.parse_args(argv)
    times, close = load(args.cache, args.days)
    split = len(times) // 2
    for label, lo, hi in (("development", 0, split), ("holdout", split, len(times))):
        print(f"{label}: {times[max(lo, 24 * 60)][:10]} -> {times[hi - 1][:10]}")
        for name, (want, frac, maxpos) in candidates(close).items():
            r = simulate(close, want, lo, hi, frac, maxpos)
            print(f"  {name:38s} return {r['return']:+7.1%}  max drawdown {r['max_drawdown']:5.1%}  exits {r['exits']}")
    print("Historical simulation with an assumed spread; not evidence of a future edge.")


if __name__ == "__main__":
    main()
