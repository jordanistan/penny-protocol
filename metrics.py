"""Deterministic Decimal performance and risk metrics for paper ledgers.

Every metric is computed only from recorded equity marks and fills. When the
sample is too small or a ratio is undefined, the metric is reported as
unavailable with a reason; no value is estimated, interpolated or invented.
Results describe a simulation and do not demonstrate a trading edge.
"""

import argparse
import json
import sys
from decimal import Decimal as D, InvalidOperation
from pathlib import Path

INITIAL_CAPITAL = D("100")
MIN_RATIO_SAMPLES = 30
MAX_LINE_BYTES = 1_048_576


def dec(value, name="value"):
    try:
        result = D(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def unavailable(reason, samples=0):
    return {"value": None, "samples": samples, "reason": reason}


def available(value, samples):
    return {"value": str(value), "samples": samples, "reason": None}


def compound(start, returns):
    """B(n) = B(0) * product(1 + r(i)) using realized returns only."""
    balance = dec(start, "start")
    for r in returns:
        r = dec(r, "return")
        if r < -1:
            raise ValueError("a period return cannot be below -100%")
        balance *= 1 + r
    return balance


def period_returns(values):
    values = [dec(v, "equity") for v in values]
    if any(v <= 0 for v in values):
        raise ValueError("equity marks must be positive to compute returns")
    return [b / a - 1 for a, b in zip(values, values[1:])]


def max_drawdown(points):
    """points: sequence of (time, equity). Peak-to-trough loss as a fraction."""
    peak_value = peak_time = None
    worst = {"fraction": D(0), "amount": D(0), "peak_time": None, "trough_time": None}
    for time, value in points:
        value = dec(value, "equity")
        if peak_value is None or value > peak_value:
            peak_value, peak_time = value, time
            continue
        amount = peak_value - value
        fraction = amount / peak_value if peak_value > 0 else D(0)
        if fraction > worst["fraction"]:
            worst = {"fraction": fraction, "amount": amount, "peak_time": peak_time, "trough_time": time}
    return {k: (str(v) if isinstance(v, D) else v) for k, v in worst.items()}


def _mean(xs):
    return sum(xs, D(0)) / len(xs)


def sharpe(returns, periods_per_year, risk_free_per_period=D(0), min_samples=MIN_RATIO_SAMPLES):
    returns = [dec(r, "return") for r in returns]
    n = len(returns)
    if n < max(2, min_samples):
        return unavailable(f"needs at least {max(2, min_samples)} period returns", n)
    excess = [r - dec(risk_free_per_period, "risk-free rate") for r in returns]
    mean = _mean(excess)
    variance = sum(((x - mean) ** 2 for x in excess), D(0)) / (n - 1)
    if variance == 0:
        return unavailable("return standard deviation is zero", n)
    return available(mean / variance.sqrt() * dec(periods_per_year, "periods per year").sqrt(), n)


def sortino(returns, periods_per_year, target_per_period=D(0), min_samples=MIN_RATIO_SAMPLES):
    returns = [dec(r, "return") for r in returns]
    n = len(returns)
    if n < max(2, min_samples):
        return unavailable(f"needs at least {max(2, min_samples)} period returns", n)
    target = dec(target_per_period, "target return")
    downside = sum((min(r - target, D(0)) ** 2 for r in returns), D(0)) / n
    if downside == 0:
        return unavailable("no downside deviation observed", n)
    return available((_mean(returns) - target) / downside.sqrt() * dec(periods_per_year, "periods per year").sqrt(), n)


def trade_stats(pnls):
    """Statistics over realized (closed or partially closed) paper exits."""
    pnls = [dec(p, "pnl") for p in pnls]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    gross_profit = sum(wins, D(0))
    gross_loss = -sum(losses, D(0))
    n = len(pnls)
    result = {
        "exits": n,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": n - len(wins) - len(losses),
        "gross_profit": str(gross_profit),
        "gross_loss": str(gross_loss),
        "realized_pnl": str(gross_profit - gross_loss),
    }
    result["win_rate"] = available(D(len(wins)) / n, n) if n else unavailable("no realized exits")
    result["expectancy"] = available((gross_profit - gross_loss) / n, n) if n else unavailable("no realized exits")
    result["profit_factor"] = (
        available(gross_profit / gross_loss, n) if gross_loss > 0 else unavailable("no losing exits", n)
    )
    result["win_loss_ratio"] = (
        available(_mean(wins) / (gross_loss / len(losses)), n)
        if wins and losses else unavailable("needs at least one win and one loss", n)
    )
    return result


def expected_value(p_win, gain, loss, costs=D(0)):
    """EV = p*gain - (1-p)*loss - costs. The probability must be supplied by a
    calibrated estimate; this function never derives one."""
    p, gain, loss, costs = dec(p_win, "probability"), dec(gain, "gain"), dec(loss, "loss"), dec(costs, "costs")
    if not D(0) <= p <= D(1):
        raise ValueError("probability must be between 0 and 1")
    if gain < 0 or loss < 0 or costs < 0:
        raise ValueError("gain, loss and costs must be non-negative magnitudes")
    return p * gain - (1 - p) * loss - costs


def summarize_ledger(records, initial_capital=INITIAL_CAPITAL, periods_per_year=None):
    """Summarize ledger records (storage export or replay output) in sequence order.

    Sharpe and Sortino are only reported when the caller states how many equity
    marks make a year, because engine cycles are not guaranteed to be evenly spaced.
    """
    initial_capital = dec(initial_capital, "initial capital")
    if initial_capital <= 0:
        raise ValueError("initial capital must be positive")
    marks, realized, fees, notional = [], [], D(0), D(0)
    fills = buys = sells = partial = 0
    exposures = []
    last_sequence = None
    for record in records:
        sequence = record.get("sequence")
        if last_sequence is not None and (not isinstance(sequence, int) or sequence <= last_sequence):
            raise ValueError("ledger records must be in increasing sequence order")
        last_sequence = sequence
        kind, payload = record.get("kind"), record.get("payload") or {}
        if kind == "equity":
            value, cash = dec(payload["equity"], "equity"), dec(payload["cash"], "cash")
            marks.append((record.get("occurred_at"), value))
            exposures.append((value - cash) / value if value > 0 else D(0))
        elif kind == "fill":
            fills += 1
            fees += dec(payload.get("fee", 0), "fee")
            notional += dec(payload.get("gross", 0), "gross")
            if payload.get("status") == "PARTIAL":
                partial += 1
            if payload.get("side") == "BUY":
                buys += 1
            elif payload.get("side") == "SELL":
                sells += 1
                realized.append(dec(payload["pnl"], "pnl"))
    report = {
        "paper_only": True,
        "initial_capital": str(initial_capital),
        "equity_marks": len(marks),
        "fills": {"total": fills, "buys": buys, "sells": sells, "partial": partial},
        "net_fees": str(fees),
        "trades": trade_stats(realized),
        "disclaimer": "Simulated paper results; not evidence of a trading edge.",
    }
    if not marks:
        report["status"] = "no equity marks recorded"
        return report
    final = marks[-1][1]
    realized_pnl = sum(realized, D(0))
    average_equity = _mean([v for _, v in marks])
    returns = period_returns([initial_capital] + [v for _, v in marks])
    report.update(
        status="ok",
        start_time=marks[0][0],
        end_time=marks[-1][0],
        final_equity=str(final),
        total_return=str(final / initial_capital - 1),
        realized_pnl=str(realized_pnl),
        # Estimated liquidation mark less realized P&L; not a guaranteed value.
        unrealized_pnl_estimate=str(final - initial_capital - realized_pnl),
        max_drawdown=max_drawdown([("initial", initial_capital)] + marks),
        average_exposure=str(_mean(exposures)),
        turnover=str(notional / average_equity) if average_equity > 0 else None,
    )
    if periods_per_year is None:
        reason = "periods_per_year not stated; equity marks may be unevenly spaced"
        report["sharpe"] = unavailable(reason, len(returns))
        report["sortino"] = unavailable(reason, len(returns))
    else:
        if dec(periods_per_year, "periods per year") <= 0:
            raise ValueError("periods per year must be positive")
        report["sharpe"] = sharpe(returns, periods_per_year)
        report["sortino"] = sortino(returns, periods_per_year)
    return report


def read_jsonl(handle):
    for number, line in enumerate(handle, 1):
        if len(line) > MAX_LINE_BYTES:
            raise ValueError(f"line {number} exceeds {MAX_LINE_BYTES} bytes")
        if line.strip():
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError(f"line {number} is not a JSON object")
            yield record


def main(argv=None):
    parser = argparse.ArgumentParser(description="Summarize a Penny Protocol paper ledger (JSONL)")
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--initial-capital", default=str(INITIAL_CAPITAL))
    parser.add_argument("--periods-per-year", default=None,
                        help="equity marks per year, required for Sharpe/Sortino")
    args = parser.parse_args(argv)
    with args.ledger.open(encoding="utf-8") as handle:
        report = summarize_ledger(read_jsonl(handle), args.initial_capital, args.periods_per_year)
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
