"""Timestamp-matched paper benchmarks for deterministic replay."""

from decimal import Decimal as D

from engine import COINS, sell_value
from execution import DEFAULT_CONFIG, buy_fill


class BenchmarkTracker:
    def __init__(self, config=DEFAULT_CONFIG, starting_cash=D("100")):
        self.config = config
        self.starting_cash = D(starting_cash)
        self.reserve = D(starting_cash)
        self.holdings = {}
        self.started_at = None
        self.latest = None
        self.observations = 0
        self.rejections = {}

    def _complete(self, frame):
        return all(product in frame.quotes for product in COINS)

    def _start(self, frame):
        allocation = self.starting_cash / D(len(COINS))
        fills = {}
        for product in COINS:
            fill = buy_fill(frame.quotes[product], allocation, self.config)
            if fill["filled"]:
                fills[product] = fill
            else:
                self.rejections[product] = fill["reason"]
        for product, fill in fills.items():
            cost = -fill["cash_change"]
            self.reserve -= cost
            self.holdings[product] = fill["quantity"]
        self.started_at = frame.time

    def observe(self, strategy_state, frame):
        if not self._complete(frame):
            return
        if self.started_at is None:
            self._start(frame)
        buy_hold = self.reserve
        for product, quantity in self.holdings.items():
            buy_hold += sell_value(quantity, D(frame.quotes[product]["bid"]), self.config)
        strategy = D(strategy_state["equity"])
        self.observations += 1
        self.latest = {
            "time": frame.time.isoformat(),
            "strategy_equity": str(strategy),
            "cash_equity": str(self.starting_cash),
            "buy_hold_equity": str(buy_hold),
            "strategy_minus_cash": str(strategy - self.starting_cash),
            "strategy_minus_buy_hold": str(strategy - buy_hold),
        }

    def result(self):
        if self.latest is None:
            return {
                "available": False,
                "reason": "no complete five-product frame for timestamp-matched benchmarks",
                "observations": 0,
            }
        return {
            "available": True,
            "method": "cash and equal-weight buy-and-hold, modeled entry and liquidation costs",
            "started_at": self.started_at.isoformat(),
            "observations": self.observations,
            "unallocated_cash": str(self.reserve),
            "holdings": {product: str(quantity) for product, quantity in sorted(self.holdings.items())},
            "rejections": dict(sorted(self.rejections.items())),
            "latest": self.latest,
        }
