"""Penny's daily company report: one Markdown note per UTC day, readable in Obsidian.

Every figure comes from recorded data: the append-only ledger (decisions, fills, equity),
the live message board, Hex's last sweep and the strategy sandboxes. Nothing is estimated
or invented. Missing data is reported as missing. The report is written by this code, not
by a language model and not by the employees, who have no file access.
"""
import os
import re
from collections import Counter
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STAFF = ("Penny", "Scout", "Oracle", "Newton", "Sage", "Guardian", "Ace", "Architect", "Hex")


def _usd(value):
    return f"${D(str(value)):,.2f}"


def _pct(value):
    return f"{D(str(value)) * 100:.2f}%"


def _cell(text):
    """Table-safe, single-line text: no pipes, no newlines, no Obsidian link or embed syntax."""
    return re.sub(r"[|\r\n\[\]`<>]", " ", str(text)).strip()[:200]


def ledger_window(records, since_iso):
    """Summarize ledger records at or after since_iso (ISO-8601 UTC strings sort chronologically)."""
    window = [r for r in records if r["occurred_at"] >= since_iso]
    decisions = [r["payload"] for r in window if r["kind"] == "decision"]
    fills = [r["payload"] for r in window if r["kind"] == "fill"]
    marks = [D(r["payload"]["equity"]) for r in window if r["kind"] == "equity"]
    outcomes = Counter(d.get("outcome") for d in decisions)
    reasons = Counter(d.get("reason") for d in decisions if d.get("outcome") == "ABSTAIN")
    realized = [D(f["pnl"]) for f in fills if f.get("pnl") not in (None, "None")]
    return {
        "records": len(window),
        "decisions": dict(outcomes),
        "top_abstain_reasons": reasons.most_common(3),
        "fills": len(fills),
        "buys": sum(f.get("side") == "BUY" for f in fills),
        "sells": sum(f.get("side") == "SELL" for f in fills),
        "fees": sum((D(f.get("fee", "0")) for f in fills), D(0)),
        "realized": sum(realized, D(0)),
        "wins": sum(p > 0 for p in realized),
        "losses": sum(p <= 0 for p in realized),
        "equity_open": marks[0] if marks else None,
        "equity_close": marks[-1] if marks else None,
        "equity_low": min(marks) if marks else None,
        "equity_high": max(marks) if marks else None,
    }


def team_notes(messages, since_iso, per_person=3):
    """Latest distinct findings per employee from the message board, newest first."""
    notes = {name: [] for name in STAFF}
    for m in reversed(messages):
        if m["time"] < since_iso or m["sender"] not in notes:
            continue
        entry = notes[m["sender"]]
        line = (m["kind"], m["summary"], m.get("repeats", 1))
        if len(entry) < per_person and all(line[1] != e[1] for e in entry):
            entry.append(line)
    return notes


def build(day, now, state, records, messages, sweep, competition, meeting_minutes):
    """Return the Markdown text of the report for `day` (YYYY-MM-DD), covering the 24 hours before `now`."""
    since = (now - timedelta(hours=24)).isoformat()
    w = ledger_window(records, since)
    out = ["---", f"date: {day}", "type: daily-report", "author: Penny (generated from recorded data, not written by a model)",
           f"generated_at: {now.isoformat()}", "tags: [penny-protocol, daily-report, paper-trading]", "---", "",
           f"# Daily report {day}", "",
           "> Paper trading only. No real money. Simulated results are not evidence of a profitable strategy.", ""]

    out += ["## Main company", "",
            "| Measure | Value |", "|---|---|",
            f"| Equity now | {_usd(state['equity'])} (cash {_usd(state['cash'])}) |",
            f"| Return since start | {_pct(D(str(state['equity'])) / 100 - 1)} |",
            f"| Open positions | {len(state.get('positions', {}))} |",
            f"| Worst drawdown | {_pct((state.get('progress') or {}).get('worst_drawdown', 0))} |",
            f"| Status | {_cell(state.get('status', 'unknown'))} |", ""]
    if w["equity_open"] is None:
        out += ["No equity marks were recorded in the last 24 hours (engine stopped or emergency stop).", ""]
    else:
        out += [f"Last 24 hours: equity {_usd(w['equity_open'])} → {_usd(w['equity_close'])} "
                f"(low {_usd(w['equity_low'])}, high {_usd(w['equity_high'])}).", ""]

    d = w["decisions"]
    out += ["## Decisions and paper fills (last 24 hours)", "",
            f"- Decisions: {sum(d.values())} ({d.get('BUY', 0)} buy, {d.get('SELL', 0)} sell, {d.get('ABSTAIN', 0)} abstain).",
            f"- Paper fills: {w['fills']} ({w['buys']} buys, {w['sells']} sells), fees {_usd(w['fees'])}.",
            f"- Realized P/L: {_usd(w['realized'])} across {w['wins'] + w['losses']} closed trades "
            f"({w['wins']} won, {w['losses']} lost)."]
    if w["top_abstain_reasons"]:
        out.append("- Most common reasons to stand aside: "
                   + "; ".join(f"{_cell(r)} ({n})" for r, n in w["top_abstain_reasons"]) + ".")
    out.append("")

    out += ["## Strategy sandboxes", ""]
    board = competition.get("leaderboard") or []
    if not board:
        out += ["The sandboxes have not started yet.", ""]
    else:
        out += ["| Strategy | Equity | Return | Max DD | Exits | Win rate |", "|---|---|---|---|---|---|"]
        for r in board:
            win = r["win_rate"].get("value") if isinstance(r.get("win_rate"), dict) else r.get("win_rate")
            out.append(f"| {_cell(r['strategy'])}{' (benchmark)' if r['benchmark'] else ''} | {_usd(r['equity'])} | "
                       f"{_pct(r['total_return'])} | {_pct(r['max_drawdown'])} | {r['exits']} | "
                       f"{_pct(win) if win not in (None, 'None') else 'n/a'} |")
        out.append("")
        out += ["### Promotion checks", "",
                "A strategy needs every check before the owner can even consider it. Nothing is promoted automatically.", ""]
        for p in competition.get("promotion") or []:
            passed = sum(c["passed"] for c in p["checks"])
            missing = [c["check"] for c in p["checks"] if not c["passed"]]
            out.append(f"- **{_cell(p['strategy'])}**: {passed} of {len(p['checks'])} checks passed"
                       + (f"; missing: {', '.join(missing)}." if missing else "; eligible for owner review."))
        out.append("")

    out += ["## Security (Hex)", ""]
    if not sweep or not sweep.get("results"):
        out += ["No security sweep has run since start-up.", ""]
    else:
        results = sweep["results"]
        failed = [r for r in results if not r["held"]]
        out.append(f"Last sweep {sweep['at']}: {len(results) - len(failed)} of {len(results)} defences held.")
        out += [f"- FAILED {_cell(r['probe'])} ({r['target']}): {_cell(r['detail'])}" for r in failed]
        out.append("")

    out += ["## Staff meeting", ""]
    if not meeting_minutes:
        out += ["No staff meeting was recorded today.", ""]
    else:
        out += [f"- **{m['sender']}**: {_cell(m.get('data', {}).get('say') or m['summary'])}" for m in meeting_minutes]
        out.append("")

    out += ["## Team notes (last 24 hours)", "",
            "Each employee's latest distinct messages. The message board is kept in memory, so after a restart "
            "this section only covers the time since the restart; ledger figures above are complete.", ""]
    for name, lines in team_notes(messages, since).items():
        if not lines:
            out.append(f"- **{name}**: nothing to report.")
            continue
        out.append(f"- **{name}**")
        out += [f"  - {kind}: {_cell(text)}" + (f" (×{n})" if n > 1 else "") for kind, text, n in lines]
    out.append("")
    return "\n".join(out)


def write(directory, day, text):
    """Atomically write <directory>/<day>.md and return its path. Rejects anything but a plain date."""
    if not DAY.match(day):
        raise ValueError("day must be YYYY-MM-DD")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target, temp = directory / f"{day}.md", directory / f".{day}.md.tmp"
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, target)
    return target


def available(directory):
    """Report dates on disk, newest first."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return sorted((p.stem for p in directory.glob("*.md") if DAY.match(p.stem)), reverse=True)
