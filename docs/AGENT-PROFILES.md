# Agent profiles

Employees are currently deterministic roles. Messages between them use `protocol.py`; permissions below are enforced in code, not by prompts.

| Employee | Role | May send |
|---|---|---|
| Scout | Market intelligence | OBSERVATION, CHALLENGE, REPORT, IDLE |
| Oracle | Research and reconnaissance | OBSERVATION, CHALLENGE, REPORT, IDLE |
| Newton | Mathematics and probability | ANALYSIS, CHALLENGE, REPORT, IDLE |
| Sage | Trading strategist | PROPOSAL, ANALYSIS, CHALLENGE, REPORT, IDLE |
| Guardian | Risk and security (veto) | VERDICT, CHALLENGE, REPORT, IDLE |
| Ace | Paper execution | EXECUTION, REPORT, IDLE |
| Architect | Software quality and backtesting | ANALYSIS, CHALLENGE, REPORT, IDLE |
| Penny | CEO and portfolio manager | REPORT, CHALLENGE, IDLE |

Every role may send `REPORT`: deterministic status reports, such as staff-meeting minutes. Models still can't: model output is limited to `ANALYSIS` and `CHALLENGE`, and `VERDICT`/`EXECUTION` stay deterministic-only.

## What each employee actually does at runtime
- **Scout:** watches the public Coinbase feed. Posts an `OBSERVATION` only when the feed changes (source switch, stale or missing products), so a healthy feed stays quiet.
- **Oracle:** reads four official RSS feeds when `PENNY_RESEARCH=1` (off by default). Its findings are context, never signals.
- **Newton:** posts momentum and spread analysis for each entry decision. It has no calibrated probability model yet, so EV entries stay off.
- **Sage:** proposes exits, posts idle notes when nothing qualifies, and (as a model persona) reviews changed rejections.
- **Guardian:** issues every approve, reject or abstain verdict from deterministic rules.
- **Ace:** records paper fills.
- **Architect:** runs the strategy sandboxes and posts a leaderboard report every 120 observations.
- **Penny:** reports equity, milestones and staff meetings.

## Staff meetings (`meeting.py`)
Penny calls one automatically each UTC day, and the owner can call one with the **Staff meeting** button (`POST /api/staff-meeting`, loopback only). Each employee replies to Penny's call with their job, live status and needs, all computed from real state. Penny closes with the open items and any *staffing gap*: a duty in `meeting.DUTIES` that no runtime employee performs. Today the one gap is continuous adversarial testing of our own defences. Needs that only the owner can resolve (configuration, emergency stop, promotions, hires) are reported, never acted on.

## Optional model reviewers
With `PENNY_MODEL_URL`/`PENNY_MODEL` set, Newton (approvals), Sage (changed rejections) and Architect have personas in `inference.py`. Each keeps its last 6 own notes as bounded memory. Replies are `ANALYSIS` or `CHALLENGE` only, with origin `model`.

## Hard rules
- Every non-IDLE message cites evidence (`ledger`, `market_quote`, `calculation`, `calibration`, `research`).
- A `confidence` value is rejected unless backed by `calibration` evidence.
- Model-originated messages (`Message.parse`, origin `model`) can never be VERDICT or EXECUTION, and the payload cannot claim deterministic origin.
- Challenges must reply to a retained message, so disagreements form inspectable threads.
- Messages are data: unknown fields, control characters and oversized text are rejected.
