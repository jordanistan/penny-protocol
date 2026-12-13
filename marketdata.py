"""Validation for fixed-scope public Coinbase book and product responses."""

from datetime import datetime, timezone

from engine import quote


def parse_book(raw, now=None):
    if not isinstance(raw, dict) or not raw.get("bids") or not raw.get("asks"):
        raise ValueError("book has no bid or ask")
    bid, ask = raw["bids"][0], raw["asks"][0]
    if not isinstance(bid, list) or not isinstance(ask, list) or len(bid) < 2 or len(ask) < 2:
        raise ValueError("invalid level-one book")
    result = quote(
        {
            "bid": bid[0],
            "bid_size": bid[1],
            "ask": ask[0],
            "ask_size": ask[1],
            "time": raw["time"],
        },
        now,
    )
    result["book_trading_enabled"] = not bool(raw.get("auction_mode", False))
    return result


def parse_product(raw, expected_product):
    if not isinstance(raw, dict) or raw.get("id") != expected_product or raw.get("quote_currency") != "USD":
        raise ValueError("unexpected product metadata")
    rule = {
        "base_increment": raw["base_increment"],
        "quote_increment": raw["quote_increment"],
        "min_notional": raw["min_market_funds"],
    }
    # Reuse quote's strict positive-Decimal validation for all execution rules.
    validated = quote(
        {
            "bid": "1",
            "ask": "1",
            "bid_size": "1",
            "ask_size": "1",
            "time": "2000-01-01T00:00:00+00:00",
            **rule,
        },
        datetime(2000, 1, 1, tzinfo=timezone.utc),
    )
    enabled = raw.get("status") == "online" and not any(
        raw.get(flag, False)
        for flag in ("trading_disabled", "cancel_only", "limit_only", "post_only", "auction_mode")
    )
    return {name: validated[name] for name in rule} | {"trading_enabled": enabled}


def attach_rules(quotes, rules):
    enriched = {}
    for product, market in quotes.items():
        value = dict(market)
        if product in rules:
            value.update(rules[product])
            value["trading_enabled"] = bool(value["trading_enabled"] and value.get("book_trading_enabled", True))
        enriched[product] = value
    return enriched
