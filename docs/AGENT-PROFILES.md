# Agent profiles

Employees are currently deterministic roles. Messages between them use `protocol.py`; permissions below are enforced in code, not by prompts.

| Employee | Role | May send |
|---|---|---|
| Scout | Market intelligence | OBSERVATION, CHALLENGE, IDLE |
| Oracle | Research and reconnaissance | OBSERVATION, CHALLENGE, IDLE |
| Newton | Mathematics and probability | ANALYSIS, CHALLENGE, IDLE |
| Sage | Trading strategist | PROPOSAL, ANALYSIS, CHALLENGE, IDLE |
| Guardian | Risk and security (veto) | VERDICT, CHALLENGE, IDLE |
| Ace | Paper execution | EXECUTION, IDLE |
| Architect | Software quality and backtesting | ANALYSIS, CHALLENGE, REPORT, IDLE |
| Penny | CEO and portfolio manager | REPORT, CHALLENGE, IDLE |

## Optional model reviewers
With `PENNY_MODEL_URL`/`PENNY_MODEL` set, Newton (approvals), Sage (changed rejections) and Architect have personas in `inference.py`. Each keeps its last 6 own notes as bounded memory. Replies are `ANALYSIS` or `CHALLENGE` only, with origin `model`.

## Hard rules
- Every non-IDLE message cites evidence (`ledger`, `market_quote`, `calculation`, `calibration`, `research`).
- A `confidence` value is rejected unless backed by `calibration` evidence.
- Model-originated messages (`Message.parse`, origin `model`) can never be VERDICT or EXECUTION, and the payload cannot claim deterministic origin.
- Challenges must reply to a retained message, so disagreements form inspectable threads.
- Messages are data: unknown fields, control characters and oversized text are rejected.
