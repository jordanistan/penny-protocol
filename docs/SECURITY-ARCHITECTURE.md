# Security architecture and threat model

Penny Protocol is a local, paper-only research game. The most important property is that **no code path can move real money**. There are no credentials, no authenticated endpoints and no order submission. `tests/test_repo_hygiene.py` fails the build if authenticated Coinbase headers, brokerage URLs, order paths, `subprocess`/`eval`/`exec` or the Docker socket appear in runtime code. Structural (AST) checks over every runtime `.py` at any depth (excluding `tests/`, `tools/` and `release-evidence/`) also ban `importlib`, `__import__`, `pickle`, `marshal`, `ctypes`, `os.exec*`/`os.spawn*` and any import that is not stdlib or a local module; compose is parsed for exact loopback ports, named volumes only and no host namespaces or privileges; every workflow must pin actions by commit SHA and use the image's Python minor version.

## Assets
| Asset | Why it matters |
|---|---|
| Paper-only boundary | Prevents real financial loss |
| Scientific ledger (append-only SQLite) | Credibility of results; triggers reject UPDATE/DELETE and INSERT OR REPLACE (schema v2 trigger plus `recursive_triggers` on every connection); they guard against code defects, not against someone with write access to the file |
| Owner's machine | Must stay responsive and uncompromised |
| Local model and prompts | Must not leak off-host |

## Trust boundaries and controls
| Boundary | Threats | Controls |
|---|---|---|
| Coinbase public WebSocket/REST | Malformed or hostile data, stale feed, outage | Fixed host, 1 MiB frames, schema and product validation, quote age limits, abstain on incomplete data, no fabrication |
| Research feeds (`research.py`, opt-in) | SSRF, DNS rebinding, XML bombs/XXE, prompt injection, huge responses | Code-constant HTTPS sources, no redirects, public-IP check with pinned connection, 1 MiB/10 s, strict UTF-8 only (no UTF-16/32, BOMs other than UTF-8, or other declared encodings) with DOCTYPE/ENTITY rejection over the whole decoded document, NAT64-of-private and multicast addresses rejected, headlines unescaped before tag stripping with `<`/`>` removed, sanitizing, injection tripwire; research never reaches decisions |
| Local model (`inference.py`, opt-in) | Prompt injection, authority escalation, data exfiltration, runaway cost | Loopback/private endpoint only (malformed URL, bad port or any userinfo disables the model), server token counts must be non-negative integers and are clamped, no tools, quoted-data prompt, `{kind, summary}` schema, `Message.parse(origin="model")` cannot VERDICT/EXECUTE, one queue of 4, 20k tokens/h |
| Browser → local HTTP API | CSRF, DNS rebinding, remote access | Binds 127.0.0.1 (Compose publishes loopback only); every request, GET included, must carry a loopback Host at `PENNY_PUBLIC_PORT` (default 8080), so a DNS-rebinding page can neither read nor act; POSTs also require the matching same-origin `Origin`; typed confirmations for release (`RESUME`), new company (`NEW COMPANY`) and resuming after a latched drawdown halt (`REVIEWED`); 256-byte bodies; `X-Frame-Options: DENY` and CSP `frame-ancestors 'none'`; 30 s per-request socket timeout; neutral `Server` header; read-only GET APIs with allowlisted parameters |
| Operator replay files | Malicious JSONL | Size-bounded lines, strict schema, provenance required, never executed |
| Container | Escape, privilege abuse | Non-root UID 10001, read-only root, `cap_drop: ALL`, `no-new-privileges`, 256 MB / 0.5 CPU limits, no Docker socket, digest-pinned base image |
| Supply chain | Malicious dependency or action | Zero third-party runtime packages, CI actions pinned by commit SHA, Dependabot, SBOM artifact, Bandit SAST with a fail-closed JSON guard (tested by execution), Trivy image scan; the screenshot workflow runs Playwright (version-pinned, not hash-pinned) in a read-only job, and only a git-only job holds `contents: write` |

## Agent permissions (enforced in code)
Only Guardian can produce verdicts, and only deterministic code can do so; only Ace records executions. Sandbox strategies and models can only *request*. `guardian.py` and the engine apply fixed risk checks. No agent can change permissions, run shell commands, browse arbitrary URLs, read user files or modify code.

## Emergency stop
`POST /api/halt` stops every simulated order path (main and sandbox). Release needs a typed `RESUME`. Open positions are not liquidated during a halt; the main wallet is still marked to market with fresh quotes (valuation only), and the status says when the −15% emergency exit is being blocked by the stop. A halt carries over to a New company.

## Residual risks
- Regex injection filtering is a tripwire, not a classifier; the structural isolation is the real control.
- Pause/halt endpoints have no authentication beyond loopback and Origin. Any local process can call them, which is acceptable on a single-user machine but not for a shared host.
- A digest-pinned base image needs Dependabot or manual bumps for OS security fixes.
- Bandit and Trivy run only in CI; their first run has not been observed yet (see DEVLOG).
