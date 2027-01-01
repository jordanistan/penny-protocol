"""End-to-end checks against the rehearsal instance only (127.0.0.1:18080). Synthetic operator actions."""
import http.client, json, socket, subprocess, sys, time

HOST, PORT = "127.0.0.1", 18080
ORIGIN = f"http://{HOST}:{PORT}"
results = []


def req(method, path, body=None, origin=ORIGIN, host=f"{HOST}:{PORT}"):
    c = http.client.HTTPConnection(HOST, PORT, timeout=10)
    headers = {"Host": host}
    if origin is not None: headers["Origin"] = origin
    data = None if body is None else json.dumps(body).encode()
    if data is not None: headers["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=headers)
    r = c.getresponse(); raw = r.read(); c.close()
    try: parsed = json.loads(raw)
    except ValueError: parsed = raw[:80]
    return r.status, parsed, dict(r.getheaders()), len(raw)


def check(name, cond, detail=""):
    results.append((name, bool(cond))); print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


code, state, headers, size = req("GET", "/api/state")
check("state 200", code == 200)
check("state omits bars (PERF-1)", "bars" not in state, f"{size} bytes")
# Bounded by design: events 160, equity curve 720 points (~46 KB when full). Was ~270 KB with bars.
check("state under 80 KB (was ~270 KB)", size < 80_000, f"{size} bytes, curve {len(state.get('curve', []))} points")
check("frame headers (SEC-2)", headers.get("X-Frame-Options") == "DENY" and "frame-ancestors 'none'" in headers.get("Content-Security-Policy", ""))
check("nosniff kept", headers.get("X-Content-Type-Options") == "nosniff")
check("paper wallet present", "cash" in state and "equity" in state, f"cash={state.get('cash')} equity={state.get('equity')}")
check("storage ok", state.get("storage", {}).get("ok") is True)

# Controls on a remapped port (QA-1)
check("pause on remapped port", req("POST", "/api/pause")[0] == 200)
check("paused persisted", req("GET", "/api/state")[1].get("paused") is True)
check("resume", req("POST", "/api/resume")[0] == 200)
check("halt on remapped port", req("POST", "/api/halt", {})[0] == 200)
s = req("GET", "/api/state")[1]
check("halted persisted", s.get("halted") is True, s.get("status"))
check("release refuses wrong phrase", req("POST", "/api/resume-trading", {"confirm": "resume"})[0] == 400)
check("release with RESUME", req("POST", "/api/resume-trading", {"confirm": "RESUME"})[0] == 200)
check("halt cleared", req("GET", "/api/state")[1].get("halted") is False)
check("staff meeting", req("POST", "/api/staff-meeting", {})[0] == 200)
code, body, _, _ = req("POST", "/api/daily-report", {})
check("daily report", code == 200, str(body))

# Negative / boundary (must still be refused)
check("GET with DNS-rebinding Host refused (SEC-3)", req("GET", "/api/state", host="evil.example:18080")[0] == 403)
check("GET page with rebinding Host refused (SEC-3)", req("GET", "/", host="evil.example:18080")[0] == 403)
check("neutral Server header (SEC-20)", "Python" not in req("GET", "/api/state")[2].get("Server", ""), req("GET", "/api/state")[2].get("Server"))
ev_before = len(req("GET", "/api/state")[1].get("events", []))
req("POST", "/api/halt", {}); req("POST", "/api/halt", {})
s2 = req("GET", "/api/state")[1]
check("second halt logs no duplicate event (QA-13)", len(s2.get("events", [])) - ev_before <= 1, f"+{len(s2.get('events', [])) - ev_before}")
check("release with RESUME after double halt", req("POST", "/api/resume-trading", {"confirm": "RESUME"})[0] == 200)
check("cross-site origin refused", req("POST", "/api/halt", {}, origin="http://evil.example")[0] == 403)
check("missing origin refused", req("POST", "/api/halt", {}, origin=None)[0] == 403)
check("default 8080 origin refused when public port is 18080", req("POST", "/api/halt", {}, origin="http://127.0.0.1:8080", host="127.0.0.1:8080")[0] == 403)
check("DNS-rebinding host refused", req("POST", "/api/halt", {}, origin="http://evil.example:18080", host="evil.example:18080")[0] == 403)
check("unicode limit -> 400 (QA-8)", req("GET", "/api/messages?limit=%C2%B2")[0] == 400)
check("limit 999999 -> 400", req("GET", "/api/messages?limit=999999")[0] == 400)
check("unknown path -> 404", req("GET", "/api/nope")[0] == 404)
check("report traversal -> 404", req("GET", "/api/reports/..%2f..%2fetc%2fpasswd")[0] in (400, 404))
with socket.create_connection((HOST, PORT), timeout=5) as sk:
    sk.sendall(f"POST /api/halt HTTP/1.1\r\nHost: {HOST}:{PORT}\r\nOrigin: {ORIGIN}\r\nContent-Length: ²\r\n\r\n".encode("latin-1"))
    check("unicode Content-Length gets a 4xx reply (QA-8)", sk.recv(64).startswith(b"HTTP/1.0 4"))
check("not halted by malformed request", req("GET", "/api/state")[1].get("halted") is False)

# New company archives (QA-3): two resets back to back
a = req("POST", "/api/new-company", {"confirm": "NEW COMPANY"})
req("POST", "/api/staff-meeting", {})  # forces the new company's ledger to be written before the next reset
b = req("POST", "/api/new-company", {"confirm": "NEW COMPANY"})
main = lambda r: [n for n in r[1].get("archived", []) if n.endswith(".sqlite3")]
names = main(a) + main(b)
check("two resets -> two distinct ledger archives (QA-3)", a[0] == b[0] == 200 and len(names) == 2 and len(set(names)) == 2, str(names))

# Restart recovery
before = req("GET", "/api/state")[1]
subprocess.run(["docker", "restart", "penny-rehearsal"], check=True, capture_output=True)
for _ in range(30):
    try:
        after = req("GET", "/api/state")[1]; break
    except OSError: time.sleep(1)
check("state survives restart", after.get("ledger_seq", 0) >= before.get("ledger_seq", 0) and after.get("cash") is not None,
      f"seq {before.get('ledger_seq')} -> {after.get('ledger_seq')}")

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
sys.exit(1 if failed else 0)
