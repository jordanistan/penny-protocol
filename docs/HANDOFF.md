# Handoff

Shared state for the next coding agent (Claude Code or Codex). Update at the end of every task.

## Last completed task
Ledger performance and risk metrics (`metrics.py`, `tests/test_metrics.py`) — Claude Code, 2026-12-12.

## Branches
- `main` — v0.1 starter.
- `codex/m1-scientific-simulation` — Codex Milestone 1 work. At handoff time its working tree held **uncommitted** timestamp-matched benchmark work (`benchmarks.py`, `tests/test_benchmarks.py`, edits to `replay.py`, `Dockerfile`, `README.md`, `docs/`). Its DEVLOG reports 43 tests passing; Claude Code did not commit or modify it.
- `claude/risk-metrics` — this task, branched from `1c8899e` in a separate worktree (`../penny-protocol-claude`). Not pushed; no remote is configured.

## Implementation status
Milestone 0 done except owner-machine Docker verification. Milestone 1: ledger, WebSocket, replay, execution model, benchmarks (Codex, uncommitted), metrics (this branch) done. Remaining: walk-forward/splits, calibrated probabilities, replay/outage integration tests. Milestones 2–4 not started.

## Modified files (this task)
`metrics.py` (new), `tests/test_metrics.py` (new), `README.md`, `docs/ROADMAP.md`, `docs/DEVLOG.md`, `docs/HANDOFF.md` (new).

## Tests
`python3 -m unittest discover -s tests -v` — 61 passed on `claude/risk-metrics`.

## Merge notes
`docs/DEVLOG.md` will conflict trivially with Codex's appended benchmark section: keep both sections. `README.md` and `docs/ROADMAP.md` edits touch different lines from Codex's changes. `metrics.py` is not copied into the Docker image (offline analysis tool).

## Known defects / limitations
- Exposure is unweighted across marks. Sharpe/Sortino need operator-stated periods per year.
- Equity marks assume full position liquidates at best bid (pre-existing).

## Outstanding security concerns
- No research gateway yet; SSRF/egress allowlist required before any agent fetches external content (see SECURITY.md).
- CI actions not pinned by SHA; no SBOM or dependency/container scanning yet (Milestone 4).

## Next recommended task
1. Owner/Codex: commit benchmark work on `codex/m1-scientific-simulation`, then merge `claude/risk-metrics`.
2. Walk-forward train/validation/test splits over replay frames, reusing `metrics.summarize_ledger` per window (Codex's planned next item; coordinate before starting).
3. Surface metrics in replay summary and dashboard.

## Instructions for the next agent
Read AGENTS.md, this file, docs/ROADMAP.md and the tail of docs/DEVLOG.md. Check `git status` on every branch/worktree before editing; do not commit another agent's uncommitted files. Use `claude/<feature>` or `codex/<feature>` branches.
