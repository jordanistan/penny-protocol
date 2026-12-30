"""Public Coinbase Exchange hourly candles, used only to seed the trend rule's price history.

Fixed HTTPS host, allowlisted products, no credentials. Candle closes are last-trade prices,
while live bars are bid/ask mids; the difference is a documented approximation. Missing hours
stay missing: nothing is interpolated or invented.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, InvalidOperation
from urllib.request import Request, urlopen

from engine import BAR_KEEP, COINS, current_time

HOST = "https://api.exchange.coinbase.com"
MAX_PER_REQUEST = 300  # Coinbase Exchange returns at most 300 candles per request
SOURCE = "Coinbase Exchange public hourly candles (trade close)"


def parse_candles(raw, now):
    """Validate [time, low, high, open, close, volume] rows into sorted (hour_iso, close) pairs."""
    if not isinstance(raw, list):
        raise ValueError("candles must be a list")
    now = current_time(now)
    closes = {}
    for row in raw:
        if not isinstance(row, list) or len(row) < 5 or isinstance(row[0], bool) or not isinstance(row[0], int):
            raise ValueError("invalid candle row")
        if row[0] % 3600:
            raise ValueError("candle is not aligned to the hour")
        at = datetime.fromtimestamp(row[0], timezone.utc)
        if at > now:
            raise ValueError("candle is in the future")
        try:
            close = D(str(row[4]))
        except InvalidOperation as exc:
            raise ValueError("invalid candle close") from exc
        if not close.is_finite() or close <= 0:
            raise ValueError("invalid candle close")
        closes[at.isoformat()] = str(close)
    return sorted(closes.items())


def _get(url, opener):
    with opener(Request(url, headers={"User-Agent": "PennyProtocol/0.2"}), timeout=10) as response:  # nosec B310 - fixed HTTPS host
        return json.load(response)


def fetch_hourly(coin, now, hours=BAR_KEEP, opener=urlopen):
    """Return up to `hours` validated hourly closes ending at `now`, oldest first."""
    if coin not in COINS:
        raise ValueError("unsupported product")
    end = current_time(now).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=hours - 1)
    merged = {}
    while start <= end:
        stop = min(start + timedelta(hours=MAX_PER_REQUEST - 1), end)
        url = (f"{HOST}/products/{coin}/candles?granularity=3600"
               f"&start={start.strftime('%Y-%m-%dT%H:%M:%SZ')}&end={stop.strftime('%Y-%m-%dT%H:%M:%SZ')}")
        merged.update(parse_candles(_get(url, opener), now))
        start = stop + timedelta(hours=1)
    return sorted(merged.items())


def seed(state, now, fetcher=fetch_hourly):
    """Merge public candles into state['bars'] for every coin; a failed coin is retried later, never faked."""
    from engine import event, merge_bars

    sources = state.setdefault("bar_sources", {})
    seeded = []
    for coin in COINS:
        try:
            closes = fetcher(coin, now)
        except Exception as exc:  # network or validation failure: keep what we have and abstain
            logging.warning("%s candles: %s", coin, exc)
            continue
        merge_bars(state, coin, closes)
        sources[coin] = {"source": SOURCE, "seeded_at": current_time(now).isoformat(), "candles": len(closes)}
        seeded.append(coin)
    if seeded:
        event(state, "Scout", f"Loaded public hourly price history for {len(seeded)} of {len(COINS)} products "
                              f"({SOURCE}).", now)
    return seeded
