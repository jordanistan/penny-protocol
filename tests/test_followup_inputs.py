"""Follow-up tests for security findings SEC-7, SEC-12, SEC-13, SEC-14 and SEC-15.

Everything here is offline: resolvers, transports and chat functions are injected.
"""
import json
import os
import socket
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("PENNY_DB", str(Path(_TMP.name) / "import.sqlite3"))

import inference  # noqa: E402
import research  # noqa: E402
from engine import initial, record  # noqa: E402
from inference import InferenceError, InferenceService, validate_endpoint  # noqa: E402
from protocol import Evidence, Message, MessageBus  # noqa: E402
from research import ResearchError, Source, parse_feed, public_addresses  # noqa: E402
from storage import SCHEMA_VERSION, connect, iter_ledger, load, save  # noqa: E402

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
SRC = Source("fed", "Federal Reserve press releases", "https://www.federalreserve.gov/feeds/press_all.xml",
             ("www.federalreserve.gov",))
ITEM = ("<item><title>{title}</title><link>https://www.federalreserve.gov/a.htm</link>"
        "<pubDate>Fri, 11 Dec 2026 14:00:00 -0500</pubDate><description>d</description></item>")


def feed(title="T", prologue="", declaration='<?xml version="1.0"?>'):
    return f'{declaration}{prologue}<rss version="2.0"><channel>{ITEM.format(title=title)}</channel></rss>'


def tearDownModule():
    _TMP.cleanup()


def resolver(*addresses):
    def resolve(host, port, type=0):
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port))
                for a in addresses]
    return resolve


class XmlDeclarationGuardTests(unittest.TestCase):
    """SEC-7: the DOCTYPE/ENTITY guard must not depend on encoding or position."""

    ENTITY = '<!DOCTYPE r [<!ENTITY x "ENTITY-EXPANDED">]>'

    def test_utf16_doctype_and_entity_rejected(self):
        body = feed(title="&x;", prologue=self.ENTITY, declaration='<?xml version="1.0" encoding="UTF-16"?>')
        for encoded in (body.encode("utf-16"), body.encode("utf-16-le"), body.encode("utf-16-be"),
                        body.encode("utf-32")):
            with self.assertRaises(ResearchError):
                parse_feed(encoded, SRC, NOW)

    def test_doctype_after_first_4kib_rejected(self):
        body = feed(prologue="<!--" + "x" * 5000 + "-->" + "<!DOCTYPE rss>").encode()
        with self.assertRaises(ResearchError):
            parse_feed(body, SRC, NOW)

    def test_non_utf8_encoding_declaration_rejected(self):
        for name in ("ISO-8859-1", "UTF-16", "windows-1252", "UTF-7"):
            body = feed(declaration=f'<?xml version="1.0" encoding="{name}"?>').encode("ascii")
            with self.assertRaises(ResearchError, msg=name):
                parse_feed(body, SRC, NOW)

    def test_invalid_utf8_rejected(self):
        with self.assertRaises(ResearchError):
            parse_feed(feed(title="caf\xe9").encode("latin-1"), SRC, NOW)

    def test_utf8_feeds_still_parse(self):
        for body in (feed().encode(), b"\xef\xbb\xbf" + feed().encode(),
                     feed(declaration='<?xml version="1.0" encoding="utf-8"?>').encode(),
                     feed(declaration="<?xml version='1.0' encoding='UTF-8'?>").encode(),
                     feed(declaration='<?xml version="1.0" encoding="US-ASCII"?>').encode(),
                     feed(title="Café — résumé", declaration="").encode()):
            items, counts = parse_feed(body, SRC, NOW)
            self.assertEqual(counts["accepted"], 1, body[:60])


class AddressCheckTests(unittest.TestCase):
    """SEC-13: NAT64 of non-global IPv4, and multicast, are not public."""

    def test_nat64_and_multicast_rejected(self):
        for address in ("64:ff9b::7f00:1", "64:ff9b::a00:1", "64:ff9b::c0a8:101", "64:ff9b::a9fe:a9fe",
                        "64:ff9b::6440:1", "224.0.0.1", "239.255.255.250", "ff02::1", "ff0e::1",
                        "::ffff:127.0.0.1", "::ffff:224.0.0.1", "255.255.255.255"):
            with self.assertRaises(ResearchError, msg=address):
                public_addresses("www.federalreserve.gov", resolver=resolver(address))

    def test_one_bad_address_among_good_ones_rejects_the_host(self):
        with self.assertRaises(ResearchError):
            public_addresses("www.federalreserve.gov", resolver=resolver("8.8.8.8", "64:ff9b::7f00:1"))

    def test_public_addresses_including_nat64_of_public_ipv4_allowed(self):
        for address in ("8.8.8.8", "2607:f8b0:4005:80a::200e", "64:ff9b::808:808"):
            self.assertEqual(public_addresses("www.federalreserve.gov", resolver=resolver(address)), [address])


class CleanTextTests(unittest.TestCase):
    """SEC-14: cleaning must not turn escaped markup back into markup."""

    def test_escaped_markup_does_not_come_back(self):
        for raw in ("&lt;img src=x onerror=alert(1)&gt; Fed holds rates",
                    "&amp;lt;img src=x&amp;gt; Fed holds rates",
                    "<![CDATA[<img src=x onerror=alert(1)>]]> Fed holds rates",
                    "&#60;svg onload=alert(1)&#62; Fed holds rates",
                    "<b>Fed</b> &lt;script&gt;alert(1)&lt;/script&gt; holds rates"):
            cleaned = research.clean_text(raw)
            self.assertNotIn("<", cleaned, raw)
            self.assertNotIn(">", cleaned, raw)
            self.assertIn("holds rates", cleaned, raw)

    def test_entities_and_tags_still_cleaned(self):
        self.assertEqual(research.clean_text("<b>Fed</b> &amp; Treasury"), "Fed & Treasury")
        self.assertEqual(research.clean_text("&lt;b&gt;Rates&lt;/b&gt; held"), "Rates held")

    def test_escaped_script_in_feed_title_still_flagged(self):
        items, counts = parse_feed(feed(title="&lt;script&gt;alert(1)&lt;/script&gt; Fed holds").encode(), SRC, NOW)
        self.assertEqual(counts["suspicious"], 1)
        self.assertTrue(items[0].suspicious)
        self.assertNotIn("<", items[0].title)


class ModelEndpointEdgeTests(unittest.TestCase):
    """SEC-12: malformed endpoints become InferenceError, never a crash."""

    def test_bad_ports_and_malformed_urls_are_inference_errors(self):
        for url in ("http://10.0.0.1:99999", "http://127.0.0.1:abc", "http://127.0.0.1:-1", "http://[::1",
                    "http://127.0.0.1:65536"):
            with self.assertRaises(InferenceError, msg=url):
                validate_endpoint(url, resolver("127.0.0.1"))

    def test_empty_userinfo_rejected(self):
        for url in ("http://@127.0.0.1", "http://:@127.0.0.1:11434", "http://@ollama:11434"):
            with self.assertRaises(InferenceError, msg=url):
                validate_endpoint(url, resolver("127.0.0.1"))

    def test_valid_endpoint_still_accepted(self):
        self.assertEqual(validate_endpoint("http://127.0.0.1:11434", resolver("127.0.0.1")),
                         "http://127.0.0.1:11434")

    def test_app_startup_disables_model_on_bad_port(self):
        import app
        with self.assertLogs(level="ERROR"):
            self.assertIsNone(app.configure_model("http://10.0.0.1:99999", "llama3.2:3b", MessageBus()))


class _Opener:
    def __init__(self, payload):
        self.body = json.dumps(payload).encode()

    def open(self, request, timeout):
        body = self.body

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return body[:n]
        return Response()


class TokenUsageTests(unittest.TestCase):
    """SEC-12: the model server cannot drive the hourly budget negative."""

    def chat(self, **counts):
        return inference.ollama_chat("http://127.0.0.1:11434", "m", [],
                                     opener=_Opener({"message": {"content": "{}"}, **counts}))

    def test_negative_or_non_integer_counts_rejected(self):
        for counts in ({"eval_count": -1_000_000_000}, {"prompt_eval_count": -1}, {"eval_count": "many"},
                       {"eval_count": 1.5}, {"eval_count": [1]}, {"eval_count": True}):
            with self.assertRaises(InferenceError, msg=counts):
                self.chat(**counts)

    def test_huge_counts_are_clamped(self):
        _, usage = self.chat(prompt_eval_count=10 ** 30, eval_count=10 ** 30)
        self.assertLessEqual(usage, 2 * inference.MAX_REPORTED_TOKENS)
        self.assertGreater(usage, inference.TOKEN_BUDGET_PER_HOUR)

    def test_normal_counts_unchanged(self):
        self.assertEqual(self.chat(prompt_eval_count=30, eval_count=12)[1], 42)
        self.assertEqual(self.chat()[1], 0)

    def test_service_never_records_negative_usage(self):
        t = "2026-12-12T12:00:00+00:00"
        ev = (Evidence("ledger", "ledger-00000000000000000007", t, "decision BUY"),)
        bus = MessageBus()
        newton = bus.post(Message("Newton", "ANALYSIS", t, "BTC-USD momentum 0.9%.", evidence=ev,
                                  decision_id="ledger-00000000000000000007"))
        guardian = bus.post(Message("Guardian", "VERDICT", t, "Approved paper entry.", evidence=ev,
                                    verdict="APPROVE", data={"coin": "BTC-USD", "reason": "ok"},
                                    decision_id="ledger-00000000000000000007", in_reply_to=newton))

        def chat(base_url, model, messages):
            return json.dumps({"kind": "ANALYSIS", "summary": "note"}), -1_000_000_000

        svc = InferenceService("http://127.0.0.1:11434", "m", bus, chat=chat, budget_per_hour=1000)
        svc.submit("Sage", guardian)
        svc.run_once()
        self.assertGreaterEqual(svc.stats()["tokens_last_hour"], 0)


class LedgerReplaceTests(unittest.TestCase):
    """SEC-15: INSERT OR REPLACE must not rewrite a ledger row."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "penny.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def _saved(self):
        state = initial()
        record(state, "equity", {"pnl": "-5"})
        record(state, "equity", {"pnl": "-6"})
        save(self.db, state)
        return list(iter_ledger(self.db))

    def _assert_unchanged(self, before):
        self.assertEqual(list(iter_ledger(self.db)), before)

    def test_insert_or_replace_cannot_rewrite_a_row(self):
        before = self._saved()
        first = before[0]
        for sql, params in (
                ("INSERT OR REPLACE INTO ledger (sequence, record_id, kind, occurred_at, payload) "
                 "VALUES (?, ?, 'equity', ?, '{\"pnl\":\"+500\"}')",
                 (first["sequence"], first["record_id"], first["occurred_at"])),
                ("REPLACE INTO ledger (sequence, record_id, kind, occurred_at, payload) "
                 "VALUES (?, 'new-id', 'equity', ?, '{}')", (first["sequence"], first["occurred_at"])),
                ("INSERT OR REPLACE INTO ledger (sequence, record_id, kind, occurred_at, payload) "
                 "VALUES (99, ?, 'equity', ?, '{}')", (first["record_id"], first["occurred_at"]))):
            with closing(connect(self.db)) as connection:
                with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only", msg=sql):
                    with connection:
                        connection.execute(sql, params)
        self._assert_unchanged(before)

    def test_existing_version_1_database_is_migrated_and_keeps_loading(self):
        # Build a database exactly as schema version 1 created it, with ledger rows.
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            connection.execute("CREATE TABLE state (id INTEGER PRIMARY KEY CHECK (id = 1), body TEXT NOT NULL)")
            connection.execute(
                "CREATE TABLE ledger (sequence INTEGER PRIMARY KEY, record_id TEXT NOT NULL UNIQUE, "
                "kind TEXT NOT NULL CHECK (kind IN ('decision','order','fill','equity')), "
                "occurred_at TEXT NOT NULL, decision_id TEXT, payload TEXT NOT NULL)")
            connection.execute("CREATE TRIGGER ledger_no_update BEFORE UPDATE ON ledger "
                               "BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END")
            connection.execute("CREATE TRIGGER ledger_no_delete BEFORE DELETE ON ledger "
                               "BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END")
            connection.execute("INSERT INTO schema_migrations VALUES (1, '2026-12-01T00:00:00Z')")
            state = initial()
            state.pop("_journal")
            state["ledger_seq"] = 1
            connection.execute("INSERT INTO state VALUES (1, ?)", (json.dumps(state),))
            connection.execute("INSERT INTO ledger VALUES (1, 'ledger-00000000000000000001', 'equity', "
                               "'2026-12-01T00:00:00+00:00', NULL, '{\"pnl\":\"-5\"}')")
        restored = load(self.db, initial)
        self.assertEqual(restored["ledger_seq"], 1)
        before = list(iter_ledger(self.db))
        self.assertEqual(before[0]["payload"], {"pnl": "-5"})
        with closing(connect(self.db)) as connection:
            version = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                with connection:
                    connection.execute("INSERT OR REPLACE INTO ledger VALUES (1, 'ledger-00000000000000000001', "
                                       "'equity', '2026-12-01T00:00:00+00:00', NULL, '{\"pnl\":\"+500\"}')")
        self.assertEqual(version, SCHEMA_VERSION)
        self.assertGreaterEqual(SCHEMA_VERSION, 2)
        self._assert_unchanged(before)
        # Normal appends still work after the migration.
        restored = load(self.db, initial)
        record(restored, "equity", {"pnl": "-4"})
        save(self.db, restored)
        self.assertEqual([r["sequence"] for r in iter_ledger(self.db)], [1, 2])

    def test_replace_blocked_even_on_a_connection_without_recursive_triggers(self):
        before = self._saved()
        first = before[0]
        with closing(sqlite3.connect(self.db)) as connection:
            self.assertEqual(connection.execute("PRAGMA recursive_triggers").fetchone()[0], 0)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                with connection:
                    connection.execute("INSERT OR REPLACE INTO ledger (sequence, record_id, kind, occurred_at, payload) "
                                       "VALUES (?, ?, 'equity', ?, '{}')",
                                       (first["sequence"], first["record_id"], first["occurred_at"]))
        self._assert_unchanged(before)

    def test_every_connection_enables_recursive_triggers(self):
        self._saved()
        with closing(connect(self.db)) as connection:
            self.assertEqual(connection.execute("PRAGMA recursive_triggers").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
