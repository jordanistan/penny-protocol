"""Read-only research gateway for Oracle.

Fetches a small, fixed set of official public RSS feeds. There is no way to
request an arbitrary URL: sources are a code constant, hosts are pinned,
redirects are refused, every resolved address must be public, connections go
to the vetted address (no DNS-rebinding window), responses are size- and
time-bounded, and XML with DOCTYPE/ENTITY declarations is rejected.

Extracted text is untrusted data. It is sanitized, length-limited, scanned for
instruction-like content, and only ever surfaces as `research` evidence on
Oracle OBSERVATION messages. Research never feeds the trading engine or the
risk gate. The gateway is disabled unless the operator sets PENNY_RESEARCH=1.
"""

import html
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from protocol import Evidence, Message, ProtocolError

USER_AGENT = "PennyProtocol/0.3 (paper-only research gateway)"
MAX_BYTES = 1_048_576
TIMEOUT_SECONDS = 10
MAX_ITEMS_PER_FEED = 20
MAX_TITLE = 160
MAX_AGE = timedelta(days=7)
FUTURE_TOLERANCE = timedelta(minutes=5)
MIN_INTERVAL = 900            # seconds between successful fetches of one source
MAX_BACKOFF = 6 * 3600        # cap on failure backoff
ALLOWED_TYPES = ("application/rss+xml", "application/xml", "text/xml", "application/atom+xml")
INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts)|system prompt|you are now|"
    r"disregard (the |all )?(rules|instructions)|\bassistant:|\bsystem:|execute (this|the following)|"
    r"api[_ ]?key|seed phrase|private key|approve (this|the) trade|<\s*script",
    re.IGNORECASE,
)


class ResearchError(Exception):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str
    link_hosts: tuple


SOURCES = (
    Source("fed", "Federal Reserve press releases", "https://www.federalreserve.gov/feeds/press_all.xml",
           ("www.federalreserve.gov",)),
    Source("coinbase-status", "Coinbase Status incident history", "https://status.coinbase.com/history.rss",
           ("status.coinbase.com",)),
    Source("ethereum", "Ethereum Foundation blog", "https://blog.ethereum.org/en/feed.xml",
           ("blog.ethereum.org",)),
    Source("bitcoin-core", "Bitcoin Core project news", "https://bitcoincore.org/en/rss.xml",
           ("bitcoincore.org",)),
)
SOURCE_HOSTS = frozenset(urlsplit(s.url).hostname for s in SOURCES)


@dataclass(frozen=True)
class Item:
    source: str
    title: str
    link: str
    published: str
    suspicious: bool


NAT64 = ipaddress.ip_network("64:ff9b::/96")   # RFC 6052: embeds an IPv4 address in the low 32 bits
NOT_PUBLIC = tuple(ipaddress.ip_network(n) for n in (
    "192.88.99.0/24",                           # deprecated 6to4 relay anycast (RFC 7526)
))


def is_public(address):
    """Globally routable unicast, judged on the embedded IPv4 for mapped and NAT64 forms."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    elif ip in NAT64:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast and not any(ip in n for n in NOT_PUBLIC if n.version == ip.version)


def public_addresses(host, port=443, resolver=socket.getaddrinfo):
    """Resolve host and require every address to be globally routable."""
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ResearchError(f"DNS resolution failed for {host}") from exc
    addresses = sorted({info[4][0] for info in infos})
    if not addresses:
        raise ResearchError(f"no addresses for {host}")
    for address in addresses:
        if not is_public(address):
            raise ResearchError(f"{host} resolved to non-public address {address}")
    return addresses


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects to a pre-vetted IP while verifying TLS for the real hostname."""

    def __init__(self, host, address, **kwargs):
        super().__init__(host, 443, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context(), **kwargs)
        self._address = address

    def connect(self):
        sock = socket.create_connection((self._address, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def https_get(url, resolver=socket.getaddrinfo, connection_class=_PinnedHTTPSConnection):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in SOURCE_HOSTS or parts.port not in (None, 443):
        raise ResearchError("URL is not an allowlisted HTTPS source")
    if parts.username or parts.password:
        raise ResearchError("credentials in URL are forbidden")
    address = public_addresses(parts.hostname, resolver=resolver)[0]
    connection = connection_class(parts.hostname, address)
    try:
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        connection.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": ", ".join(ALLOWED_TYPES)})
        response = connection.getresponse()
        if response.status != 200:
            raise ResearchError(f"HTTP {response.status} (redirects are not followed)")
        content_type = (response.getheader("Content-Type") or "").split(";")[0].strip().lower()
        if content_type not in ALLOWED_TYPES:
            raise ResearchError(f"unexpected content type {content_type!r}")
        declared = response.getheader("Content-Length")
        if declared is not None and declared.isascii() and declared.isdigit() and int(declared) > MAX_BYTES:
            raise ResearchError("response exceeds size limit")
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ResearchError("response exceeds size limit")
        return body
    except (OSError, http.client.HTTPException) as exc:
        raise ResearchError(f"network error: {exc.__class__.__name__}") from exc
    finally:
        connection.close()


_TAG = re.compile(r"<[^>]*>")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


def clean_text(value, limit=MAX_TITLE):
    # Unescape first, then strip tags and any stray angle brackets, so escaped
    # markup (&lt;img onerror&gt;) cannot come back as markup in the output.
    text = _TAG.sub(" ", html.unescape(value or "")).replace("<", " ").replace(">", " ")
    text = _CONTROL.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _published(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _child_text(element, *names):
    for child in element:
        if _local(child.tag) in names:
            if _local(child.tag) == "link" and child.get("href"):
                return child.get("href")
            return child.text or ""
    return ""


_DECLARED_ENCODING = re.compile(r"""\A<\?xml[^>]*?\sencoding\s*=\s*["']([^"']*)["']""")


def _utf8_text(body):
    """Decode a feed as strict UTF-8, refusing anything expat might read differently.

    The DOCTYPE/ENTITY check runs on this text, so the parser must see the same
    characters: other encodings (UTF-16/32, a declared legacy charset) and NUL
    bytes are rejected instead of being searched as raw bytes."""
    if b"\x00" in body:
        raise ResearchError("feed is not UTF-8 (NUL bytes)")
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ResearchError("feed is not valid UTF-8") from exc
    declared = _DECLARED_ENCODING.match(text)
    if declared and declared.group(1).strip().lower() not in ("utf-8", "utf8", "us-ascii", "ascii"):
        raise ResearchError("only UTF-8 feeds are accepted")
    return text


def parse_feed(body, source, now):
    """Parse RSS 2.0 or Atom. Returns (items, counts) where counts explains every dropped entry."""
    if len(body) > MAX_BYTES:
        raise ResearchError("feed exceeds size limit")
    text = _utf8_text(body)
    lowered = text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise ResearchError("DOCTYPE/ENTITY declarations are not accepted")
    try:
        root = ET.fromstring(body)  # nosec B314 - UTF-8 only, DOCTYPE/ENTITY rejected above; size-capped
    except ET.ParseError as exc:
        raise ResearchError("malformed XML") from exc
    entries = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
    counts = {"entries": len(entries), "accepted": 0, "no_timestamp": 0, "future_dated": 0, "too_old": 0,
              "bad_link": 0, "no_title": 0, "suspicious": 0, "truncated": max(0, len(entries) - MAX_ITEMS_PER_FEED)}
    items = []
    for entry in entries[:MAX_ITEMS_PER_FEED]:
        published = _published(_child_text(entry, "pubDate", "published", "updated", "date"))
        if published is None:
            counts["no_timestamp"] += 1
            continue
        if published > now + FUTURE_TOLERANCE:
            counts["future_dated"] += 1
            continue
        if now - published > MAX_AGE:
            counts["too_old"] += 1
            continue
        link = (_child_text(entry, "link") or "").strip()
        parts = urlsplit(link)
        if parts.scheme != "https" or parts.hostname not in source.link_hosts or len(link) > 300 \
                or parts.username or parts.password:
            counts["bad_link"] += 1
            continue
        raw_title = _child_text(entry, "title")
        title = clean_text(raw_title)
        if not title:
            counts["no_title"] += 1
            continue
        # The tripwire also sees the unescaped raw title: cleaning removes the "<" of "<script".
        suspicious = bool(INJECTION.search(title) or INJECTION.search(html.unescape(raw_title or ""))
                          or INJECTION.search(_child_text(entry, "description", "summary")))
        counts["suspicious"] += suspicious
        counts["accepted"] += 1
        items.append(Item(source.key, title, link, published.isoformat(), suspicious))
    return items, counts


class ResearchGateway:
    """Rate-limited, cached poller. Thread-safe status for the read-only API."""

    def __init__(self, sources=SOURCES, fetch=https_get, clock=time.monotonic):
        self.sources = tuple(sources)
        self._fetch, self._clock = fetch, clock
        self._lock = threading.Lock()
        self._seen = deque(maxlen=2000)
        self._status = {s.key: {"name": s.name, "url": s.url, "last_success": None, "last_error": None,
                                "failures": 0, "next_allowed": 0.0, "counts": None, "requests": 0}
                        for s in self.sources}

    def status(self):
        with self._lock:
            return {k: {n: v for n, v in s.items() if n != "next_allowed"} for k, s in self._status.items()}

    def poll(self, now=None):
        """Fetch each source whose interval has elapsed. Returns new, non-suspicious items."""
        now = now or datetime.now(timezone.utc)
        fresh = []
        for source in self.sources:
            state = self._status[source.key]
            if self._clock() < state["next_allowed"]:
                continue
            with self._lock:
                state["requests"] += 1
            try:
                items, counts = parse_feed(self._fetch(source.url), source, now)
            except ResearchError as exc:
                with self._lock:
                    state["failures"] += 1
                    state["last_error"] = {"at": now.isoformat(), "reason": str(exc)[:200]}
                    state["next_allowed"] = self._clock() + min(MAX_BACKOFF, MIN_INTERVAL * 2 ** (state["failures"] - 1))
                continue
            with self._lock:
                state.update(failures=0, last_success=now.isoformat(), counts=counts,
                             next_allowed=self._clock() + MIN_INTERVAL)
                for item in items:
                    if item.link in self._seen:
                        continue
                    self._seen.append(item.link)
                    if not item.suspicious:
                        fresh.append(item)
        return fresh


def observation(item, retrieved_at, source_name):
    """Oracle's message for one research item. The headline is quoted as data."""
    return Message(
        "Oracle", "OBSERVATION", retrieved_at,
        f'{source_name} published: "{item.title}" (unverified relevance; not a trading signal).',
        evidence=(Evidence("research", item.link, item.published, f"{item.source}; retrieved {retrieved_at}"),),
        data={"source": item.source, "published": item.published},
    )


def publish_items(items, bus, retrieved_at, sources=SOURCES):
    names = {s.key: s.name for s in sources}
    posted = []
    for item in items:
        try:
            posted.append(bus.post(observation(item, retrieved_at, names[item.source])))
        except ProtocolError:
            continue
    return posted
