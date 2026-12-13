# Testing

```sh
python3 -m unittest discover -s tests -v
python3 tools/sbom.py > sbom.cdx.json
```

- Unit tests use only the standard library. Fixtures are labeled synthetic and never support performance claims.
- Network-facing code (WebSocket, research, model) is tested offline with injected transports; live checks are recorded in DEVLOG with dates.
- `tests/test_repo_hygiene.py` enforces no secrets, no authenticated or order paths, loopback/unprivileged Compose, SHA-pinned CI actions and SBOM coverage.
- CI runs the tests, Bandit (medium+), the SBOM, a Docker build and a Trivy scan (HIGH/CRITICAL, fixed only).
- Manual: run the office in a real browser and confirm walking, bubbles, inspector and controls.
