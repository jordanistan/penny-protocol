"""Capture real UI with an isolated temporary ledger (development tooling only)."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="penny-screenshots-") as data:
        env = {**os.environ, "PENNY_DB": str(Path(data) / "penny.sqlite3"),
               "PENNY_BIND": "127.0.0.1", "PENNY_RESEARCH": "0",
               "PENNY_MODEL_URL": "", "PENNY_REPORTS": str(Path(data) / "reports")}
        with subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env) as server:
            try:
                for _ in range(60):
                    if server.poll() is not None:
                        raise RuntimeError("Penny server exited")
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:8080/api/state", timeout=2) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        time.sleep(1)
                else:
                    raise RuntimeError("Penny API did not start")
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    page = browser.new_page(viewport={"width": 1440, "height": 960},
                                            reduced_motion="reduce")
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto("http://127.0.0.1:8080")
                    page.locator("#office").wait_for()
                    page.locator("#league tr").first.wait_for(timeout=60000)
                    page.wait_for_timeout(1500)
                    page.screenshot(path=str(OUT / "office.pending.png"))
                    page.locator(".columns").first.evaluate("el => el.scrollIntoView({block: 'start'})")
                    page.screenshot(path=str(OUT / "dashboard.pending.png"))
                    browser.close()
                    if errors:
                        raise RuntimeError("; ".join(errors))
                    for name in ("office", "dashboard"):
                        (OUT / f"{name}.pending.png").replace(OUT / f"{name}.png")
            finally:
                server.terminate()


if __name__ == "__main__":
    main()
