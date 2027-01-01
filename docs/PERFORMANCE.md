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
- Browser: ~30 FPS only while someone walks or jumps, otherwise ~8 FPS. `requestAnimationFrame` and all polling stop while the tab is hidden. Static scenery is cached, and each text line is cached as one image (bounded, 256 entries).
- Office frame cost, measured 2026-12-13 in headless Chromium with software rendering (`--disable-gpu`, so an upper bound) over 300 frames: 1.0–1.2 ms at 2× with no speech bubbles, and 1.3–1.6 ms with all 8 bubbles open. At 4× (HiDPI): 3.1 ms and 3.4–4.3 ms, mostly the final upscale, which a GPU-composited browser does almost for free. Before line caching, 8 bubbles cost 4.4 ms (2×) and 7.7 ms (4×).

## Hi-bit office (decision 0007, 2027-01-01)
Measured in headless Chromium (`--disable-gpu`, 1280×1100, DPR 1) with Chrome's `TaskDuration` over 10 s of natural running, on the same machine:

  | Build | Busy, idle | Busy, everyone walking | Script time, walking | JS heap |
  |---|---|---|---|---|
  | Old NES renderer | 16.9% | 24.4% | 6.0% | 2.3 MB |
  | Hi-bit renderer | 18.1% | 25.4% | 12.0% | 2.5–3.2 MB |

  Most of the busy time is headless software compositing of the whole page, and it is common to both builds. Synthetic `frame()` timing (`tools/office-shot.mjs`, all 9 bubbles open) rose from 0.9 ms to 3–5 ms median, but it is dominated by forced rasterization and is noisy, so the `TaskDuration` numbers above are the ones to compare.
  Canvas memory is not in the JS heap. The 960×540 buffer, scenery and base images take about 2 MB each, against about 0.5 MB each for the old 480×270 ones. A scenery rebuild briefly adds about 4 MB of temporary layers, and the on-screen canvas takes 480·scale × 270·scale × 4 bytes, the same as before. Expect about 5–6 MB more native memory than the NES renderer.

## Not measured yet
- Browser CPU while viewing the office (needs a real, non-headless session).
- Long-run growth: the ledger grows by about 4 records per cycle (~11.5k/day) and has no rotation yet. A restart reads only the newest 2,000 rows.
- Model inference: one observed review took 37 s on the owner's 3.6B F16 model on this machine. Ollama's own CPU/RAM is outside the container and was not sampled.
