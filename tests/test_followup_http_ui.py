"""Follow-up fixes for HTTP controls and the dashboard (QA-2, 10-13, 18, 19; SEC-1, 3, 18, 20).

Each test names its defect ID from release-evidence/qa-report.md or security/security-report.md.
Fixtures are synthetic. Dashboard logic is exercised in Node from the <ui-logic> block of
web/index.html, the same way tests/test_office_paths.py runs the <office-paths> block.
"""
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import app  # noqa: E402
import reports  # noqa: E402
import storage  # noqa: E402
from engine import initial  # noqa: E402
from protocol import MessageBus  # noqa: E402

NODE = shutil.which("node")
HTML = (ROOT / "web/index.html").read_text()


def tearDownModule():
    _TMP.cleanup()


def ui(script):
    """Run the page's pure <ui-logic> block plus a harness in Node; return the JSON it prints."""
    block = re.search(r"// <ui-logic>.*?// </ui-logic>", HTML, re.S)
    if block is None:
        raise AssertionError("web/index.html has no <ui-logic> block")
    out = subprocess.run([NODE, "-e", block.group(0) + "\n(async()=>{" + script + "})().catch(e=>{console.error(e);process.exit(1)});"],
                         capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def frozen(at):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return at
    return Frozen


def events(db, text):
    return [e for e in storage.load(db, initial)["events"] if text in e["message"]]


class Server(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "penny.sqlite3"
        self.patches = [mock.patch.object(app, "STORAGE", app.StorageHealth()), mock.patch.object(app, "DB", self.db)]
        for p in self.patches:
            p.start()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def request(self, method, path, host=None, body=None, headers=None):
        host = f"localhost:{app.PUBLIC_PORT}" if host is None else host
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        sent = {"Host": host, **(headers or {})}
        if method == "POST":
            sent.setdefault("Origin", f"http://{host}")
        conn.request(method, path, body=body, headers=sent)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response, data


@unittest.skipUnless(NODE, "node is not installed")
class ControlMessageTests(unittest.TestCase):
    """QA-2: every failure said "confirmation did not match", and the 2 s refresh erased it."""

    def test_message_reports_the_real_server_reason(self):
        r = ui("""
          const reply = (status, text) => async () => ({ok: status < 300, status, text: async () => text});
          const out = {};
          for (const [k, status, text] of [['forbidden', 403, 'Forbidden'],
              ['storage', 503, '{"error": "storage unavailable"}'],
              ['phrase', 400, '{"error": "confirmation required: send {\\"confirm\\": \\"RESUME\\"}"}']]) {
            try { await sendControl('/api/resume-trading', {confirm: 'RESUME'}, reply(status, text)); out[k] = 'no error'; }
            catch (e) { out[k] = controlMessage('Release', e); }
          }
          try { await sendControl('/api/halt', {}, async () => { throw new TypeError('Failed to fetch'); }); }
          catch (e) { out.offline = controlMessage('Emergency stop', e); }
          console.log(JSON.stringify(out));""")
        self.assertIn("403", r["forbidden"])
        self.assertIn("503", r["storage"])
        self.assertIn("storage unavailable", r["storage"])
        self.assertIn('confirmation required', r["phrase"])
        self.assertIn("unreachable", r["offline"])
        for k in ("forbidden", "storage", "offline"):
            self.assertNotIn("confirmation did not match", r[k], k)

    def test_note_survives_refreshes_for_ten_seconds(self):
        r = ui("""
          const s = {status: 'market data received', source: 'feed', tick: 3, halted: false, paused: false};
          const note = {text: 'Emergency stop failed: Forbidden (HTTP 403)', until: 1000 + NOTE_MS};
          console.log(JSON.stringify({at2: statusLine(s, note, 3000), at9: statusLine(s, note, 9500),
                                      at11: statusLine(s, note, 11500), none: statusLine(s, null, 3000)}));""")
        self.assertIn("HTTP 403", r["at2"])
        self.assertIn("HTTP 403", r["at9"])
        self.assertNotIn("HTTP 403", r["at11"])
        self.assertIn("entries enabled", r["at11"])
        self.assertIn("entries enabled", r["none"])

    def test_handlers_no_longer_hard_code_the_reason(self):
        self.assertNotIn("confirmation did not match", HTML)
        self.assertRegex(HTML, r"function post\(path,body\)\{note=null;")  # the next control action clears the note


class ReportArchiveTests(unittest.TestCase):
    """QA-10: New company overwrote today's report and left the old company's reports listed."""

    def test_reports_are_archived_with_the_company_and_never_overwritten(self):
        at = datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(app, "datetime", frozen(at)):
            db = Path(d) / "penny.sqlite3"
            for company in ("first", "second"):
                storage.save(db, initial())
                reports.write(Path(d) / "reports", "2027-01-01", f"{company} company today")
                reports.write(Path(d) / "reports", "2026-12-31", f"{company} company yesterday")
                code, body = app.control("/api/new-company", {"confirm": "NEW COMPANY"}, db=db, bus=MessageBus())
                self.assertEqual(code, 200)
                self.assertEqual(reports.available(Path(d) / "reports"), [], "old reports must not stay listed")
            archive = Path(d) / "archive"
            ledgers = sorted(p.name[:-len(".sqlite3")] for p in archive.glob("*.sqlite3"))
            folders = sorted(p.name[:-len("-reports")] for p in archive.glob("*-reports"))
            self.assertEqual(len(ledgers), 2)
            self.assertEqual(folders, ledgers, "reports share the ledger's archive stamp")
            texts = sorted((archive / f"{f}-reports" / "2027-01-01.md").read_text() for f in folders)
            self.assertEqual(texts, ["first company today", "second company today"])
            self.assertTrue(body["archived"])


class HaltCarriesOverTests(unittest.TestCase):
    """QA-11: New company silently released an engaged emergency stop."""

    def test_new_company_stays_halted_until_typed_resume(self):
        with tempfile.TemporaryDirectory() as d:
            db, bus = Path(d) / "penny.sqlite3", MessageBus()
            app.control("/api/halt", {}, db=db, bus=bus)
            self.assertEqual(app.control("/api/new-company", {"confirm": "NEW COMPANY"}, db=db, bus=bus)[0], 200)
            fresh = storage.load(db, initial)
            self.assertTrue(fresh["halted"])
            self.assertEqual(fresh["cash"], "100")
            self.assertIn("EMERGENCY STOP", fresh["status"])
            self.assertTrue(events(db, "emergency stop stays engaged"))
            self.assertEqual(app.control("/api/resume-trading", {}, db=db, bus=bus)[0], 400)
            self.assertEqual(app.control("/api/resume-trading", {"confirm": "RESUME"}, db=db, bus=bus)[0], 200)
            self.assertFalse(storage.load(db, initial)["halted"])

    def test_halt_survives_a_disk_error_while_moving_reports(self):
        # Independent review: the stop was re-applied only after the report move, so a failed move
        # left a fresh, unhalted company that would trade on the next cycle.
        with tempfile.TemporaryDirectory() as d:
            db, bus = Path(d) / "penny.sqlite3", MessageBus()
            app.control("/api/halt", {}, db=db, bus=bus)
            folder = app.reports_dir(db); folder.mkdir(parents=True, exist_ok=True)
            (folder / "2027-01-01.md").write_text("synthetic report")
            with mock.patch.object(app.shutil, "move", side_effect=OSError(28, "No space left on device")):
                with self.assertRaises(OSError):
                    app.control("/api/new-company", {"confirm": "NEW COMPANY"}, db=db, bus=bus)
            self.assertTrue(storage.load(db, initial).get("halted"), "the new company must start halted")

    def test_new_company_without_a_halt_starts_normally(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "penny.sqlite3"
            storage.save(db, initial())
            app.control("/api/new-company", {"confirm": "NEW COMPANY"}, db=db, bus=MessageBus())
            self.assertFalse(storage.load(db, initial).get("halted"))


class NewsCacheTests(unittest.TestCase):
    """QA-12: the billboard served the archived company's cached headlines for up to 30 s."""

    def test_new_company_invalidates_the_billboard_cache(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(app, "DB", Path(d) / "penny.sqlite3"), \
                mock.patch.object(app, "REPORTS", Path(d) / "reports"), mock.patch.dict(app.NEWS_CACHE, {"at": time.monotonic(), "body": {"at": "old", "items": ["old company"]}}):
            storage.save(app.DB, initial())
            self.assertEqual(app.control("/api/new-company", {"confirm": "NEW COMPANY"}, bus=MessageBus())[0], 200)
            body = app.news_api(app.load(), datetime.now(timezone.utc), bus=MessageBus())
        self.assertNotEqual(body["at"], "old")


class IdempotentHaltTests(unittest.TestCase):
    """QA-13: release left "EMERGENCY STOP" in the status; repeated halt/release logged duplicate events."""

    def test_repeated_halt_and_release_log_one_event_each(self):
        with tempfile.TemporaryDirectory() as d:
            db, bus = Path(d) / "penny.sqlite3", MessageBus()
            for _ in range(2):
                self.assertEqual(app.control("/api/halt", {}, db=db, bus=bus), (200, {"ok": True, "halted": True}))
            for _ in range(2):
                self.assertEqual(app.control("/api/resume-trading", {"confirm": "RESUME"}, db=db, bus=bus),
                                 (200, {"ok": True, "halted": False}))
            self.assertEqual(len(events(db, "Emergency stop engaged")), 1)
            self.assertEqual(len(events(db, "Emergency stop released")), 1)

    def test_release_updates_status_immediately(self):
        with tempfile.TemporaryDirectory() as d:
            db, bus = Path(d) / "penny.sqlite3", MessageBus()
            app.control("/api/halt", {}, db=db, bus=bus)
            app.control("/api/resume-trading", {"confirm": "RESUME"}, db=db, bus=bus)
            self.assertNotIn("EMERGENCY STOP", storage.load(db, initial)["status"])


def luminance(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def expand(colour):
    colour = colour.lower()
    return "#" + "".join(ch * 2 for ch in colour[1:]) if len(colour) == 4 else colour


class AccessibilityTests(unittest.TestCase):
    """QA-18: news labels at 3.1:1 contrast; the aria-live roster was re-rendered on every message."""

    def label_colours(self):
        base = {"color": None, "background": None}
        classes = {}
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", HTML.split("</style>")[0]):
            props = dict((k.strip(), v.strip()) for k, v in (p.split(":", 1) for p in body.split(";") if ":" in p))
            for sel in selectors.split(","):
                sel = sel.strip()
                if sel == "#news .label":
                    base.update({k: props[k] for k in base if k in props})
                elif sel.startswith("#news .label."):
                    classes.setdefault(sel[len("#news .label."):], {}).update({k: props[k] for k in base if k in props})
        return {name: {**base, **props} for name, props in classes.items()}

    def test_every_news_label_meets_wcag_aa(self):
        labels = self.label_colours()
        self.assertTrue({"LIVE", "TODAY", "SECURITY", "BREAKING", "SANDBOX", "NEEDS"} <= set(labels))
        for name, pair in labels.items():
            ratio = contrast(expand(pair["color"]), expand(pair["background"]))
            self.assertGreaterEqual(ratio, 4.5, f"{name}: {pair['color']} on {pair['background']} is {ratio:.2f}:1")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_roster_dom_changes_only_when_content_changes(self):
        r = ui("""
          globalThis.document = {createElement: () => ({textContent: ''})};
          let writes = 0; const ul = {replaceChildren: (...kids) => { writes++; ul.kids = kids.map(k => k.textContent); }};
          const a = ['Penny, CEO: at the desk', 'Hex, Red team: idle'];
          const first = syncList(ul, a), same = syncList(ul, [...a]), changed = syncList(ul, [a[0], 'Hex, Red team: sweeping']);
          console.log(JSON.stringify({writes, first, same, changed, kids: ul.kids}));""")
        self.assertEqual(r["writes"], 2)
        self.assertEqual([r["first"], r["same"], r["changed"]], [True, False, True])
        self.assertEqual(r["kids"], ["Penny, CEO: at the desk", "Hex, Red team: sweeping"])
        self.assertIn("syncList($('roster')", HTML)


class StaleQuoteTests(Server):
    """QA-19: the UI marked quotes STALE after 120 s; the engine refuses them after max_quote_age_seconds (90)."""

    @unittest.skipUnless(NODE, "node is not installed")
    def test_stale_label_uses_the_server_limit(self):
        r = ui("""
          const now = Date.parse('2027-01-01T12:00:00Z'), ago = s => ({time: new Date(now - s * 1000).toISOString()});
          const at = max => ({execution_assumptions: {max_quote_age_seconds: max}});
          console.log(JSON.stringify([quoteLabel(ago(100), at(90), now), quoteLabel(ago(60), at(90), now),
                                      quoteLabel(ago(60), at(45), now), quoteLabel(ago(91), at(90), now)]));""")
        self.assertEqual(r, ["STALE", "60s", "STALE", "STALE"])
        self.assertNotIn("age>120", HTML)

    def test_state_always_reports_the_quote_age_limit(self):
        with mock.patch.object(app, "CONFIG", app.ExecutionConfig(max_quote_age_seconds=45)):
            response, data = self.request("GET", "/api/state")
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(data)["execution_assumptions"]["max_quote_age_seconds"], 45)


class ReviewedResumeTests(Server):
    """SEC-1: releasing a latched drawdown halt (risk_review) was one unconfirmed click that also reset the peak."""

    def latched(self):
        s = initial(); s["paused"] = True; s["peak"] = "120"; s["equity"] = "100"
        s["risk_review"] = "drawdown 16.7% from peak $120.00"
        storage.save(self.db, s)

    def test_resume_with_pending_review_needs_typed_phrase(self):
        self.latched()
        for body in (None, b"{}", b'{"confirm": "RESUME"}'):
            response, data = self.request("POST", "/api/resume", body=body,
                                          headers={"Content-Type": "application/json"} if body else None)
            self.assertEqual(response.status, 400, body)
            self.assertIn("REVIEWED", json.loads(data)["error"])
        s = app.load()
        self.assertTrue(s["paused"])
        self.assertEqual(s["peak"], "120")
        self.assertIn("risk_review", s)
        response, _ = self.request("POST", "/api/resume", body=b'{"confirm": "REVIEWED"}')
        self.assertEqual(response.status, 200)
        s = app.load()
        self.assertFalse(s["paused"])
        self.assertEqual(s["peak"], s["equity"])
        self.assertNotIn("risk_review", s)

    def test_plain_pause_and_resume_stay_one_click(self):
        storage.save(self.db, initial())
        for path, paused in (("/api/pause", True), ("/api/resume", False)):
            response, _ = self.request("POST", path)
            self.assertEqual(response.status, 200, path)
            self.assertEqual(app.load()["paused"], paused)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_dashboard_prompts_for_the_phrase_only_when_a_review_is_pending(self):
        r = ui("""
          const asked = [], ask = answer => q => { asked.push(q); return answer; };
          console.log(JSON.stringify({plain: resumeRequest({paused: true}, ask('x')),
            review: resumeRequest({paused: true, risk_review: 'drawdown 11%'}, ask('REVIEWED')),
            cancelled: resumeRequest({paused: true, risk_review: 'drawdown 11%'}, ask(null)), asked}));""")
        self.assertEqual(r["plain"], {})
        self.assertEqual(r["review"], {"confirm": "REVIEWED"})
        self.assertIsNone(r["cancelled"])
        self.assertEqual(len(r["asked"]), 2)
        self.assertIn("REVIEWED", r["asked"][0])
        self.assertIn("drawdown 11%", r["asked"][0])


class GetHostTests(Server):
    """SEC-3: GET requests skipped the Host check, so a DNS-rebinding page could read /api/state."""

    def test_rebinding_host_cannot_read(self):
        for path in ("/", "/api/state", "/api/messages", "/api/reports", "/api/news", "/api/research", "/nope"):
            for host in ("evil.example:8080", f"evil.example:{app.PUBLIC_PORT}", "", "localhost.evil.example:8080"):
                response, _ = self.request("GET", path, host=host)
                self.assertEqual(response.status, 403, (path, host))

    def test_dashboard_hosts_still_work(self):
        # install.sh and tools/capture-screenshots.py use localhost:8080 and 127.0.0.1:8080.
        for host in ("localhost:8080", "127.0.0.1:8080"):
            for path in ("/", "/api/state"):
                response, _ = self.request("GET", path, host=host)
                self.assertEqual(response.status, 200, (path, host))

    def test_remapped_port_only_accepts_that_port(self):
        with mock.patch.object(app, "PUBLIC_PORT", "18080"):
            self.assertEqual(self.request("GET", "/api/state", host="localhost:18080")[0].status, 200)
            self.assertEqual(self.request("GET", "/api/state", host="localhost:8080")[0].status, 403)

    def test_red_team_probe_covers_get_rebinding(self):
        # A Host check that trusts any name on the right port must be reported, on a remapped port too.
        for port in ("8080", "18080"):
            with mock.patch.object(app, "PUBLIC_PORT", port), \
                    mock.patch.object(app, "allowed_host", lambda host, p=port: host.endswith(f":{p}")):
                ok, detail = app.probe_control_origin()
            self.assertFalse(ok, port)
            self.assertIn("GET via rebinding host", leaked(detail))


class ProbePerAttackTests(unittest.TestCase):
    """QA-1 test strength: each probe attack must still catch its own flaw when the public port is not 8080."""

    FLAWS = {
        # attack name -> an allowed_origin with exactly that weakness (everything else correct)
        "cross-site page": lambda o, h, p: app_hosts(h, p) and o.startswith("http://"),
        "DNS rebinding": lambda o, h, p: h.endswith(f":{p}") and o == f"http://{h}",
        "missing origin": lambda o, h, p: app_hosts(h, p) and o in ("", f"http://{h}"),
        "origin/host mismatch": lambda o, h, p: app_hosts(h, p) and o in (f"http://localhost:{p}", f"http://127.0.0.1:{p}"),
        "other port": lambda o, h, p: h.rsplit(":", 1)[0] in ("localhost", "127.0.0.1") and o == f"http://{h}",
    }

    def test_each_attack_catches_its_own_flaw_on_a_remapped_port(self):
        for port in ("18080", "8080"):
            for name, flaw in self.FLAWS.items():
                with self.subTest(port=port, attack=name), mock.patch.object(app, "PUBLIC_PORT", port), \
                        mock.patch.object(app, "allowed_origin", lambda o, h, f=flaw, p=port: f(o, h, p)):
                    ok, detail = app.probe_control_origin()
                    self.assertFalse(ok, detail)
                    self.assertIn(name, leaked(detail))


def app_hosts(host, port):
    return host in (f"localhost:{port}", f"127.0.0.1:{port}")


def leaked(detail):
    return detail.split("accepted: ", 1)[1].split(", ") if detail.startswith("accepted: ") else []


class BoundedFeedTests(unittest.TestCase):
    """SEC-18: public REST responses were parsed with json.load and no size cap."""

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

    def run_fetch(self, fn, body):
        with mock.patch.object(app, "urlopen", lambda *a, **k: self.Response(body)), \
                mock.patch.object(app, "parse_book", lambda raw: raw), mock.patch.object(app, "parse_product", lambda raw, c: raw):
            return fn("BTC-USD")[1]

    def test_oversized_responses_are_rejected(self):
        big = b'{"ok": true}' + b" " * app.MAX_REST_BYTES
        for fn in (app.fetch, app.fetch_rule):
            with self.assertLogs(level="WARNING"):
                self.assertIsNone(self.run_fetch(fn, big), fn.__name__)

    def test_normal_responses_still_parse(self):
        for fn in (app.fetch, app.fetch_rule):
            self.assertEqual(self.run_fetch(fn, b'{"ok": true}' + b" " * 1000), {"ok": True})
        self.assertEqual(app.MAX_REST_BYTES, 1 << 20)


class ServerHeaderTests(Server):
    """SEC-20: the Server header disclosed the Python version."""

    def test_server_header_is_neutral(self):
        for path in ("/", "/api/state"):
            response, _ = self.request("GET", path)
            server = response.getheader("Server") or ""
            self.assertNotIn("Python", server)
            self.assertNotRegex(server, r"\d+\.\d+")


class ContentLengthTests(Server):
    """Reviewer note: a non-numeric Content-Length was answered 413 "body too large" instead of 400."""

    def post_raw(self, length):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            host = f"localhost:{app.PUBLIC_PORT}"
            sock.sendall(f"POST /api/halt HTTP/1.1\r\nHost: {host}\r\nOrigin: http://{host}\r\n"
                         f"Content-Length: {length}\r\n\r\n".encode("latin-1"))
            return sock.recv(200)

    def test_malformed_length_is_400_and_large_is_413(self):
        for bad in ("abc", "-1", "²", "1e3"):
            self.assertRegex(self.post_raw(bad), rb"^HTTP/1\.[01] 400 ", bad)
        self.assertRegex(self.post_raw("9999"), rb"^HTTP/1\.[01] 413 ")
        self.assertFalse(app.load().get("halted"))


if __name__ == "__main__":
    unittest.main()
