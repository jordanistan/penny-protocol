import sys
import threading
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import protocol  # noqa: E402
from protocol import Evidence, Message, MessageBus, ProtocolError, messages_from_journal  # noqa: E402
from engine import COINS, initial, stamp, step  # noqa: E402
from redteam import rising_bars  # noqa: E402

T = "2026-01-01T00:00:00+00:00"
EV = (Evidence("ledger", "ledger-1", T),)


def quotes(price):
    # Synthetic unit-test fixture; not real market data.
    return {c: dict(bid=str(price), ask=str(D(price) * D("1.0001")), bid_size="100", ask_size="100",
                    base_increment="0.00000001", quote_increment="0.01", min_notional="1",
                    trading_enabled=True, time=stamp()) for c in COINS}


def warmed():
    # Synthetic rising hourly history so the trend rule acts; not real market data.
    from datetime import datetime, timezone
    state = initial()
    state["bars"] = rising_bars(datetime.now(timezone.utc))
    return state


def raw(**overrides):
    base = {"sender": "Sage", "kind": "PROPOSAL", "time": T, "summary": "Consider BTC-USD.",
            "evidence": [{"type": "ledger", "reference": "ledger-1", "observed_at": T}]}
    base.update(overrides)
    return base


class MessageValidationTests(unittest.TestCase):
    def test_valid_message_round_trips(self):
        message = Message.parse(raw())
        self.assertEqual(message.origin, "model")
        self.assertEqual(Message.parse({k: v for k, v in message.to_dict().items() if k != "origin"}), message)

    def test_role_permissions_are_enforced(self):
        for sender, kind in (("Scout", "VERDICT"), ("Sage", "EXECUTION"), ("Newton", "PROPOSAL"), ("Ace", "VERDICT")):
            with self.assertRaises(ProtocolError):
                Message(sender, kind, T, "x", evidence=EV, verdict="APPROVE" if kind == "VERDICT" else None)

    def test_model_output_cannot_approve_or_execute(self):
        with self.assertRaises(ProtocolError):
            Message.parse(raw(sender="Guardian", kind="VERDICT", verdict="APPROVE"))
        with self.assertRaises(ProtocolError):
            Message.parse(raw(sender="Ace", kind="EXECUTION"))
        verdict = Message("Guardian", "VERDICT", T, "ok", evidence=EV, verdict="APPROVE")
        self.assertEqual(verdict.origin, "deterministic")

    def test_payload_cannot_claim_deterministic_origin(self):
        with self.assertRaises(ProtocolError):
            Message.parse(raw(origin="deterministic"))

    def test_unknown_fields_and_missing_evidence_rejected(self):
        with self.assertRaises(ProtocolError):
            Message.parse(raw(execute="rm -rf /"))
        with self.assertRaises(ProtocolError):
            Message.parse(raw(evidence=[]))
        with self.assertRaises(ProtocolError):
            Message.parse(raw(evidence=[{"type": "rumor", "reference": "x", "observed_at": T}]))
        self.assertEqual(Message("Sage", "IDLE", T, "Waiting for data.").evidence, ())

    def test_text_bounds_and_control_characters(self):
        for bad in ("", "x" * 281, "line\nbreak", "esc\x1b[2J"):
            with self.assertRaises(ProtocolError):
                Message.parse(raw(summary=bad))
        with self.assertRaises(ProtocolError):
            Message.parse(raw(data={"bad key!": "v"}))
        with self.assertRaises(ProtocolError):
            Message.parse(raw(data={"k": 1}))

    def test_time_must_be_timezone_aware(self):
        with self.assertRaises(ProtocolError):
            Message.parse(raw(time="2026-01-01T00:00:00"))
        self.assertEqual(Message.parse(raw(time="2026-01-01T01:00:00+01:00")).time, T)

    def test_confidence_requires_calibration_evidence(self):
        with self.assertRaises(ProtocolError):
            Message.parse(raw(sender="Newton", kind="ANALYSIS", confidence="0.6"))
        calibrated = raw(sender="Newton", kind="ANALYSIS", confidence="0.6", evidence=[
            {"type": "calibration", "reference": "calib-1", "observed_at": T, "detail": "n=200, ECE 0.03"}])
        self.assertEqual(Message.parse(calibrated).confidence, "0.6")
        for bad in ("1.2", "-0.1", "nan"):
            calibrated["confidence"] = bad
            with self.assertRaises(ProtocolError):
                Message.parse(calibrated)

    def test_verdict_and_challenge_structure(self):
        with self.assertRaises(ProtocolError):
            Message("Guardian", "VERDICT", T, "missing verdict", evidence=EV)
        with self.assertRaises(ProtocolError):
            Message("Sage", "PROPOSAL", T, "stray verdict", evidence=EV, verdict="APPROVE")
        with self.assertRaises(ProtocolError):
            Message("Newton", "CHALLENGE", T, "no target", evidence=EV)


class BusTests(unittest.TestCase):
    def test_reply_must_reference_retained_message(self):
        bus = MessageBus()
        with self.assertRaises(ProtocolError):
            bus.post(Message("Newton", "CHALLENGE", T, "?", evidence=EV, in_reply_to="msg-000000000099"))
        first = bus.post(Message("Sage", "PROPOSAL", T, "Buy?", evidence=EV))
        second = bus.post(Message("Newton", "CHALLENGE", T, "Sample too small.", evidence=EV, in_reply_to=first))
        self.assertEqual([m["message_id"] for m in bus.thread(second)], [first, second])

    def test_bounded_history_evicts_oldest(self):
        bus = MessageBus(maxlen=3)
        ids = [bus.post(Message("Sage", "IDLE", T, f"tick {i}")) for i in range(5)]
        self.assertEqual([m["message_id"] for m in bus.history()], ids[2:])
        self.assertFalse(bus.contains(ids[0]))
        with self.assertRaises(ProtocolError):
            bus.post(Message("Newton", "CHALLENGE", T, "late", evidence=EV, in_reply_to=ids[0]))

    def test_rejects_unvalidated_dicts(self):
        with self.assertRaises(ProtocolError):
            MessageBus().post(raw())

    def test_concurrent_posts_get_unique_ordered_ids(self):
        bus = MessageBus(maxlen=1000)
        threads = [threading.Thread(target=lambda: [bus.post(Message("Sage", "IDLE", T, "w")) for _ in range(50)])
                   for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        sequences = [m["sequence"] for m in bus.history(limit=1000)]
        self.assertEqual(sequences, list(range(1, 201)))


_SEQ = [0]


def rec(kind, payload, decision=None, minute=0):
    # Synthetic ledger records for unit tests; not market data.
    _SEQ[0] += 1
    record_id = f"ledger-{_SEQ[0]:020d}"
    return {"kind": kind, "payload": payload, "record_id": record_id,
            "occurred_at": f"2026-01-01T00:{minute:02d}:00+00:00",
            "decision_id": record_id if decision is None and kind == "decision" else decision}


def reject(coin, reason="signal or spread filter", minute=0, momentum="0.0001"):
    return rec("decision", {"outcome": "ABSTAIN", "coin": coin, "reason": reason,
                            "momentum": momentum, "spread": "0.0003"}, minute=minute)


def equity(value="99.50", minute=0):
    return rec("equity", {"equity": value, "cash": value, "positions": 0}, minute=minute)


class CoalescingTests(unittest.TestCase):
    def test_identical_rejections_fold_into_latest_pair(self):
        bus = MessageBus()
        for minute in range(5):
            messages_from_journal([reject("AVAX-USD", minute=minute, momentum=f"0.000{minute}")], bus)
        log = bus.history()
        self.assertEqual([(m["sender"], m["kind"]) for m in log], [("Newton", "ANALYSIS"), ("Guardian", "VERDICT")])
        verdict = log[1]
        self.assertEqual(verdict["repeats"], 5)
        self.assertEqual(verdict["first_time"], "2026-01-01T00:00:00+00:00")
        self.assertEqual(verdict["time"], "2026-01-01T00:04:00+00:00")
        self.assertIn("0.0400%", log[0]["summary"])  # newest analysis is kept, not invented
        self.assertEqual([m["message_id"] for m in bus.thread(verdict["message_id"])],
                         [log[0]["message_id"], verdict["message_id"]])

    def test_changed_reason_coin_or_equity_is_not_folded(self):
        bus = MessageBus()
        messages_from_journal([reject("BTC-USD"), reject("BTC-USD", reason="daily loss limit"),
                               reject("ETH-USD"), equity("99.50"), equity("99.40")], bus)
        log = bus.history()
        self.assertEqual(sum(m["kind"] == "VERDICT" for m in log), 3)
        self.assertEqual(sum(m["kind"] == "REPORT" for m in log), 2)
        self.assertFalse(any("repeats" in m for m in log))

    def test_interleaved_coins_fold_per_coin_and_equity_folds_when_unchanged(self):
        bus = MessageBus()
        for minute in range(30):
            messages_from_journal([reject(c, minute=minute) for c in ("BTC-USD", "ETH-USD", "SOL-USD")]
                                  + [equity(minute=minute)], bus)
        log = bus.history()
        self.assertEqual(len(log), 7)
        self.assertTrue(all(m["repeats"] == 30 for m in log if m["kind"] in ("VERDICT", "REPORT")))

    def test_idle_folds(self):
        bus = MessageBus()
        for minute in range(4):
            messages_from_journal([rec("decision", {"outcome": "ABSTAIN", "reason": "warming up"}, minute=minute)], bus)
        (idle,) = bus.history()
        self.assertEqual((idle["kind"], idle["repeats"]), ("IDLE", 4))

    def test_approvals_executions_and_milestones_never_fold(self):
        bus = MessageBus()
        for _ in range(3):
            bus.post(Message("Penny", "REPORT", T, "Milestone reached.", evidence=EV))
            messages_from_journal([rec("decision", {"outcome": "BUY", "coin": "BTC-USD", "reason": "entry rule passed",
                                                    "momentum": "0.01", "spread": "0.0002"})], bus)
        log = bus.history()
        self.assertEqual(sum(m.get("verdict") == "APPROVE" for m in log), 3)
        self.assertEqual(sum(m["kind"] == "REPORT" for m in log), 3)

    def test_replied_or_held_messages_are_kept(self):
        bus = MessageBus()
        messages_from_journal([reject("BTC-USD", minute=0)], bus)
        first = bus.history()[-1]["message_id"]
        bus.post(Message("Sage", "CHALLENGE", T, "Spread filter may be too strict.", evidence=EV,
                         in_reply_to=first))
        messages_from_journal([reject("BTC-USD", minute=1)], bus)
        self.assertTrue(bus.contains(first))
        held = bus.history()[-1]["message_id"]
        self.assertTrue(bus.hold(held))
        messages_from_journal([reject("BTC-USD", minute=2)], bus)
        self.assertTrue(bus.contains(held))
        bus.release(held)
        latest = bus.history()[-1]["message_id"]
        messages_from_journal([reject("BTC-USD", minute=3)], bus)
        self.assertFalse(bus.contains(latest))
        self.assertFalse(bus.hold("msg-999999999999"))

    def test_quiet_day_fits_in_window(self):
        # 2,880 thirty-second cycles (24 h) of unchanged rejections across five coins.
        bus = MessageBus(maxlen=500)
        coins = ("BTC-USD", "ETH-USD", "SOL-USD", "AVAX-USD", "LINK-USD")
        messages_from_journal([rec("decision", {"outcome": "BUY", "coin": "BTC-USD", "reason": "entry rule passed",
                                                "momentum": "0.01", "spread": "0.0002"})], bus)
        approval = bus.history()[-1]["message_id"]
        for cycle in range(2880):
            messages_from_journal([reject(c, minute=cycle % 60) for c in coins] + [equity()], bus)
        self.assertTrue(bus.contains(approval))
        self.assertLessEqual(len(bus.history(limit=500)), 13)

    def test_clear_resets_coalescing(self):
        bus = MessageBus()
        messages_from_journal([reject("BTC-USD")], bus)
        bus.clear()
        messages_from_journal([reject("BTC-USD")], bus)
        self.assertFalse(any("repeats" in m for m in bus.history()))


class JournalTranslationTests(unittest.TestCase):
    def test_engine_entry_becomes_linked_conversation(self):
        state = warmed()
        step(state, quotes("100"))
        bus = MessageBus()
        messages_from_journal(state["_journal"], bus)
        log = bus.history()
        self.assertEqual([(m["sender"], m["kind"]) for m in log],
                         [("Newton", "ANALYSIS"), ("Guardian", "VERDICT"), ("Ace", "EXECUTION")] * 3 + [("Penny", "REPORT")])
        newton, guardian, ace = log[:3]
        self.assertEqual(guardian["verdict"], "APPROVE")
        self.assertEqual(guardian["in_reply_to"], newton["message_id"])
        self.assertEqual(ace["in_reply_to"], guardian["message_id"])
        decision = state["_journal"][0]["record_id"]
        self.assertTrue(all(m["decision_id"] == decision for m in log[:3]))
        journal_ids = {r["record_id"] for r in state["_journal"]}
        for m in log:
            self.assertTrue(any(e["reference"].split(":")[0] in journal_ids for e in m["evidence"]))
            self.assertEqual(m["origin"], "deterministic")
        self.assertIn("No calibrated win probability", newton["summary"])
        self.assertIn("vs 50-day average", newton["summary"])

    def test_rejected_entry_and_idle_and_exit(self):
        state = initial()
        step(state, {})
        state["bars"] = warmed()["bars"]
        state["paused"] = True
        step(state, quotes("100"))
        bus = MessageBus(maxlen=1000)
        messages_from_journal(state["_journal"], bus)
        log = bus.history(limit=1000)
        self.assertEqual(log[0]["kind"], "IDLE")
        verdicts = [m for m in log if m["kind"] == "VERDICT"]
        self.assertEqual(verdicts[-1]["verdict"], "REJECT")
        self.assertIn("operator paused", verdicts[-1]["summary"])
        self.assertFalse(any(m["kind"] == "EXECUTION" for m in log))

        from datetime import datetime, timedelta, timezone
        state = warmed()
        step(state, quotes("100"))
        state["_journal"].clear()
        step(state, quotes("84"))  # past the emergency stop
        bus = MessageBus()
        messages_from_journal(state["_journal"], bus)
        kinds = [(m["sender"], m["kind"]) for m in bus.history()]
        self.assertIn(("Sage", "PROPOSAL"), kinds)
        execution = next(m for m in bus.history() if m["kind"] == "EXECUTION")
        self.assertEqual(execution["data"]["side"], "SELL")
        self.assertIn("P/L", execution["summary"])

    def test_write_off_becomes_a_guardian_abstain_verdict(self):
        state = warmed()
        state["positions"]["LINK-USD"] = dict(qty="0.00000001", cost="0.000001", tick=0)
        step(state, quotes("100"))
        bus = MessageBus()
        messages_from_journal(state["_journal"], bus)
        writeoff = [m for m in bus.history() if m["summary"].startswith("Wrote off LINK-USD")]
        self.assertEqual(len(writeoff), 1)
        self.assertEqual(writeoff[0]["verdict"], "ABSTAIN")

    def test_permission_table_covers_every_role(self):
        self.assertEqual(set(protocol.PERMISSIONS), set(protocol.ROLES))
        self.assertEqual({r for r, kinds in protocol.PERMISSIONS.items() if "VERDICT" in kinds}, {"Guardian"})
        self.assertEqual({r for r, kinds in protocol.PERMISSIONS.items() if "EXECUTION" in kinds}, {"Ace"})


if __name__ == "__main__":
    unittest.main()
