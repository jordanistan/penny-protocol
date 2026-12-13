"""Company levels and achievements, derived only from genuine ledger events.

Levels are game milestones, not expected returns. Achievements reward
discipline, honest abstention, risk control and evidence, never trade count.
"""

from decimal import Decimal as D

LEVELS = (
    (D("0"), "The Garage", ("desks", "whiteboard")),
    (D("250"), "The Startup", ("research lab", "coffee machine")),
    (D("1000"), "The Trading Firm", ("trading floor screens", "conference room")),
    (D("10000"), "The Hedge Fund", ("server room", "art wall")),
    (D("100000"), "The Institution", ("glass offices", "library")),
    (D("1000000"), "The Penny Empire", ("rooftop garden", "trophy hall")),
)

# id: (title, description)
ACHIEVEMENTS = {
    "open_for_business": ("Open for Business", "Completed 120 market cycles (about an hour)."),
    "first_day": ("First Day", "Ran continuously for 2,880 cycles (about a day)."),
    "honest_outage": ("Honest Outage", "Stopped trading during a data outage instead of guessing."),
    "guardians_watch": ("Guardian's Watch", "Guardian turned down 100 unqualified entries."),
    "patience": ("Patience Is a Position", "Chose not to trade for 1,000 cycles in a row."),
    "capital_preserved": ("Capital Preserved", "Equity at or above $100 after 2,880 cycles."),
    "steady_hands": ("Steady Hands", "2,880 cycles with drawdown never beyond 5%."),
    "first_paper_trade": ("First Paper Trade", "Recorded a fully costed simulated fill."),
    "benchmark_beater": ("Benchmark Beater", "Main wallet ahead of BTC buy-and-hold after 2,880 cycles."),
}


def level_for(peak):
    """Level is earned by the highest equity reached and is never lost."""
    peak = D(str(peak))
    index = max(i for i, (threshold, _, _) in enumerate(LEVELS) if peak >= threshold)
    threshold, name, _ = LEVELS[index]
    unlocked = [item for _, _, items in LEVELS[: index + 1] for item in items]
    following = LEVELS[index + 1] if index + 1 < len(LEVELS) else None
    return {"index": index, "name": name, "unlocked": unlocked,
            "next": {"name": following[1], "at": str(following[0])} if following else None}


def new_progress():
    return {"cycles": 0, "abstain_streak": 0, "rejections": 0, "outages": 0, "fills": 0,
            "worst_drawdown": "0", "achievements": {}, "level": 0}


def update(progress, records, state, now_iso, benchmark_equity=None):
    """Fold one cycle's ledger records into progress. Returns newly earned items."""
    progress["cycles"] += 1
    traded = False
    for record in records:
        payload = record.get("payload") or {}
        if record.get("kind") == "decision":
            if payload.get("reason") == "feed unavailable":
                progress["outages"] += 1
            elif payload.get("outcome") == "ABSTAIN" and payload.get("coin") and payload.get("intended") is None:
                progress["rejections"] += 1
        elif record.get("kind") == "fill":
            progress["fills"] += 1
            traded = True
    progress["abstain_streak"] = 0 if traded else progress["abstain_streak"] + 1
    equity, peak = D(state["equity"]), D(state["peak"])
    progress["worst_drawdown"] = str(max(D(progress["worst_drawdown"]), (peak - equity) / peak if peak > 0 else D(0)))
    c = progress["cycles"]
    earned_now = {
        "open_for_business": c >= 120,
        "first_day": c >= 2880,
        "honest_outage": progress["outages"] >= 1,
        "guardians_watch": progress["rejections"] >= 100,
        "patience": progress["abstain_streak"] >= 1000,
        "capital_preserved": c >= 2880 and equity >= 100,
        "steady_hands": c >= 2880 and D(progress["worst_drawdown"]) <= D("0.05"),
        "first_paper_trade": progress["fills"] >= 1,
        "benchmark_beater": c >= 2880 and benchmark_equity is not None and equity > D(str(benchmark_equity)),
    }
    new = []
    for key, earned in earned_now.items():
        if earned and key not in progress["achievements"]:
            progress["achievements"][key] = now_iso
            new.append(("achievement", ACHIEVEMENTS[key][0]))
    level = level_for(peak)
    if level["index"] > progress["level"]:
        progress["level"] = level["index"]
        new.append(("level", level["name"]))
    return new


def summary(progress, peak):
    return {"level": level_for(peak), "cycles": progress["cycles"],
            "achievements": [{"id": k, "title": t, "description": d, "earned_at": progress["achievements"].get(k)}
                             for k, (t, d) in ACHIEVEMENTS.items()]}
