"""Guardian: deterministic risk rules for sandbox portfolios.

Pure functions over Decimal state. Strategies and language models can only
*request* entries; these checks decide. Exits are never blocked.
"""

from dataclasses import dataclass
from decimal import Decimal as D


@dataclass(frozen=True)
class RiskLimits:
    position_fraction: D = D("0.10")    # of current equity per entry
    max_positions: int = 3
    min_order: D = D("5")
    max_spread: D = D("0.003")
    daily_loss_halt: D = D("0.02")
    drawdown_halt: D = D("0.10")
    stop_loss: D = D("-0.025")           # net liquidation return forcing an exit
    max_entries_per_day: int = 10        # prevents churning


DEFAULT_LIMITS = RiskLimits()


def quote_problem(quote):
    """Why a quote cannot be traded on, or None. Never raises.

    The feed parsers already reject these quotes; this check makes the risk gate and the
    engine safe on their own (defence in depth, found by Hex's red-team sweep)."""
    try:
        bid, ask = D(str(quote["bid"])), D(str(quote["ask"]))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return "unreadable price"
    if not (bid.is_finite() and ask.is_finite()):
        return "non-finite price"
    if bid <= 0 or ask <= 0:
        return "non-positive price"
    if bid > ask:
        return "crossed book"
    return None


def entry_check(equity, cash, peak, day_start, positions, entries_today, quote, complete_feed, paused,
                limits=DEFAULT_LIMITS, budget=None, risk_review=None):
    """Return (approved_budget, None) or (None, reason). Order of checks is fixed.

    `risk_review` is the latched drawdown-halt note: it pauses entries too, but the ledger must
    not blame the operator for it."""
    if risk_review:
        return None, f"drawdown halt: owner review pending ({risk_review})"
    if paused:
        return None, "operator paused entries"
    if not complete_feed:
        return None, "incomplete feed"
    problem = quote_problem(quote)
    if problem:
        return None, f"invalid quote: {problem}"
    if equity <= day_start * (1 - limits.daily_loss_halt):
        return None, "daily loss halt"
    if equity <= peak * (1 - limits.drawdown_halt):
        return None, "drawdown halt"
    if positions >= limits.max_positions:
        return None, "position limit"
    if entries_today >= limits.max_entries_per_day:
        return None, "daily entry limit"
    bid, ask = D(quote["bid"]), D(quote["ask"])
    if ask / bid - 1 > limits.max_spread:
        return None, "spread too wide"
    size = min(equity * limits.position_fraction if budget is None else budget, cash)
    if size < limits.min_order:
        return None, f"order below ${limits.min_order}"
    return size, None


def forced_exit(net_return, limits=DEFAULT_LIMITS):
    return net_return <= limits.stop_loss
