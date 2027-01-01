"""Isolated sandbox portfolios competing on identical market observations.

Every strategy starts with $100 virtual USD, sees the same frames, pays the same
modeled fees/slippage through execution.py, and must pass the same Guardian
rules. Strategies only emit BUY/SELL requests; Guardian sizes and approves.
Failed strategies keep their records: a losing strategy is a research result.
State is plain JSON (Decimal strings) so it persists with the engine snapshot.
"""

import argparse
import json
import sys
from decimal import Decimal as D
from pathlib import Path

from engine import CLOCK_SKEW_SECONDS, COINS, sell_value
from execution import DEFAULT_CONFIG, buy_fill, sell_fill
from guardian import DEFAULT_LIMITS, entry_check, forced_exit
from metrics import trade_stats

HISTORY = 60
CURVE_POINTS = 288
CURVE_EVERY = 10
TRADES_KEPT = 200


def _mean(xs):
    return sum(xs, D(0)) / len(xs)


def _std(xs):
    m = _mean(xs)
    return (sum(((x - m) ** 2 for x in xs), D(0)) / len(xs)).sqrt()


class Strategy:
    name = "base"
    description = ""
    coins = COINS
    benchmark = False

    def signal(self, coin, mids, holding, memory):
        return None

    def budget(self, equity, cash, memory):
        return None  # Guardian default sizing


class Cash(Strategy):
    name, description, benchmark = "cash", "Holds $100 cash. Doing nothing is always allowed.", True


class BitcoinHold(Strategy):
    name, description, benchmark, coins = "btc_hold", "Buys BTC once with all cash and holds.", True, ("BTC-USD",)

    def signal(self, coin, mids, holding, memory):
        return "BUY" if not holding and not memory.get("bought") else None

    def budget(self, equity, cash, memory):
        return cash


class DollarCostAverage(Strategy):
    name, description, benchmark, coins = "dca", "Buys $10 of BTC every 120 observations.", True, ("BTC-USD",)
    every = 120

    def signal(self, coin, mids, holding, memory):
        return "BUY" if memory.get("observations", 0) % self.every == 1 else None

    def budget(self, equity, cash, memory):
        return D("10")


class Momentum(Strategy):
    name, description = "momentum", "Buys a 0.8% rise over 12 observations; exits when momentum turns negative."

    def signal(self, coin, mids, holding, memory):
        if len(mids) < 12:
            return None
        change = mids[-1] / mids[-12] - 1
        if not holding and change >= D("0.008"):
            return "BUY"
        if holding and change < 0:
            return "SELL"
        return None


class MeanReversion(Strategy):
    name, description = "mean_reversion", "Buys 2 standard deviations below the 20-observation mean; exits at the mean."

    def signal(self, coin, mids, holding, memory):
        if len(mids) < 20:
            return None
        window = mids[-20:]
        mean, sd = _mean(window), _std(window)
        if holding and mids[-1] >= mean:
            return "SELL"
        if not holding and sd > 0 and (mids[-1] - mean) / sd <= -2:
            return "BUY"
        return None


class Breakout(Strategy):
    name, description = "breakout", "Buys above the prior 20-observation high; exits below the prior 10-observation low."

    def signal(self, coin, mids, holding, memory):
        if len(mids) < 21:
            return None
        if not holding and mids[-1] > max(mids[-21:-1]):
            return "BUY"
        if holding and mids[-1] < min(mids[-11:-1]):
            return "SELL"
        return None


class TrendFollowing(Strategy):
    name, description = "trend", "Holds while the 5-observation average is above the 20-observation average."

    def signal(self, coin, mids, holding, memory):
        if len(mids) < 20:
            return None
        fast, slow = _mean(mids[-5:]), _mean(mids[-20:])
        if not holding and fast > slow:
            return "BUY"
        if holding and fast < slow:
            return "SELL"
        return None


class VolatilitySqueeze(Strategy):
    name, description = "volatility_squeeze", "Buys a new high after a quiet range under 0.5%; exits below the 20-observation mean."

    def signal(self, coin, mids, holding, memory):
        if len(mids) < 21:
            return None
        prior = mids[-21:-1]
        quiet = (max(prior) - min(prior)) / _mean(prior) < D("0.005")
        if not holding and quiet and mids[-1] > max(prior):
            return "BUY"
        if holding and mids[-1] < _mean(mids[-20:]):
            return "SELL"
        return None


STRATEGIES = (Cash(), BitcoinHold(), DollarCostAverage(), Momentum(), MeanReversion(), Breakout(),
              TrendFollowing(), VolatilitySqueeze())
BY_NAME = {s.name: s for s in STRATEGIES}


def new_sandbox(now_iso):
    return {"cash": "100", "equity": "100", "peak": "100", "day": now_iso[:10], "day_start": "100",
            "entries_today": 0, "positions": {}, "memory": {"observations": 0}, "fees": "0", "fills": 0,
            "pnls": [], "max_drawdown": "0", "curve": [], "rejections": {}, "started": now_iso}


def new_competition(now_iso, strategies=STRATEGIES):
    return {"history": {}, "ticks": 0, "sandboxes": {s.name: new_sandbox(now_iso) for s in strategies}}


def _equity(sb, quotes, config):
    value = D(sb["cash"])
    for coin, p in sb["positions"].items():
        bid = D(quotes[coin]["bid"]) if coin in quotes else D(p["last_bid"])
        value += sell_value(D(p["qty"]), bid, config)
    return value


def _step_sandbox(strategy, sb, comp, quotes, now_iso, config, limits, paused, risk_review=None):
    complete = len(quotes) == len(COINS)
    memory = sb["memory"]
    memory["observations"] = memory.get("observations", 0) + 1
    for coin, p in sb["positions"].items():
        if coin in quotes:
            p["last_bid"] = quotes[coin]["bid"]
    equity = _equity(sb, quotes, config)
    if sb["day"] != now_iso[:10]:
        sb.update(day=now_iso[:10], day_start=str(equity), entries_today=0)
    for coin, p in list(sb["positions"].items()):
        if coin not in quotes:
            continue  # never exit on a cached quote
        mids = [D(x) for x in comp["history"].get(coin, [])]
        net = sell_value(D(p["qty"]), D(quotes[coin]["bid"]), config) / D(p["cost"]) - 1
        if not (forced_exit(net, limits) or strategy.signal(coin, mids, True, memory) == "SELL"):
            continue
        fill = sell_fill(quotes[coin], D(p["qty"]), config)
        if not fill["filled"]:
            continue
        cost = D(p["cost"]) * fill["quantity"] / D(p["qty"])
        sb["pnls"] = (sb["pnls"] + [str(fill["cash_change"] - cost)])[-TRADES_KEPT:]
        sb["cash"] = str(D(sb["cash"]) + fill["cash_change"])
        sb["fees"] = str(D(sb["fees"]) + fill["fee"])
        sb["fills"] += 1
        remaining = D(p["qty"]) - fill["quantity"]
        if remaining > 0:
            p.update(qty=str(remaining), cost=str(D(p["cost"]) - cost))
        else:
            del sb["positions"][coin]
    equity = _equity(sb, quotes, config)
    for coin in strategy.coins:
        if coin not in quotes or coin in sb["positions"]:
            continue
        mids = [D(x) for x in comp["history"].get(coin, [])]
        if strategy.signal(coin, mids, False, memory) != "BUY":
            continue
        budget, reason = entry_check(equity, D(sb["cash"]), D(sb["peak"]), D(sb["day_start"]),
                                     len(sb["positions"]), sb["entries_today"], quotes[coin], complete, paused,
                                     limits, strategy.budget(equity, D(sb["cash"]), memory), risk_review=risk_review)
        fill = None if reason else buy_fill(quotes[coin], budget, config)
        if fill is not None and not fill["filled"]:
            reason = fill["reason"]
        if reason:
            sb["rejections"][reason] = sb["rejections"].get(reason, 0) + 1
            continue
        cost = -fill["cash_change"]
        sb["cash"] = str(D(sb["cash"]) - cost)
        sb["fees"] = str(D(sb["fees"]) + fill["fee"])
        sb["fills"] += 1
        sb["entries_today"] += 1
        sb["positions"][coin] = {"qty": str(fill["quantity"]), "cost": str(cost), "last_bid": quotes[coin]["bid"]}
        memory["bought"] = True
    equity = _equity(sb, quotes, config)
    peak = max(D(sb["peak"]), equity)
    sb.update(equity=str(equity), peak=str(peak),
              max_drawdown=str(max(D(sb["max_drawdown"]), (peak - equity) / peak)))
    if comp["ticks"] % CURVE_EVERY == 1:
        sb["curve"] = (sb["curve"] + [[now_iso, str(equity)]])[-CURVE_POINTS:]


def step_competition(comp, quotes, now_iso, config=DEFAULT_CONFIG, limits=DEFAULT_LIMITS, paused=False,
                     strategies=STRATEGIES, risk_review=None):
    """Advance every sandbox by one observation. `quotes` must already be fresh and validated."""
    comp["ticks"] += 1
    for coin, q in quotes.items():
        h = comp["history"].setdefault(coin, [])
        h.append(str((D(q["bid"]) + D(q["ask"])) / 2))
        del h[:-HISTORY]
    for strategy in strategies:
        sb = comp["sandboxes"].setdefault(strategy.name, new_sandbox(now_iso))
        _step_sandbox(strategy, sb, comp, quotes, now_iso, config, limits, paused, risk_review)


def leaderboard(comp, strategies=STRATEGIES):
    rows = []
    for strategy in strategies:
        sb = comp["sandboxes"].get(strategy.name)
        if sb is None:
            continue
        stats = trade_stats(sb["pnls"])
        rows.append({
            "strategy": strategy.name, "description": strategy.description, "benchmark": strategy.benchmark,
            "equity": sb["equity"], "total_return": str(D(sb["equity"]) / 100 - 1),
            "max_drawdown": sb["max_drawdown"], "fees": sb["fees"], "fills": sb["fills"],
            "open_positions": len(sb["positions"]), "exits": stats["exits"], "win_rate": stats["win_rate"],
            "profit_factor": stats["profit_factor"], "rejections": dict(sb["rejections"]),
            "observations": sb["memory"].get("observations", 0), "since": sb["started"],
        })
    return sorted(rows, key=lambda r: D(r["equity"]), reverse=True)


PROMOTION_RULES = {"min_exits": 30, "min_observations": 2880, "max_drawdown": D("0.15")}


def promotion_report(row, rows, out_of_sample=None, rules=PROMOTION_RULES):
    """Evidence checklist for promoting a sandbox strategy into the main portfolio.

    Eligibility never promotes anything by itself: promotion additionally needs
    the owner's explicit approval and a reviewed code change.
    `out_of_sample` is a walk-forward `consistency` dict from validation.py.
    """
    by_name = {r["strategy"]: r for r in rows}
    btc = by_name.get("btc_hold")
    pf = row["profit_factor"]["value"]
    ci = (out_of_sample or {}).get("mean_return_95ci")
    checks = [
        ("enough realized exits", row["exits"] >= rules["min_exits"], f'{row["exits"]} of {rules["min_exits"]}'),
        ("enough observations", row["observations"] >= rules["min_observations"],
         f'{row["observations"]} of {rules["min_observations"]}'),
        ("beats cash after fees", D(row["total_return"]) > 0, row["total_return"]),
        ("beats BTC buy-and-hold", btc is not None and D(row["total_return"]) > D(btc["total_return"]),
         btc["total_return"] if btc else "unavailable"),
        ("drawdown within limit", D(row["max_drawdown"]) <= rules["max_drawdown"], row["max_drawdown"]),
        ("profit factor above 1", pf is not None and D(pf) > 1, pf or row["profit_factor"]["reason"]),
        ("out-of-sample mean return interval above 0", bool(ci) and D(ci[0]) > 0,
         ci or "no walk-forward evidence supplied"),
    ]
    return {"strategy": row["strategy"], "eligible": (not row["benchmark"]) and all(ok for _, ok, _ in checks),
            "benchmark": row["benchmark"],
            "checks": [{"check": name, "passed": ok, "observed": str(value) if not isinstance(value, list) else value}
                       for name, ok, value in checks],
            "requires": "owner approval and a reviewed code change; never automatic"}


def fresh_quotes(quotes, now, config=DEFAULT_CONFIG):
    """Same freshness rule as the engine: -CLOCK_SKEW_SECONDS <= age <= max_quote_age."""
    from datetime import datetime, timezone
    fresh = {}
    for coin, q in quotes.items():
        try:
            observed = datetime.fromisoformat(q["time"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if observed.tzinfo is None:
            continue
        age = (now - observed.astimezone(timezone.utc)).total_seconds()
        if -CLOCK_SKEW_SECONDS <= age <= config.max_quote_age_seconds:
            fresh[coin] = q
    return fresh


def run_competition(frames, config=DEFAULT_CONFIG, limits=DEFAULT_LIMITS):
    comp = None
    for frame in frames:
        now_iso = frame.time.isoformat()
        comp = comp or new_competition(now_iso)
        step_competition(comp, frame.quotes, now_iso, config, limits)
    return comp


def main(argv=None):
    from replay import read_frames
    parser = argparse.ArgumentParser(description="Run all sandbox strategies on replay data")
    parser.add_argument("input", type=Path)
    args = parser.parse_args(argv)
    comp = run_competition(read_frames(args.input))
    if comp is None:
        raise SystemExit("no frames")
    json.dump({"leaderboard": leaderboard(comp),
               "disclaimer": "Paper simulation on operator-supplied data; not evidence of a future edge."},
              sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
