# Performance

Targets from the brief (engineering targets, not guarantees): background CPU < 5%, container memory ≤ 256 MB, no GPU, ~30 FPS while viewing, no rendering when hidden.

## Measured (2026-12-12, owner's Omarchy machine)
Container built from `claude/milestone-completion`, running read-only with the Compose limits (256 MB, 0.5 CPU), live public WebSocket, `PENNY_RESEARCH=1`, no model. Eleven `docker stats` samples about 13 s apart (~3 min):

| Metric | Result |
|---|---|
| CPU, first sample (startup + first research fetch) | 51.6% of one core, one-off |
| CPU, steady state | 0.03–0.13% of one core |
| Memory | 24.0 MiB at start → 33.7 MiB steady (13% of the 256 MiB cap) |
| Network in, ~3 min | ≈1.6 MB, mostly the one-time research feed downloads; WebSocket ≈ 10 KB/min afterwards |
| Image size | 151.9 MB uncompressed (python:3.13-slim + security updates + app, pip removed); measured 2026-12-13 |

Earlier single samples: 28.65 MiB / 0.09% (message bus), 32.62 MiB / 0.06% (research enabled).

## Design choices that keep it light
- One WebSocket connection; REST only as a fallback. Research at most once per source per 15 min. Model reviews are rare (approvals, plus changed rejections at most every 15 min) on one queue.
- Bounded memory everywhere: 500 messages, 160 events, 720 curve points, 60 mids per product, 288 sandbox curve points, 200 sandbox P&Ls.
- Browser: ≤30 FPS canvas; `requestAnimationFrame` and all polling stop while the tab is hidden.

## Not measured yet
- Browser CPU while viewing the office (needs a real, non-headless session).
- Long-run growth: the ledger grows by about 4 records per cycle (~11.5k/day) and has no rotation yet; `rebuild_bus` reads all rows before taking the tail.
- Model inference: one observed review took 37 s on the owner's 3.6B F16 model on this machine. Ollama's own CPU/RAM is outside the container and was not sampled.
