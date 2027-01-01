"""Storage failure handling: a full or unwritable disk must pause cleanly and be reported."""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import app  # noqa: E402
import storage  # noqa: E402


def tearDownModule():
    _TMP.cleanup()


class ConnectTests(unittest.TestCase):
    def test_failed_setup_closes_connection(self):
        opened = []
        real_connect = sqlite3.connect

        def tracking_connect(path):
            connection = real_connect(path)
            opened.append(connection)
            return connection

        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(storage.sqlite3, "connect", tracking_connect), \
                mock.patch.object(storage, "migrate", side_effect=sqlite3.OperationalError("disk I/O error")):
            with self.assertRaises(sqlite3.OperationalError):
                storage.connect(Path(directory) / "x.sqlite3")
        with self.assertRaises(sqlite3.ProgrammingError):
            opened[0].execute("SELECT 1")  # closed


class StorageHealthTests(unittest.TestCase):
    def test_logs_once_per_outage_and_reports_recovery(self):
        health = app.StorageHealth()
        self.assertEqual(health.status(), {"ok": True, "error": None, "since": None, "failed_attempts": 0})
        with self.assertLogs(level="ERROR") as logs:
            for _ in range(5):
                health.failed(sqlite3.OperationalError("database or disk is full"))
        self.assertEqual(len(logs.records), 1)
        status = health.status()
        self.assertFalse(status["ok"])
        self.assertEqual(status["failed_attempts"], 5)
        self.assertIn("disk is full", status["error"])
        with self.assertLogs(level="WARNING") as logs:
            health.ok()
        self.assertIn("after 5 failed attempts", logs.output[0])
        self.assertTrue(health.status()["ok"])
        with self.assertNoLogs(level="WARNING"):
            health.ok()  # already healthy: silent


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.health = mock.patch.object(app, "STORAGE", app.StorageHealth())
        self.health.start()

    def tearDown(self):
        self.health.stop()
        self.server.shutdown()
        self.server.server_close()

    def get(self, path):
        try:
            # SEC-3: GETs must name the dashboard host, as the browser does; the test server's random port is not it.
            request = Request(self.base + path, headers={"Host": f"localhost:{app.PUBLIC_PORT}"})
            with urlopen(request, timeout=5) as response:  # nosec B310 - loopback test server
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def test_unwritable_storage_returns_503_with_status(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(app, "DB", Path(directory)):
            with self.assertLogs(level="ERROR"):
                for path in ("/api/state", "/api/competition", "/api/progress"):
                    code, body = self.get(path)
                    self.assertEqual(code, 503, path)
                    self.assertEqual(body["error"], "storage unavailable")
                    self.assertFalse(body["storage"]["ok"])

    def test_healthy_state_reports_storage_and_hides_journal(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(app, "DB", Path(directory) / "ok.sqlite3"):
            code, body = self.get("/api/state")
        self.assertEqual(code, 200)
        self.assertTrue(body["storage"]["ok"])
        self.assertNotIn("_journal", body)

    def test_state_omits_hourly_bars_the_browser_never_reads(self):
        # PERF-1: 52 days of hourly bars made /api/state ~270 KB, polled every 2 s.
        bars = [[f"2026-12-{day:02d}T{hour:02d}", "100.0"] for day in range(1, 29) for hour in range(24)]
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(app, "DB", Path(directory) / "bars.sqlite3"):
            state = app.load()
            state["bars"] = {coin: list(bars) for coin in ("BTC-USD", "ETH-USD")}
            app.save(state)
            code, body = self.get("/api/state")
            stored = app.load()
        self.assertEqual(code, 200)
        self.assertNotIn("bars", list(body))
        self.assertEqual(len(stored["bars"]["BTC-USD"]), len(bars), "bars must stay in the saved state")


if __name__ == "__main__":
    unittest.main()
