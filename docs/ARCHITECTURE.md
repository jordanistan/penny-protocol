# Architecture

One stdlib-only Python process (≈256 MB cap) with a static browser client. No third-party runtime packages.

```
Coinbase public WS/REST ─► websocket_feed / marketdata ─► app.worker (every 30 s)
                                                          │
           ┌──────────────────────────────────────────────┤
           ▼                                              ▼
   engine.step (main $100 wallet)            competition.step (8 sandboxes)
     execution.py fills · guardian rules       guardian.py · execution.py
           │ ledger records                               │ leaderboard
           ▼                                              ▼
   storage.py (SQLite, append-only ledger + snapshot) ◄── progression.py
           │
           ▼
   protocol.messages_from_journal ─► MessageBus ◄── research.py (opt-in, Oracle)
                                        │  ▲
                                        │  └── inference.py (opt-in model reviewers)
                                        ▼
                         HTTP GET /api/* ─► web/index.html (canvas office)
```

| Module | Responsibility |
|---|---|
| `engine.py` | Main paper wallet: daily slow trend rule on hourly bars, exits, Guardian gate, ledger records |
| `candles.py` | Public hourly candles that seed the trend rule's history at startup (fixed host, validated, never interpolated) |
| `execution.py` | Conservative fills: level-one depth, precision, minimums, fees, slippage |
| `guardian.py` | Deterministic entry checks and stop-loss for sandboxes |
| `competition.py` | Isolated strategy sandboxes, leaderboard, promotion checklist |
| `metrics.py` / `validation.py` | Performance, risk, walk-forward, uncertainty, calibration |
| `replay.py` | Deterministic historical replay with simulation clock |
| `protocol.py` | Validated agent messages, permissions, message bus |
| `research.py` | Opt-in fixed-source RSS gateway for Oracle |
| `inference.py` | Opt-in shared local model reviewers |
| `progression.py` | Levels and achievements |
| `storage.py` | SQLite snapshot and append-only ledger |
| `app.py` | Threads, HTTP API, operator controls |

Threads: WebSocket feed, engine worker, optional research worker, optional model worker, HTTP server. A single `LOCK` serializes state load/save. See `docs/decisions/` for the reasoning behind major choices.
