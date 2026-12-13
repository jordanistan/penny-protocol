# Roadmap / Obsidian-compatible task list

## Milestone 0: Starter
- [x] Paper-only wallet and Decimal accounting
- [x] Public ticker adapter and missing-feed rejection
- [x] Local office, eight role event streams, chart, pause/resume
- [x] Docker Compose and CI definition
- [x] Unit tests for starter engine
- [ ] Verify Docker build and live feed on owner's machine

## Milestone 1: Scientific simulation
- [x] Append-only fills, orders, equity and decision ledger with schema migration and export
- [x] Coinbase public WebSocket with reconnection, sequence handling, heartbeat and rate limits
- [x] Historical replay adapter and deterministic simulation clock; no future leakage
- [x] Bid/ask and depth-aware fills, partial fills, quote staleness, precision, minimum size, fee configuration
- [ ] Cash and buy-and-hold baselines on matching timestamps; compare after fees
- [x] Train/validation/test splits, walk-forward tests, uncertainty (Wilson, seeded bootstrap) and window-consistency controls (`validation.py`); multiple market regimes require operator-supplied real datasets
- [x] Calibration tooling: Brier score, ECE, binned reliability with Wilson intervals and a 30-sample minimum (`validation.calibration_report`). No probability model is fitted yet, so no EV-based entries exist.
- [x] Maximum drawdown, return, exposure, turnover, realized/unrealized P&L, net fees and risk metrics (offline ledger report, `metrics.py`)
- [ ] Surface ledger metrics in the dashboard and replay summary
- [x] Replay and outage integration tests (partial and total outages, recovery)

## Milestone 2: AI employees
- [x] Structured agent message protocol with provenance, timestamps, inputs and decision IDs (`protocol.py`)
- [x] Wire the message bus into the engine loop, HTTP API and office UI (decision threads, desk filter)
- [ ] Scout: market scan, Oracle: verified research, Newton: statistical estimates, Sage: strategy proposals
- [ ] Guardian: independent deterministic risk gate; Ace: paper fills only
- [ ] Architect: candidate testing in isolated workspace; Penny: team coordination and compounding
- [x] Optional shared small local model (Ollama or compatible adapter), one inference queue, bounded context and token budgets (`inference.py`, opt-in)
- [x] Read-only research tool with egress allowlist, no credentials, no arbitrary fetch targets, sanitized sources and prompt-injection tests (`research.py`, opt-in)
- [ ] Each agent has bounded memory, personality and observable work; no fabricated reports; explicit idle state
- [x] Strategy promotion requires human approval and out-of-sample evidence (eligibility checklist; switching the main portfolio stays a reviewed code change)

## Milestone 3: Game experience
- [x] Lightweight pixel-art headquarters: dependency-free 480×270 canvas, 11 rooms, 8 procedurally drawn employees (Phaser rejected: dependency and size)
- [x] Movement, meetings (challenges walk to the conference room), breaks (IDLE) and speech bubbles driven only by message-bus events
- [x] Click or arrow-key inspection of activity, recent messages, evidence and reply threads
- [x] Separate sandbox portfolios and strategy competition (`competition.py`, live and replay)
- [x] Achievements for robust testing, low drawdown and accuracy, not forced trading (`progression.py`); company levels with unlocks
- [x] Save/resume (persistent snapshot), ledger export, archived new-company profiles, level-based office upgrades. Accelerated replay visualization is in the backlog
- [x] Hidden-tab rendering/polling suspension, ≤30 FPS, reduced-motion support, keyboard navigation, screen-reader roster

## Milestone 4: Performance and release
- [x] Benchmark idle RAM, CPU and network on Omarchy (docs/PERFORMANCE.md: ~34 MiB, ≤0.13% of a core steady state). Browser CPU and long-run storage growth still to measure
- [x] Base image and CI actions pinned by digest/SHA, Dependabot, CycloneDX SBOM, Bandit, Trivy, secret/paper-only hygiene tests (CI scanners not yet observed running)
- [x] Threat model (docs/SECURITY-ARCHITECTURE.md); malicious input, stale feed, outage and restart-rebuild tests. Disk-full behavior is untested
- [x] Installation and backup/restore documented. Publishing a release awaits owner approval and a GitHub remote

## Future separate project, not in MVP
Real Coinbase execution requires explicit authorization, separate credentials with least privilege, an isolated service, order and loss caps, independent review, and emergency halt. No automated migration from game money to real funds.
