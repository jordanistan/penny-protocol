# Handoff

Shared state for the next coding agent (Claude Code or Codex). Update at the end of every task.

## Last completed task
Opt-in shared local model reviewers (`inference.py`), after the opt-in research gateway (`research.py`) and the agent message protocol wired into `app.py`/API/UI — Claude Code, 2026-12-12, branch `claude/agent-protocol` (stacked on `claude/risk-metrics`).
Previous: ledger performance and risk metrics (`metrics.py`) on `claude/risk-metrics`.

## Branches
- `main` — v0.1 starter.
- `codex/m1-scientific-simulation` — Codex Milestone 1 work. At handoff time its working tree held **uncommitted** timestamp-matched benchmark work (`benchmarks.py`, `tests/test_benchmarks.py`, edits to `replay.py`, `Dockerfile`, `README.md`, `docs/`). Its DEVLOG reports 43 tests passing; Claude Code did not commit or modify it.
- `claude/agent-protocol` — message protocol, branched from `claude/risk-metrics`; merge that branch first.
- `claude/risk-metrics` — metrics, branched from `1c8899e` in a separate worktree (`../penny-protocol-claude`). Not pushed; no remote is configured.

## Implementation status
Milestone 0 done except owner-machine Docker verification. Milestone 1: ledger, WebSocket, replay, execution model, benchmarks (Codex, uncommitted), metrics (this branch) done. Remaining: walk-forward/splits, calibrated probabilities, replay/outage integration tests. Milestone 2: message protocol and journal-to-conversation translator done and live in `app.py`, `/api/messages` and the Decision threads UI panel. Milestones 3–4 not started.

## Modified files
`claude/agent-protocol`: `inference.py` (new), `tests/test_inference.py` (new), `docs/AGENT-PROFILES.md`, `research.py` (new), `tests/test_research.py` (new), `compose.yaml`, `SECURITY.md`, `protocol.py` (new), `tests/test_protocol.py` (new), `tests/test_app_messages.py` (new), `app.py`, `storage.py`, `tests/test_storage.py`, `web/index.html`, `Dockerfile`, `README.md`, `docs/AGENT-PROFILES.md` (new), `docs/ROADMAP.md`, `docs/DEVLOG.md`, `docs/HANDOFF.md`.
`claude/risk-metrics`: `metrics.py` (new), `tests/test_metrics.py` (new), `README.md`, `docs/ROADMAP.md`, `docs/DEVLOG.md`, `docs/HANDOFF.md` (new).

## Tests
`python3 -m unittest discover -s tests -v` — 117 passed on `claude/agent-protocol`; 61 on `claude/risk-metrics`.

## Merge notes
`docs/DEVLOG.md` will conflict trivially with Codex's appended benchmark section: keep both sections. `Dockerfile` COPY line conflicts with Codex's (it adds `benchmarks.py`, this adds `protocol.py research.py inference.py`): keep both files. `README.md` and `docs/ROADMAP.md` edits touch different lines from Codex's changes. `metrics.py` is not copied into the Docker image (offline analysis tool).

## Known defects / limitations
- Exposure is unweighted across marks. Sharpe/Sortino need operator-stated periods per year.
- Idle/report messages each cycle limit the 500-message window to ~2 h of quiet operation; consider collapsing repeated idle notices.
- Equity marks assume full position liquidates at best bid (pre-existing).

## Outstanding security concerns
- Research gateway injection filter is a regex tripwire. Before any language model reads research text, add a model-side wrapper that delimits it as quoted data and schema-validates outputs (`Message.parse`).
- The owner's only local model is an "unfiltered" Llama variant. Output validation does not depend on model alignment, but a mainstream instruct model is recommended.
- SEC source excluded pending owner decision on declaring a contact in the User-Agent.
- CI actions not pinned by SHA; no SBOM or dependency/container scanning yet (Milestone 4).

## Next recommended task
1. Owner/Codex: commit benchmark work on `codex/m1-scientific-simulation`, then merge `claude/risk-metrics`.
2. Walk-forward train/validation/test splits over replay frames, reusing `metrics.summarize_ledger` per window (Codex's planned next item; coordinate before starting).
3. Surface metrics in replay summary and dashboard.
4. Strategy promotion gate (Milestone 2): isolated sandbox portfolios, with human approval plus out-of-sample evidence required before promotion; pairs with walk-forward.
5. Game experience (Milestone 3): replace CSS desks with a lightweight canvas office driven by message-bus events.
6. Collapse repeated idle/report messages so the 500-message window covers longer periods.

## Instructions for the next agent
Read AGENTS.md, this file, docs/ROADMAP.md and the tail of docs/DEVLOG.md. Check `git status` on every branch/worktree before editing; do not commit another agent's uncommitted files. Use `claude/<feature>` or `codex/<feature>` branches.
