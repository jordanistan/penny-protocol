# Handoff

Shared state for the next coding agent (Claude Code or Codex). Update at the end of every task.

## Last completed task
Hardening pass by Claude Code, 2026-12-13 (branch `claude/hardening-pass`):
- Python 3.13 runtime with pip removed from the image.
- Streamed ledger reads, with tail-only loading on restart.
- Folding of exact repeat messages, with model reviews holding their target.
- Clear 503 reporting and automatic recovery when storage fails (disk full).
- Office doorways and wall-aware routing, tested in Node.

## Branches (stacked; merge in this order)
`main` holds Codex's Milestone 1 work (including the benchmark work, committed unchanged as `18b78d4`) and all earlier Claude branches, merged 2026-12-13. Remote: `git@github.com:jordanistan/penny-protocol.git`. The old feature branches and the `../penny-protocol-claude` worktree are now redundant, but were kept because branches are never deleted without the owner.

Open:
1. `claude/hardening-pass`: this pass, from `main`.
2. Dependabot PRs #2–#5 (actions/checkout 7.0.1, setup-python 7.1.0, upload-artifact 7.0.2, trivy-action 0.36.0): CI green, waiting for the owner to merge. Automated merging was declined by the session's permission system.
3. Dependabot PR #1 (python 3.13-slim) failed Trivy on pip's vendored urllib3/setuptools. It is superseded by `claude/hardening-pass` and can be closed.

## Merge notes
- `.github/workflows/ci.yml`: `claude/hardening-pass` changes only `python-version`; the Dependabot PRs change only `uses:` lines. Either merge order should apply cleanly.

## Implementation status
- Milestone 0: done (owner-machine Docker verified in this session).
- Milestone 1: done, except multi-regime studies, which need real historical datasets.
- Milestone 2: done. The probability model and EV-gated entries are deliberately absent: no calibrated model exists yet.
- Milestone 3: done (canvas office, inspection, competition, achievements, save/export, upgrades, accessibility).
- Milestone 4: mostly done. See "Known defects" for the open parts.

## Tests
`python3 -m unittest discover -s tests`: **187 passed** on `claude/hardening-pass`, 2026-12-13. The office routing tests need `node` and are skipped without it; GitHub runners have it. CI runs Python 3.13, Bandit, the SBOM, a docker build and Trivy, and all passed on this branch.

## Known defects / open items
- Emergency stop also freezes exits; positions keep their market risk during a halt (by design, documented).
- The ledger has no rotation. Restart now reads only the newest 2,000 rows, but the database itself grows without bound (≈ 3 rows per 30 s cycle).
- Office motion was checked in headless Chromium only: doorways render, routing has no wall crossings (Node test), and there were no console errors. A check in a real, visible browser and a browser CPU measurement are still outstanding; the Claude-in-Chrome extension was not connected.
- `apt-get upgrade` at build time means OS package versions depend on the build date. The base digest stays pinned.

## Outstanding security concerns
- POST controls rely on loopback plus an Origin/Host check, with no user authentication (single-user machine assumption).
- The research injection filter is a tripwire; isolation is the real control.
- The owner's only local model is an "unfiltered" Llama variant. Validation doesn't depend on alignment, but a mainstream instruct model is recommended.
- SEC source excluded pending the owner's decision on declaring a contact in the User-Agent.

## Architectural decisions
See `docs/decisions/0001`–`0005`: stdlib-only runtime, deterministic authority, opt-in egress, archive-not-delete, canvas office.

## Next recommended tasks
1. Owner: merge Dependabot PRs #2–#5 and `claude/hardening-pass`, close #1, then run `docker compose up --build -d` in `~/Work/penny-protocol`.
2. Record live public quotes to replay JSONL (opt-in, size-capped) to build real multi-regime datasets.
3. Engine strategy plug-in so an owner-approved, promoted strategy can drive the main wallet.
4. Probability model with recorded forecasts and calibration-gated EV.
5. Ledger archiving or rotation policy (decision record first: append-only is a deliberate guarantee).

## Instructions for the next agent
Read AGENTS.md, this file, docs/ROADMAP.md and the tail of docs/DEVLOG.md. Check `git status` in every worktree before editing; never commit another agent's uncommitted files. Use `claude/<feature>` or `codex/<feature>` branches. Keep runtime code stdlib-only; `tests/test_repo_hygiene.py` will fail on authenticated or order code.
