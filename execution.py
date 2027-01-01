"""Deterministic, conservative paper-fill calculations."""

from dataclasses import dataclass
from decimal import Decimal as D, InvalidOperation, ROUND_DOWN, ROUND_UP


@dataclass(frozen=True)
class ExecutionConfig:
    fee_rate: D = D("0.006")
    slippage_rate: D = D("0.001")
    max_quote_age_seconds: int = 90

    def __post_init__(self):
        try:
            fee = D(str(self.fee_rate))
            slippage = D(str(self.slippage_rate))
            max_age = int(self.max_quote_age_seconds)
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("execution configuration must be numeric") from exc
        if not D(0) <= fee < D(1):
            raise ValueError("fee rate must be at least 0 and below 1")
        if not D(0) <= slippage < D(1):
            raise ValueError("slippage rate must be at least 0 and below 1")
        if max_age <= 0:
            raise ValueError("maximum quote age must be positive")
        object.__setattr__(self, "fee_rate", fee)
        object.__setattr__(self, "slippage_rate", slippage)
        object.__setattr__(self, "max_quote_age_seconds", max_age)


DEFAULT_CONFIG = ExecutionConfig()
EXECUTION_FIELDS = ("bid_size", "ask_size", "base_increment", "quote_increment", "min_notional")


def round_down(value, increment):
    return (value / increment).to_integral_value(rounding=ROUND_DOWN) * increment


def rounded_price(value, increment, side):
    rounding = ROUND_UP if side == "BUY" else ROUND_DOWN
    return (value / increment).to_integral_value(rounding=rounding) * increment


def rules_available(market):
    missing = [name for name in EXECUTION_FIELDS if name not in market]
    if missing:
        return False, "missing market depth or product rules"
    if market.get("trading_enabled") is not True:
        return False, "product is not enabled for market fills"
    values = {name: D(str(market[name])) for name in EXECUTION_FIELDS}
    if any(not value.is_finite() or value <= 0 for value in values.values()):
        return False, "invalid market depth or product rules"
    return True, values


def buy_fill(market, budget, config=DEFAULT_CONFIG):
    available, values = rules_available(market)
    if not available:
        return {"filled": False, "reason": values}
    ask = D(market["ask"])
    execution_price = rounded_price(ask * (1 + config.slippage_rate), values["quote_increment"], "BUY")
    requested = round_down(D(budget) / (execution_price * (1 + config.fee_rate)), values["base_increment"])
    quantity = round_down(min(requested, values["ask_size"]), values["base_increment"])
    gross = quantity * execution_price
    # Check the filled value, not the budget: thin top-of-book depth must not create unsellable dust.
    if quantity <= 0 or D(budget) < values["min_notional"] or gross < values["min_notional"]:
        return {"filled": False, "reason": "fill is below product minimum"}
    fee = gross * config.fee_rate
    return {
        "filled": True,
        "status": "FULL" if quantity == requested else "PARTIAL",
        "requested_quantity": requested,
        "quantity": quantity,
        "price": execution_price,
        "gross": gross,
        "fee": fee,
        "cash_change": -(gross + fee),
        "depth_available": values["ask_size"],
    }


def sell_price(market, values, config=DEFAULT_CONFIG):
    return rounded_price(D(market["bid"]) * (1 - config.slippage_rate), values["quote_increment"], "SELL")


def below_sell_minimum(market, quantity, config=DEFAULT_CONFIG):
    """True when the whole quantity could never meet the product minimum, whatever the depth.

    Uses sell_fill's own price and rounding. False when product rules are missing or trading
    is disabled: that is temporary, not proof the position is unsellable."""
    available, values = rules_available(market)
    if not available:
        return False
    gross = round_down(D(quantity), values["base_increment"]) * sell_price(market, values, config)
    return gross < values["min_notional"]


def sell_fill(market, requested_quantity, config=DEFAULT_CONFIG):
    available, values = rules_available(market)
    if not available:
        return {"filled": False, "reason": values}
    execution_price = sell_price(market, values, config)
    requested = round_down(D(requested_quantity), values["base_increment"])
    quantity = round_down(min(requested, values["bid_size"]), values["base_increment"])
    gross = quantity * execution_price
    if quantity <= 0 or gross < values["min_notional"]:
        return {"filled": False, "reason": "fill is below product minimum"}
    fee = gross * config.fee_rate
    return {
        "filled": True,
        "status": "FULL" if quantity == requested else "PARTIAL",
        "requested_quantity": requested,
        "quantity": quantity,
        "price": execution_price,
        "gross": gross,
        "fee": fee,
        "cash_change": gross - fee,
        "depth_available": values["bid_size"],
    }
