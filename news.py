"""Penny News Network: short billboard headlines built from recorded data.

Same sources and rules as the daily report (reports.py): the ledger, the message board,
Hex's last sweep and the strategy sandboxes. Every headline is computed, none is written
by a language model, and missing data is shown as missing rather than filled in.
"""
from collections import Counter
from datetime import timedelta
from decimal import Decimal as D

from reports import STAFF, _cell, _pct, _usd, ledger_window

BREAKING_MINUTES = 60
MAX_BREAKING = 5


def _item(label, text, at=None):
    return {"label": label, "text": _cell(text), "at": at}


def breaking(now, state, records, sweep, minutes=BREAKING_MINUTES):
    """Events in the last `minutes`: paper fills, failed security probes and trading stops."""
    since = (now - timedelta(minutes=minutes)).isoformat()
    out = []
    status = str(state.get("status", ""))
    if "halt" in status.lower() or "stop" in status.lower():
        out.append(_item("BREAKING", f"Trading stopped: {status}", now.isoformat()))
    for r in (sweep or {}).get("results") or []:
        if not r["held"]:
            out.append(_item("BREAKING", f"Hex broke a defence: {r['probe']} ({r['target']})", sweep.get("at")))
    fills = [r for r in records if r["kind"] == "fill" and r["occurred_at"] >= since]
    for r in reversed(fills):
        f = r["payload"]
        pnl = f.get("pnl")
        tail = f", P/L {_usd(pnl)}" if pnl not in (None, "None") else ""
        out.append(_item("BREAKING", f"Ace paper {f.get('side', '?')} {f.get('coin', '?')} @ {f.get('price', '?')}{tail}",
                         r["occurred_at"]))
    return out[:MAX_BREAKING]


def activity(messages, since_iso):
    """Distinct messages per employee in the window. Coalesced repeats of the same status line
    count once, so a routine heartbeat does not look like work."""
    counts = Counter({name: 0 for name in STAFF})
    for m in messages:
        if m["time"] >= since_iso and m["sender"] in counts:
            counts[m["sender"]] += 1
    return counts


def latest_meeting(messages):
    meetings = [m for m in messages if (m.get("data") or {}).get("meeting")]
    if not meetings:
        return []
    last = meetings[-1]["data"]["meeting"]
    return [m for m in meetings if m["data"]["meeting"] == last]


def headlines(now, state, records, messages, sweep, competition):
    """Billboard items, most urgent first. Each is {label, text, at}."""
    since = (now - timedelta(hours=24)).isoformat()
    items = breaking(now, state, records, sweep)

    equity = D(str(state["equity"]))
    items.append(_item("LIVE", f"Company equity {_usd(equity)} ({_pct(equity / 100 - 1)} since start), "
                               f"{len(state.get('positions', {}))} open positions"))

    w = ledger_window(records, since)
    d = w["decisions"]
    if sum(d.values()):
        items.append(_item("TODAY", f"{sum(d.values())} decisions: {d.get('BUY', 0)} buys, {d.get('SELL', 0)} sells, "
                                    f"{d.get('ABSTAIN', 0)} stood aside"))
    else:
        items.append(_item("TODAY", "No decisions recorded in the last 24 hours"))
    if w["fills"]:
        items.append(_item("TODAY", f"{w['wins'] + w['losses']} closed paper trades ({w['wins']} won, {w['losses']} lost), "
                                    f"realized P/L {_usd(w['realized'])}, fees {_usd(w['fees'])}"))
    if w["top_abstain_reasons"]:
        reason, n = w["top_abstain_reasons"][0]
        items.append(_item("TODAY", f"Top reason to stand aside: {reason} ({n})"))

    board = [r for r in competition.get("leaderboard") or [] if not r["benchmark"]]
    if board:
        top = board[0]
        items.append(_item("SANDBOX", f"Strategy leader: {top['strategy']} at {_usd(top['equity'])} "
                                      f"({_pct(top['total_return'])}, {top['exits']} exits)"))
    promotion = competition.get("promotion") or []
    if promotion:
        best = max(promotion, key=lambda p: sum(c["passed"] for c in p["checks"]))
        passed = sum(c["passed"] for c in best["checks"])
        verdict = "is eligible for owner review" if passed == len(best["checks"]) else "qualifies yet"
        lead = f"{best['strategy']} {verdict}" if passed == len(best["checks"]) else f"No strategy {verdict}"
        items.append(_item("SANDBOX", f"{lead} (best: {passed} of {len(best['checks'])} checks)"))

    results = (sweep or {}).get("results") or []
    if results:
        held = sum(r["held"] for r in results)
        items.append(_item("SECURITY", f"Hex: {held} of {len(results)} defences held", sweep.get("at")))
    else:
        items.append(_item("SECURITY", "No security sweep has run since start-up"))

    for m in latest_meeting(messages):
        say = (m.get("data") or {}).get("say") or ""
        if "Need:" in say and not say.rstrip(". ").endswith("Need: nothing"):
            items.append(_item("NEEDS", f"{m['sender']} needs: {say.split('Need:', 1)[1].strip()}", m["time"]))

    counts = activity(messages, since)
    if any(counts.values()):
        busiest = max(STAFF, key=lambda n: counts[n])
        quietest = min(STAFF, key=lambda n: counts[n])
        items.append(_item("STAFF", f"Busiest: {busiest} ({counts[busiest]} distinct messages). "
                                    f"Quietest: {quietest} ({counts[quietest]})"))

    items.append(_item("NOTICE", "Paper only. No real money. Simulated results are not evidence of an edge"))
    return items
