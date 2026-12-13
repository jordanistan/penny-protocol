# Handoff

Shared state for the next coding agent (Claude Code or Codex). Update at the end of every task.

## Last completed task
Milestone completion pass by Claude Code, 2026-12-12: walk-forward/calibration, sandbox strategy competition with Guardian rules and promotion gate, progression and achievements, emergency stop and archived reset, canvas pixel office, supply-chain hardening, measured performance, and the full docs set.

## Branches (stacked; merge in this order)
1. `codex/m1-scientific-simulation`: Codex's Milestone 1 work. Its working tree still holds **uncommitted** benchmark work (`benchmarks.py`, `tests/test_benchmarks.py`, edits to `replay.py`, `Dockerfile`, `README.md`, `docs/`), reported by Codex as 43 tests passing. Claude Code never touched it.
2. `claude/risk-metrics` (from `1c8899e`): `metrics.py`.
3. `claude/agent-protocol`: message protocol, bus wiring/UI, research gateway, model reviewers, storage connection fix.
4. `claude/milestone-completion`: everything listed under "Last completed task".

All Claude branches live in the worktree `../penny-protocol-claude`. No remote is configured, so nothing is pushed and no PR exists.

## Merge notes
- `Dockerfile` COPY line: keep the union of files, `benchmarks.py` (Codex) plus `protocol.py research.py inference.py metrics.py guardian.py competition.py progression.py` (Claude). The `FROM` line is now digest-pinned. `tools/sbom.py` and `tests/test_repo_hygiene.py` read the COPY line.
- `docs/DEVLOG.md`, `README.md`, `docs/ROADMAP.md`: both sides appended; keep both.
- `replay.py`: untouched by Claude; Codex's benchmark edits apply cleanly. `validation.py` and `competition.py` import from `replay` without modifying it.

## Implementation status
- Milestone 0: done (owner-machine Docker verified in this session).
- Milestone 1: done, except multi-regime studies, which need real historical datasets.
- Milestone 2: done. The probability model and EV-gated entries are deliberately absent: no calibrated model exists yet.
- Milestone 3: done (canvas office, inspection, competition, achievements, save/export, upgrades, accessibility).
- Milestone 4: mostly done. See "Known defects" for the open parts.

## Tests
`python3 -m unittest discover -s tests -v` — **162 passed** on `claude/milestone-completion` (2026-12-12).

## Known defects / open items
- The first CI run of Bandit and Trivy has not been observed. The Trivy job may fail on newly published base-image CVEs until Dependabot bumps the digest.
- Emergency stop also freezes exits; positions keep their market risk during a halt (by design, documented).
- Straight-line walking (no pathfinding). Headless verification of motion was partial; check in a real browser.
- Idle and report messages each cycle limit the 500-message window to about 2 hours of quiet time.
- The ledger has no rotation; `iter_ledger` reads all rows on restart.
- Older storage tests leak connections in the test run only.
- Browser CPU and disk-full behavior are unmeasured.

## Outstanding security concerns
- POST controls rely on loopback plus an Origin/Host check, with no user authentication (single-user machine assumption).
- The research injection filter is a tripwire; isolation is the real control.
- The owner's only local model is an "unfiltered" Llama variant. Validation doesn't depend on alignment, but a mainstream instruct model is recommended.
- SEC source excluded pending the owner's decision on declaring a contact in the User-Agent.

## Architectural decisions
See `docs/decisions/0001`–`0005`: stdlib-only runtime, deterministic authority, opt-in egress, archive-not-delete, canvas office.

## Next recommended tasks
1. Owner: commit Codex's benchmark work, add a GitHub remote, merge the branches in order, then watch the first CI run.
2. Record live public quotes to replay JSONL (opt-in, size-capped) to build real multi-regime datasets.
3. Engine strategy plug-in so an owner-approved, promoted strategy can drive the main wallet.
4. Probability model with recorded forecasts and calibration-gated EV.
5. Shadow-trading and accelerated replay visualization.

## Instructions for the next agent
Read AGENTS.md, this file, docs/ROADMAP.md and the tail of docs/DEVLOG.md. Check `git status` in every worktree before editing; never commit another agent's uncommitted files. Use `claude/<feature>` or `codex/<feature>` branches. Keep runtime code stdlib-only; `tests/test_repo_hygiene.py` will fail on authenticated or order code.
