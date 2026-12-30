"""Structured, provenance-carrying messages between Penny Protocol employees.

Messages are data, never instructions. Each one names its sender, kind,
time, origin (deterministic code or an optional language model) and the
evidence it rests on. Role permissions are enforced here, in code:
only Guardian issues verdicts, only Ace reports executions, and no
model-originated message may approve, reject or execute anything.
"""

import re
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal as D, InvalidOperation

ROLES = ("Scout", "Oracle", "Newton", "Sage", "Guardian", "Ace", "Architect", "Penny", "Hex")
KINDS = ("OBSERVATION", "ANALYSIS", "PROPOSAL", "CHALLENGE", "VERDICT", "EXECUTION", "REPORT", "IDLE")
ORIGINS = ("deterministic", "model")
VERDICTS = ("APPROVE", "REJECT", "ABSTAIN")
EVIDENCE_TYPES = ("ledger", "market_quote", "calculation", "calibration", "research")
PERMISSIONS = {
    "Scout": {"OBSERVATION", "CHALLENGE", "REPORT", "IDLE"},
    "Oracle": {"OBSERVATION", "CHALLENGE", "REPORT", "IDLE"},
    "Newton": {"ANALYSIS", "CHALLENGE", "REPORT", "IDLE"},
    "Sage": {"PROPOSAL", "ANALYSIS", "CHALLENGE", "REPORT", "IDLE"},
    "Guardian": {"VERDICT", "CHALLENGE", "REPORT", "IDLE"},
    "Ace": {"EXECUTION", "REPORT", "IDLE"},
    "Architect": {"ANALYSIS", "CHALLENGE", "REPORT", "IDLE"},
    "Penny": {"REPORT", "CHALLENGE", "IDLE"},
    # Red team: reports and challenges only; it can never approve, execute or propose.
    "Hex": {"REPORT", "CHALLENGE", "IDLE"},
}
MODEL_FORBIDDEN_KINDS = {"VERDICT", "EXECUTION"}
MAX_SUMMARY = 280
MAX_TEXT = 200
MAX_EVIDENCE = 8
MAX_DATA = 16
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_IDENT = re.compile(r"^[A-Za-z0-9_.:\-]{1,64}$")


class ProtocolError(ValueError):
    pass


def _text(value, name, limit=MAX_TEXT, required=True):
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ProtocolError(f"{name} must be a string")
    value = value.strip()
    if required and not value:
        raise ProtocolError(f"{name} must not be empty")
    if len(value) > limit:
        raise ProtocolError(f"{name} exceeds {limit} characters")
    if _CONTROL.search(value):
        raise ProtocolError(f"{name} contains control characters")
    return value


def _ident(value, name, required=True):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not _IDENT.match(value):
        raise ProtocolError(f"{name} must be a short identifier")
    return value


def _time(value, name="time"):
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(_text(value, name, 64).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ProtocolError(f"{name} must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ProtocolError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _exact_keys(raw, required, optional, name):
    if not isinstance(raw, dict):
        raise ProtocolError(f"{name} must be an object")
    keys = set(raw)
    missing, unknown = set(required) - keys, keys - set(required) - set(optional)
    if missing:
        raise ProtocolError(f"{name} missing fields: {sorted(missing)}")
    if unknown:
        raise ProtocolError(f"{name} has unknown fields: {sorted(unknown)}")


@dataclass(frozen=True)
class Evidence:
    type: str
    reference: str
    observed_at: str
    detail: str = ""

    def __post_init__(self):
        if self.type not in EVIDENCE_TYPES:
            raise ProtocolError(f"evidence type must be one of {EVIDENCE_TYPES}")
        object.__setattr__(self, "reference", _text(self.reference, "evidence reference", 300))
        object.__setattr__(self, "observed_at", _time(self.observed_at, "evidence observed_at"))
        object.__setattr__(self, "detail", _text(self.detail, "evidence detail", required=False) or "")

    @classmethod
    def parse(cls, raw):
        _exact_keys(raw, ("type", "reference", "observed_at"), ("detail",), "evidence")
        return cls(raw["type"], raw["reference"], raw["observed_at"], raw.get("detail", ""))

    def to_dict(self):
        return {"type": self.type, "reference": self.reference, "observed_at": self.observed_at, "detail": self.detail}


@dataclass(frozen=True)
class Message:
    sender: str
    kind: str
    time: str
    summary: str
    origin: str = "deterministic"
    recipients: tuple = ("ALL",)
    evidence: tuple = ()
    data: dict = field(default_factory=dict)
    decision_id: str = None
    in_reply_to: str = None
    verdict: str = None
    confidence: str = None

    def __post_init__(self):
        if self.sender not in ROLES:
            raise ProtocolError("unknown sender")
        if self.kind not in KINDS:
            raise ProtocolError("unknown message kind")
        if self.origin not in ORIGINS:
            raise ProtocolError("unknown origin")
        if self.kind not in PERMISSIONS[self.sender]:
            raise ProtocolError(f"{self.sender} may not send {self.kind}")
        if self.origin == "model" and self.kind in MODEL_FORBIDDEN_KINDS:
            raise ProtocolError(f"model output cannot send {self.kind}; only deterministic code may")
        object.__setattr__(self, "time", _time(self.time))
        object.__setattr__(self, "summary", _text(self.summary, "summary", MAX_SUMMARY))
        recipients = tuple(self.recipients)
        if not recipients or any(r != "ALL" and r not in ROLES for r in recipients):
            raise ProtocolError("recipients must be roles or ALL")
        object.__setattr__(self, "recipients", recipients)
        evidence = tuple(self.evidence)
        if len(evidence) > MAX_EVIDENCE or not all(isinstance(e, Evidence) for e in evidence):
            raise ProtocolError(f"evidence must be at most {MAX_EVIDENCE} Evidence items")
        if self.kind != "IDLE" and not evidence:
            raise ProtocolError(f"{self.kind} requires evidence")
        object.__setattr__(self, "evidence", evidence)
        if not isinstance(self.data, dict) or len(self.data) > MAX_DATA:
            raise ProtocolError(f"data must be an object with at most {MAX_DATA} entries")
        object.__setattr__(self, "data", {
            _ident(k, "data key"): _text(v, f"data[{k}]") for k, v in sorted(self.data.items())
        })
        object.__setattr__(self, "decision_id", _ident(self.decision_id, "decision_id", required=False))
        object.__setattr__(self, "in_reply_to", _ident(self.in_reply_to, "in_reply_to", required=False))
        if self.kind == "CHALLENGE" and self.in_reply_to is None:
            raise ProtocolError("a challenge must reply to a message")
        if (self.kind == "VERDICT") != (self.verdict is not None):
            raise ProtocolError("verdict is required for, and only for, VERDICT messages")
        if self.verdict is not None and self.verdict not in VERDICTS:
            raise ProtocolError(f"verdict must be one of {VERDICTS}")
        if self.confidence is not None:
            try:
                value = D(str(self.confidence))
            except InvalidOperation as exc:
                raise ProtocolError("confidence must be numeric") from exc
            if not value.is_finite() or not D(0) <= value <= D(1):
                raise ProtocolError("confidence must be between 0 and 1")
            if not any(e.type == "calibration" for e in evidence):
                raise ProtocolError("confidence requires calibration evidence; uncalibrated probabilities are rejected")
            object.__setattr__(self, "confidence", str(value))

    @classmethod
    def parse(cls, raw, origin="model"):
        """Strictly validate untrusted (e.g. model-produced) JSON. The caller
        decides the origin; the payload cannot claim to be deterministic."""
        _exact_keys(raw, ("sender", "kind", "time", "summary"),
                    ("recipients", "evidence", "data", "decision_id", "in_reply_to", "verdict", "confidence"),
                    "message")
        evidence = raw.get("evidence", [])
        recipients = raw.get("recipients", ["ALL"])
        if not isinstance(evidence, list) or not isinstance(recipients, list):
            raise ProtocolError("evidence and recipients must be lists")
        return cls(
            sender=raw["sender"], kind=raw["kind"], time=raw["time"], summary=raw["summary"],
            origin=origin, recipients=tuple(recipients),
            evidence=tuple(Evidence.parse(e) for e in evidence), data=raw.get("data", {}),
            decision_id=raw.get("decision_id"), in_reply_to=raw.get("in_reply_to"),
            verdict=raw.get("verdict"), confidence=raw.get("confidence"),
        )

    def to_dict(self):
        result = {
            "sender": self.sender, "kind": self.kind, "time": self.time, "summary": self.summary,
            "origin": self.origin, "recipients": list(self.recipients),
            "evidence": [e.to_dict() for e in self.evidence], "data": dict(self.data),
        }
        for name in ("decision_id", "in_reply_to", "verdict", "confidence"):
            if getattr(self, name) is not None:
                result[name] = getattr(self, name)
        return result


class MessageBus:
    """Bounded, ordered, thread-safe message log with reply-integrity checks."""

    def __init__(self, maxlen=500):
        if maxlen <= 0:
            raise ValueError("maxlen must be positive")
        self._log = deque(maxlen=maxlen)
        self._ids = {}
        self._seq = 0
        self._lock = threading.Lock()
        self._latest = {}   # coalesce key -> newest message_id posted under it
        self._held = {}     # message_id -> hold count (pending model reviews)

    def post(self, message, coalesce=None):
        """Append a message and return its ID.

        With ``coalesce`` (a small, bounded key such as ("Guardian", "REJECT", coin)),
        an exact repeat of the newest message posted under that key replaces it
        instead of adding a new line: same summary, no retained replies, not held
        for review. The replacement carries ``repeats`` and ``first_time``. If the
        replaced message was a reply within the same decision, its parent goes too
        when nothing else depends on it. Nothing is invented: the newest message
        and its evidence are kept, and only identical repeats are folded.
        """
        if not isinstance(message, Message):
            raise ProtocolError("only validated Message objects may be posted")
        with self._lock:
            if message.in_reply_to is not None and message.in_reply_to not in self._ids:
                raise ProtocolError("in_reply_to does not reference a retained message")
            repeats, first_time = 1, None
            previous = self._ids.get(self._latest.get(coalesce)) if coalesce is not None else None
            if (previous is not None and previous["summary"] == message.summary
                    and previous["kind"] == message.kind and previous["sender"] == message.sender
                    and self._removable(previous)):
                repeats = previous.get("repeats", 1) + 1
                first_time = previous.get("first_time", previous["time"])
                self._remove(previous)
                parent = self._ids.get(previous.get("in_reply_to"))
                if (parent is not None and parent["message_id"] != message.in_reply_to
                        and parent.get("decision_id") is not None
                        and parent.get("decision_id") == previous.get("decision_id")
                        and self._removable(parent)):
                    self._remove(parent)
            self._seq += 1
            message_id = f"msg-{self._seq:012d}"
            entry = {"message_id": message_id, "sequence": self._seq, **message.to_dict()}
            if repeats > 1:
                entry["repeats"], entry["first_time"] = repeats, first_time
            if len(self._log) == self._log.maxlen:
                self._ids.pop(self._log[0]["message_id"], None)
            self._log.append(entry)
            self._ids[message_id] = entry
            if coalesce is not None:
                self._latest[coalesce] = message_id
            return message_id

    def _removable(self, entry):
        message_id = entry["message_id"]
        return (message_id not in self._held
                and not any(m.get("in_reply_to") == message_id for m in self._log))

    def _remove(self, entry):
        self._log.remove(entry)
        self._ids.pop(entry["message_id"], None)

    def hold(self, message_id):
        """Protect a retained message from coalescing (e.g. while a model reviews it)."""
        with self._lock:
            if message_id not in self._ids:
                return False
            self._held[message_id] = self._held.get(message_id, 0) + 1
            return True

    def release(self, message_id):
        with self._lock:
            count = self._held.get(message_id, 0)
            if count <= 1:
                self._held.pop(message_id, None)
            else:
                self._held[message_id] = count - 1

    def clear(self):
        """Forget retained messages (used when the operator starts a new company)."""
        with self._lock:
            self._log.clear()
            self._ids.clear()
            self._latest.clear()
            self._held.clear()

    def contains(self, message_id):
        with self._lock:
            return message_id in self._ids

    def history(self, sender=None, decision_id=None, limit=100):
        with self._lock:
            items = [m for m in self._log
                     if (sender is None or m["sender"] == sender)
                     and (decision_id is None or m.get("decision_id") == decision_id)]
        return [dict(m) for m in items[-limit:]]

    def thread(self, message_id):
        """The reply chain ending at message_id, oldest first."""
        with self._lock:
            chain, current = [], self._ids.get(message_id)
            while current is not None:
                chain.append(dict(current))
                current = self._ids.get(current.get("in_reply_to"))
        return list(reversed(chain))


def _ledger_evidence(record, detail=""):
    return Evidence("ledger", record["record_id"], record["occurred_at"], detail)


def messages_from_journal(records, bus):
    """Translate genuine ledger records into employee messages on the bus.

    Nothing is invented: every message cites the ledger record it came from,
    and records without enough information produce no message.
    Returns the posted message IDs in order.
    """
    posted, last_by_decision = [], {}

    def reply(decision_id):
        message_id = last_by_decision.get(decision_id)
        return message_id if message_id is not None and bus.contains(message_id) else None

    def post(message, decision_id, coalesce=None):
        message_id = bus.post(message, coalesce=coalesce)
        posted.append(message_id)
        if decision_id is not None:
            last_by_decision[decision_id] = message_id
        return message_id

    for record in records:
        kind, payload, at = record.get("kind"), record.get("payload") or {}, record.get("occurred_at")
        decision_id = record.get("decision_id")
        if kind == "decision":
            outcome, coin, reason = payload.get("outcome"), payload.get("coin"), payload.get("reason", "")
            evidence = (_ledger_evidence(record, f"decision {outcome}"),)
            if coin is None:
                post(Message("Sage", "IDLE", at, f"No trade considered: {reason}.", evidence=evidence,
                             decision_id=decision_id), decision_id, coalesce=("Sage", "IDLE"))
                continue
            if "momentum" in payload:
                newton = post(Message(
                    "Newton", "ANALYSIS", at,
                    (f"{coin}: 28-day return {D(payload['momentum']):.2%}, {D(payload['sma_gap']):+.2%} vs 50-day average, "
                     f"spread {D(payload['spread']):.4%}. No calibrated win probability." if "sma_gap" in payload else
                     f"{coin}: 12-sample momentum {D(payload['momentum']):.4%}, spread {D(payload['spread']):.4%}. "
                     "No calibrated win probability."),
                    evidence=(Evidence("calculation", f"{record['record_id']}:momentum", at,
                                       "hourly closes over 28 and 50 days" if "sma_gap" in payload
                                       else "mid-price ratio over 12 samples"),) + evidence,
                    data={"coin": coin, "momentum": payload["momentum"], "spread": payload["spread"]},
                    decision_id=decision_id), decision_id)
                verdict = "APPROVE" if outcome == "BUY" else "REJECT"
                post(Message("Guardian", "VERDICT", at,
                             f"{'Approved' if verdict == 'APPROVE' else 'Rejected'} paper entry for {coin}: {reason}.",
                             evidence=evidence, data={"coin": coin, "reason": reason},
                             decision_id=decision_id, in_reply_to=newton, verdict=verdict), decision_id,
                     coalesce=("Guardian", "REJECT", coin) if verdict == "REJECT" else None)
            elif outcome == "SELL":
                post(Message("Sage", "PROPOSAL", at,
                             f"Exit {coin}: {reason}, estimated net return {D(payload['net_return']):.2%}.",
                             evidence=evidence, data={"coin": coin, "net_return": payload["net_return"]},
                             decision_id=decision_id), decision_id)
            elif outcome == "WRITE_OFF":
                post(Message("Guardian", "VERDICT", at, f"Wrote off {coin} remainder: {reason}.",
                             evidence=evidence, data={"coin": coin, "reason": reason},
                             decision_id=decision_id, verdict="ABSTAIN"), decision_id)
            elif outcome == "ABSTAIN":
                post(Message("Guardian", "VERDICT", at, f"{coin} {payload.get('intended', 'order')} not filled: {reason}.",
                             evidence=evidence, data={"coin": coin, "reason": reason},
                             decision_id=decision_id, in_reply_to=reply(decision_id),
                             verdict="ABSTAIN"), decision_id)
        elif kind == "fill":
            pnl = payload.get("pnl")
            text = f"Paper {payload['status']} {payload['side']} {payload['coin']}: {payload['quantity']} @ {payload['price']}"
            text += f", fee {payload['fee']}" + (f", P/L {D(pnl):.2f}." if pnl is not None else ".")
            data = {k: payload[k] for k in ("coin", "side", "status", "quantity", "price", "fee") if k in payload}
            post(Message("Ace", "EXECUTION", at, text, evidence=(_ledger_evidence(record, "paper fill"),),
                         data=data, decision_id=decision_id, in_reply_to=reply(decision_id)),
                 decision_id)
        elif kind == "equity":
            post(Message("Penny", "REPORT", at,
                         f"Virtual equity ${D(payload['equity']):.2f}; cash ${D(payload['cash']):.2f}; "
                         f"{payload.get('positions', 0)} open positions.",
                         evidence=(_ledger_evidence(record, "equity mark"),),
                         data={"equity": payload["equity"], "cash": payload["cash"]}), None,
                 coalesce=("Penny", "equity"))
    return posted
