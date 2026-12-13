"""Out-of-sample validation, uncertainty and probability calibration.

All splits are chronological and non-overlapping; a test window always starts
strictly after its training window ends. Statistics report their sample size
and are marked unavailable when the sample is too small. Nothing here creates
market data, and passing these checks is not proof of a future edge.
"""

import argparse
import json
import random
import sys
from decimal import Decimal as D
from pathlib import Path

from execution import DEFAULT_CONFIG
from metrics import dec, summarize_ledger, unavailable, available

MIN_CALIBRATION_SAMPLES = 30
MIN_WINDOWS = 3


def _times(frames):
    times = [f.time for f in frames]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("frames must be strictly increasing in time")
    return times


def chronological_split(frames, train=D("0.6"), validation=D("0.2")):
    """Split frames into train/validation/test by order, never shuffled."""
    frames = list(frames)
    _times(frames)
    train, validation = dec(train, "train"), dec(validation, "validation")
    if train <= 0 or validation < 0 or train + validation >= 1:
        raise ValueError("train > 0, validation >= 0 and train + validation < 1 required")
    n = len(frames)
    a = int(n * train)
    b = int(n * (train + validation))
    if a == 0 or b >= n or (validation > 0 and b == a):
        raise ValueError("not enough frames for the requested split")
    return frames[:a], frames[a:b], frames[b:]


def walk_forward_windows(n, train_size, test_size, step=None, anchored=False):
    """Index ranges [(train_start, train_end, test_start, test_end)], ends exclusive."""
    if min(train_size, test_size) <= 0:
        raise ValueError("train and test sizes must be positive")
    step = step or test_size
    windows, start = [], 0
    while True:
        train_start = 0 if anchored else start
        train_end = start + train_size
        test_end = train_end + test_size
        if test_end > n:
            break
        windows.append((train_start, train_end, train_end, test_end))
        start += step
    return windows


def run_window(frames, config=DEFAULT_CONFIG, runner=None):
    """Replay one window from a fresh $100 state and summarize its ledger."""
    if runner is None:
        from replay import run_replay as runner
    records = []
    runner(iter(frames), record_sink=records.extend, config=config)
    return summarize_ledger(records)


def walk_forward(frames, train_size, test_size, fit=None, evaluate=None, step=None, anchored=False):
    """fit(train_frames) -> params; evaluate(test_frames, params) -> metrics report.

    The default strategy has no fitted parameters, so the default fit returns
    None and evaluation replays only the test window.
    """
    frames = list(frames)
    times = _times(frames)
    fit = fit or (lambda train: None)
    evaluate = evaluate or (lambda test, params: run_window(test))
    results = []
    for train_start, train_end, test_start, test_end in walk_forward_windows(len(frames), train_size, test_size,
                                                                             step, anchored):
        if times[train_end - 1] >= times[test_start]:
            raise AssertionError("look-ahead: training window overlaps test window")
        params = fit(frames[train_start:train_end])
        report = evaluate(frames[test_start:test_end], params)
        results.append({
            "train": [times[train_start].isoformat(), times[train_end - 1].isoformat()],
            "test": [times[test_start].isoformat(), times[test_end - 1].isoformat()],
            "total_return": report.get("total_return"),
            "max_drawdown": (report.get("max_drawdown") or {}).get("fraction"),
            "exits": (report.get("trades") or {}).get("exits", 0),
        })
    return {"windows": results, "consistency": consistency([w["total_return"] for w in results])}


def consistency(returns):
    values = [dec(r, "return") for r in returns if r is not None]
    n = len(values)
    if n < MIN_WINDOWS:
        return {"windows": n, "reason": f"needs at least {MIN_WINDOWS} evaluated windows", "positive": None}
    positive = sum(1 for v in values if v > 0)
    return {"windows": n, "positive": positive, "positive_fraction": str(D(positive) / n),
            "positive_fraction_95ci": [str(x) for x in wilson_interval(positive, n)],
            "mean_return": str(sum(values, D(0)) / n),
            "mean_return_95ci": bootstrap_mean_ci(values), "reason": None}


def wilson_interval(successes, n, z=D("1.959963984540054")):
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError("invalid counts")
    p = D(successes) / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * ((p * (1 - p) / n + z * z / (4 * n * n)).sqrt()) / denom
    low = D(0) if successes == 0 else max(D(0), centre - margin)
    high = D(1) if successes == n else min(D(1), centre + margin)
    return low, high


def bootstrap_mean_ci(values, resamples=2000, seed=20261212, level=D("0.95")):
    """Percentile bootstrap with a fixed seed so reports are reproducible."""
    values = [dec(v) for v in values]
    if len(values) < MIN_WINDOWS:
        return None
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum((values[rng.randrange(n)] for _ in range(n)), D(0)) / n for _ in range(resamples))
    tail = (1 - level) / 2
    return [str(means[int(tail * resamples)]), str(means[min(resamples - 1, int((1 - tail) * resamples))])]


def calibration_report(predictions, bins=10, min_samples=MIN_CALIBRATION_SAMPLES):
    """predictions: [(probability, outcome_bool)] recorded *before* outcomes were known."""
    pairs = []
    for p, outcome in predictions:
        p = dec(p, "probability")
        if not D(0) <= p <= D(1) or not isinstance(outcome, bool):
            raise ValueError("predictions need probability in [0,1] and boolean outcome")
        pairs.append((p, outcome))
    n = len(pairs)
    if n < min_samples:
        return {"samples": n, "calibrated": False, "reason": f"needs at least {min_samples} resolved predictions",
                "brier": unavailable("insufficient sample", n), "ece": unavailable("insufficient sample", n)}
    table = []
    ece = D(0)
    for b in range(bins):
        lo, hi = D(b) / bins, D(b + 1) / bins
        members = [(p, o) for p, o in pairs if lo <= p < hi or (b == bins - 1 and p == 1)]
        if not members:
            continue
        mean_p = sum((p for p, _ in members), D(0)) / len(members)
        hits = sum(1 for _, o in members if o)
        rate = D(hits) / len(members)
        ece += D(len(members)) / n * abs(mean_p - rate)
        table.append({"range": [str(lo), str(hi)], "count": len(members), "mean_probability": str(mean_p),
                      "observed_rate": str(rate), "observed_95ci": [str(x) for x in wilson_interval(hits, len(members))]})
    brier = sum(((p - (1 if o else 0)) ** 2 for p, o in pairs), D(0)) / n
    return {"samples": n, "calibrated": True, "reason": None, "bins": table,
            "brier": available(brier, n), "ece": available(ece, n)}


def main(argv=None):
    from replay import read_frames
    parser = argparse.ArgumentParser(description="Walk-forward evaluation of the paper strategy on replay data")
    parser.add_argument("input", type=Path)
    parser.add_argument("--train-frames", type=int, required=True)
    parser.add_argument("--test-frames", type=int, required=True)
    parser.add_argument("--anchored", action="store_true")
    args = parser.parse_args(argv)
    report = walk_forward(read_frames(args.input), args.train_frames, args.test_frames, anchored=args.anchored)
    report["disclaimer"] = "Historical simulation on operator-supplied data; not evidence of a future edge."
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
