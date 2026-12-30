"""Penny's staff meeting: every employee states their job, live status and what they need.

Everything said is computed from real state (engine snapshot, feed/research/model/storage
health). Nothing is invented. Needs that only the owner can resolve (configuration,
emergency stop, promotions, hires) are listed as owner actions, never acted on automatically.
"""
from protocol import Evidence, Message

# Duties from the design brief, and who performs them at runtime. A duty with no runtime
# owner is a staffing gap: Penny reports it to the owner as a possible hire.
DUTIES = (
    ("live public market data", "Scout"),
    ("official-source research", "Oracle"),
    ("probability and expected value", "Newton"),
    ("strategy proposals and exits", "Sage"),
    ("risk veto", "Guardian"),
    ("paper execution", "Ace"),
    ("testing, sandboxes and reports", "Architect"),
    ("company oversight", "Penny"),
    ("continuous adversarial testing of our own defences", "Hex"),
)
MEETING_ORDER = ("Scout", "Oracle", "Newton", "Sage", "Guardian", "Ace", "Architect", "Hex")


def _pct(value):
    return f"{float(value) * 100:g}%"


def roll_call(state, context, limits):
    """Return [(employee, job, status, needs)] from live state. ``context`` keys:
    source, fresh (int), total (int), research_enabled, research (status dict),
    model (stats dict or None), storage (status dict), leader (row or None), eligible (list of names)."""
    positions = len(state.get("positions") or {})
    fills = len(state.get("trades") or [])
    feed_ok = context["fresh"] == context["total"] and context["total"] > 0
    rows = [("Scout", "watch live public Coinbase prices for our products",
             f"{context['fresh']} of {context['total']} quotes fresh via {context['source']}",
             [] if feed_ok else ["feed recovery (retrying automatically; trading pauses on stale data)"])]
    failing = sorted(name for name, s in (context["research"] or {}).items() if s.get("failures"))
    if not context["research_enabled"]:
        oracle = ("research is switched off", ["owner decision: set PENNY_RESEARCH=1 to read the official feeds"])
    elif failing:
        oracle = (f"research on; failing sources: {', '.join(failing)}", ["failing sources retry with backoff"])
    else:
        oracle = (f"research on; {len(context['research'] or {})} official sources healthy", [])
    rows.append(("Oracle", "read official feeds for context, never trading signals", *oracle))
    rows.append(("Newton", "compute daily 28-day returns and 50-day averages; probabilities only when calibrated",
                 "no calibrated win-probability model yet, so expected-value entries stay off",
                 ["calibrated probability model (backlog; needs recorded forecasts first)"]))
    leader = context.get("leader")
    sage_status = f"{positions} open position{'s' if positions != 1 else ''}"
    if leader:
        sage_status += f"; sandbox leader {leader['strategy']} (not promoted)"
    rows.append(("Sage", "propose exits and compare strategies in sandboxes", sage_status,
                 [f"owner review: {name} passed every promotion check" for name in context.get("eligible") or []]))
    if state.get("halted"):
        guardian = ("EMERGENCY STOP engaged: no simulated orders", ["owner decision: release the stop when ready"])
    elif state.get("risk_review"):
        guardian = (f"drawdown halt ({state['risk_review']}): new entries paused; exits still run",
                    ["owner review: resume entries to measure drawdown from current equity"])
    elif state.get("paused"):
        guardian = ("new entries paused by the owner; exits still run", [])
    else:
        guardian = (f"enforcing {_pct(limits.position_fraction)} sizing, {limits.max_positions} positions, "
                    f"{_pct(limits.daily_loss_halt)} daily loss and {_pct(limits.drawdown_halt)} drawdown halts", [])
    rows.append(("Guardian", "veto any order that breaks the risk limits", *guardian))
    rows.append(("Ace", "record paper fills at observed bid/ask with fees",
                 f"{fills} paper fill{'s' if fills != 1 else ''} recorded", []))
    storage = context.get("storage") or {"ok": True}
    model = context.get("model")
    architect_needs = [] if storage.get("ok") else ["storage is failing; free disk space"]
    if model and model.get("dropped_queue_full"):
        architect_needs.append(f"model reviewers dropped {model['dropped_queue_full']} reviews (queue full)")
    rows.append(("Architect", "run sandboxes, tests and reports",
                 "storage healthy" if storage.get("ok") else f"storage failing: {storage.get('error')}",
                 architect_needs))
    sweep = context.get("redteam")
    if not sweep:
        hex_row = ("first security sweep has not run yet", [])
    else:
        hex_row = (f"last sweep: {sweep['held']} of {sweep['total']} defences held",
                   [f"owner: fix the failing {probe} defence ({target})" for probe, target in sweep["failed"]])
    rows.append(("Hex", "attack our own defences offline and report what breaks", *hex_row))
    return rows


def staffing_gaps(duties=DUTIES):
    return [duty for duty, owner in duties if owner is None]


def hold_meeting(state, context, limits, bus, now_iso, reason="scheduled"):
    """Post the meeting as one thread: Penny's call, one report per employee, Penny's summary.
    Returns the posted message IDs. Speaking order is carried in data['turn']."""
    meeting = f"meeting-{state.get('tick', 0)}"
    evidence = lambda who: (Evidence("calculation", f"{meeting}:{who}", now_iso, "live status at meeting time"),)
    call = bus.post(Message("Penny", "REPORT", now_iso,
                            f"Staff meeting ({reason}): everyone to the conference room. "
                            "State your job, your status and anything you need.",
                            evidence=evidence("Penny"), data={"meeting": meeting, "turn": "0", "say": "Staff meeting! Tell us your status and what you need."}))
    posted, needs = [call], []
    for turn, (who, job, status, wants) in enumerate(roll_call(state, context, limits), start=1):
        needs += [f"{who}: {w}" for w in wants]
        summary = f"My job: {job}. Status: {status}. Need: {'; '.join(wants) if wants else 'nothing'}."
        spoken = f"{status}. Need: {'; '.join(wants) if wants else 'nothing'}."
        posted.append(bus.post(Message(who, "REPORT", now_iso, summary[:280], evidence=evidence(who),
                                       data={"meeting": meeting, "turn": str(turn), "say": spoken[:200]},
                                       in_reply_to=call)))
    gaps = staffing_gaps()
    owners = sorted({item.split(":")[0] for item in needs}, key=MEETING_ORDER.index)
    closing = (f"Meeting closed. {len(needs)} open item{'s' if len(needs) != 1 else ''}"
               + (f" (see reports from {', '.join(owners)})" if owners else "") + ". "
               + ("Staffing gap: " + "; ".join(gaps) + ". Hiring request goes to the owner."
                  if gaps else "Staffing: every duty is covered."))
    posted.append(bus.post(Message("Penny", "REPORT", now_iso, closing[:280], evidence=evidence("Penny"),
                                   data={"meeting": meeting, "turn": str(len(MEETING_ORDER) + 1),
                                         "open_items": str(len(needs)), "staffing_gaps": "; ".join(gaps)[:200] or "none",
                                         "say": closing[:200]},
                                   in_reply_to=call)))
    return posted
