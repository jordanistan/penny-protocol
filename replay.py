"""Strict historical JSONL adapter and deterministic paper simulation clock."""

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import chain
from pathlib import Path

from engine import COINS, initial, quote, step
from execution import DEFAULT_CONFIG, ExecutionConfig
from benchmarks import BenchmarkTracker


MAX_LINE_BYTES = 65_536


def parse_time(value):
    if not isinstance(value, str):
        raise ValueError("time must be a string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid ISO-8601 time") from exc
    if parsed.tzinfo is None:
        raise ValueError("time must include a timezone")
    return parsed.astimezone(timezone.utc)


class SimulationClock:
    def __init__(self, start):
        self._now = self._normalize(start)

    @staticmethod
    def _normalize(value):
        if isinstance(value, str):
            return parse_time(value)
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise ValueError("simulation time must include a timezone")
        return value.astimezone(timezone.utc)

    def now(self):
        return self._now

    def advance(self, value):
        candidate = self._normalize(value)
        if candidate < self._now:
            raise ValueError("simulation clock cannot move backwards")
        self._now = candidate
        return candidate


@dataclass(frozen=True)
class ReplayFrame:
    time: datetime
    quotes: dict
    sources: tuple


def read_frames(path):
    """Yield timestamp-grouped frames from ordered, provenance-bearing JSONL."""
    current_time = None
    current_quotes = {}
    sources = set()
    with Path(path).open("rb") as source:
        for line_number, raw_line in enumerate(source, 1):
            if len(raw_line) > MAX_LINE_BYTES:
                raise ValueError(f"line {line_number}: record exceeds {MAX_LINE_BYTES} bytes")
            if not raw_line.strip():
                continue
            try:
                row = json.loads(raw_line)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"line {line_number}: invalid JSON") from exc
            if not isinstance(row, dict):
                raise ValueError(f"line {line_number}: record must be an object")
            required = ("time", "product_id", "bid", "ask", "bid_size", "ask_size", "base_increment", "quote_increment", "min_notional", "trading_enabled", "source")
            if any(key not in row for key in required):
                raise ValueError(f"line {line_number}: missing required replay field")
            observed_at = parse_time(row["time"])
            product = row["product_id"]
            provenance = row["source"]
            if product not in COINS:
                raise ValueError(f"line {line_number}: unsupported product")
            if not isinstance(provenance, str) or not provenance.strip():
                raise ValueError(f"line {line_number}: source provenance is required")
            if current_time is not None and observed_at < current_time:
                raise ValueError(f"line {line_number}: replay input is not chronological")
            if current_time is not None and observed_at != current_time:
                yield ReplayFrame(current_time, dict(current_quotes), tuple(sorted(sources)))
                current_quotes.clear()
                sources.clear()
            if product in current_quotes:
                raise ValueError(f"line {line_number}: duplicate product at timestamp")
            current_time = observed_at
            current_quotes[product] = quote(
                {name: row[name] for name in required if name not in ("product_id", "source")},
                observed_at,
            )
            sources.add(provenance.strip())
    if current_time is not None:
        yield ReplayFrame(current_time, dict(current_quotes), tuple(sorted(sources)))


def run_replay(frames, observer=None, record_sink=None, config=DEFAULT_CONFIG, bars=None):
    """`bars` optionally supplies hourly closes observed before the first frame (operator-provided, with provenance)."""
    iterator = iter(frames)
    try:
        first = next(iterator)
    except StopIteration as exc:
        raise ValueError("replay input contains no records") from exc
    clock = SimulationClock(first.time)
    state = initial(clock.now())
    state["source"] = "historical replay"
    state["mode"] = "paper replay"
    if bars:
        state["bars"] = {coin: [list(bar) for bar in series] for coin, series in bars.items()}
    start = first.time
    seen_sources = set()
    record_count = 0
    benchmarks = BenchmarkTracker(config)
    for frame in chain((first,), iterator):
        clock.advance(frame.time)
        seen_sources.update(frame.sources)
        step(state, frame.quotes, clock.now(),config)
        benchmarks.observe(state,frame)
        if observer is not None:
            observer(state, frame)
        records = tuple(state["_journal"])
        record_count += len(records)
        if record_sink is not None:
            record_sink(records)
        state["_journal"].clear()
    state["replay"] = {
        "start": start.isoformat(),
        "end": clock.now().isoformat(),
        "frames": state["tick"],
        "ledger_records": record_count,
        "sources": sorted(seen_sources),
        "execution_assumptions": state["execution_assumptions"],
    }
    state["benchmarks"] = benchmarks.result()
    return state


def summary(state):
    return {
        "mode": state["mode"],
        "starting_cash": "100",
        "ending_cash": state["cash"],
        "ending_equity": state["equity"],
        "positions": len(state["positions"]),
        "paper_fills": len(state["trades"]),
        "replay": state["replay"],
        "benchmarks": state["benchmarks"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Deterministically replay provenance-bearing market JSONL")
    parser.add_argument("input", type=Path)
    parser.add_argument("--ledger-output", type=Path, help="new JSONL file for replay decisions, orders, fills and equity")
    parser.add_argument("--fee-rate", default="0.006")
    parser.add_argument("--slippage-rate", default="0.001")
    args = parser.parse_args(argv)
    ledger = None
    try:
        if args.ledger_output is not None:
            ledger = args.ledger_output.open("x", encoding="utf-8")

            def write_records(records):
                for record in records:
                    ledger.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        else:
            write_records = None
        config=ExecutionConfig(fee_rate=args.fee_rate,slippage_rate=args.slippage_rate)
        state = run_replay(read_frames(args.input), record_sink=write_records,config=config)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    finally:
        if ledger is not None:
            ledger.close()
    json.dump(summary(state), sys.stdout, sort_keys=True, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
