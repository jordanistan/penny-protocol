import json, os, re, shutil, sqlite3, threading, time, logging
from datetime import datetime, timezone
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from concurrent.futures import ThreadPoolExecutor
from engine import COINS, initial, step, event, needs_history
import candles
from execution import ExecutionConfig
from marketdata import attach_rules, parse_book, parse_product
import competition as comp_mod
import progression
import meeting as meeting_mod
import redteam
import reports
import news
from guardian import DEFAULT_LIMITS
from protocol import Evidence, Message
from inference import InferenceError, InferenceService, ReviewScheduler, validate_endpoint
from research import ResearchGateway, publish_items
from protocol import ROLES, MessageBus, ProtocolError, messages_from_journal
from storage import iter_ledger, load as load_state, save as save_state
from websocket_feed import CoinbaseWebSocketFeed

ROOT=Path(__file__).resolve().parent
DB=Path(os.getenv('PENNY_DB','data/penny.sqlite3')); DB.parent.mkdir(parents=True,exist_ok=True)
LOCK=threading.Lock(); INTERVAL=max(15,int(os.getenv('PENNY_INTERVAL','30')))
FEED=CoinbaseWebSocketFeed(); STOP=threading.Event(); BUS=MessageBus(500)
MESSAGE_ID=re.compile(r'^msg-[0-9]{12}$'); RECORD_ID=re.compile(r'^ledger-[0-9]{20}$'); REBUILD_RECORDS=2000
RESEARCH_ENABLED=os.getenv('PENNY_RESEARCH','0')=='1'; GATEWAY=ResearchGateway()
def ascii_int(text): return text.isascii() and text.isdigit()  # str.isdigit alone accepts '²', which int() rejects
def public_port(value):
    # Host port the browser uses; set PENNY_PUBLIC_PORT when Compose publishes somewhere other than 8080.
    return value if value and ascii_int(value) and 1<=int(value)<=65535 and str(int(value))==value else '8080'
PUBLIC_PORT=public_port(os.getenv('PENNY_PUBLIC_PORT'))
def configure_model(url=None, model=None, bus=None):
    # Opt-in shared local model; an invalid endpoint disables it rather than falling back to anything remote.
    if not url or not model: return None
    try: return InferenceService(validate_endpoint(url), model, bus or BUS)
    except InferenceError as exc: logging.error('model disabled: %s', exc); return None
MODEL=None; REVIEWS=ReviewScheduler()
CONFIG=ExecutionConfig(fee_rate=os.getenv('PENNY_FEE_RATE','0.006'),slippage_rate=os.getenv('PENNY_SLIPPAGE_RATE','0.001'),max_quote_age_seconds=int(os.getenv('PENNY_MAX_QUOTE_AGE','90')))
def load(): return load_state(DB,initial)
def save(s): save_state(DB,s)
MAX_REST_BYTES=1<<20  # book and product replies are a few KB; a larger body is refused, not parsed
def read_json(r):
    body=r.read(MAX_REST_BYTES+1)
    if len(body)>MAX_REST_BYTES: raise ValueError(f'response larger than {MAX_REST_BYTES} bytes')
    return json.loads(body)
def fetch(c):
    try:
        with urlopen(Request(f'https://api.exchange.coinbase.com/products/{c}/book?level=1',headers={'User-Agent':'PennyProtocol/0.2','Cache-Control':'no-cache'}),timeout=8) as r:  # nosec B310 - fixed HTTPS host, allowlisted product
            return c,parse_book(read_json(r))
    except Exception as exc: logging.warning('%s: %s',c,exc); return c,None
def fetch_rule(c):
    try:
        with urlopen(Request(f'https://api.exchange.coinbase.com/products/{c}',headers={'User-Agent':'PennyProtocol/0.2','Cache-Control':'no-cache'}),timeout=8) as r: raw=read_json(r)  # nosec B310 - fixed HTTPS host
        return c,parse_product(raw,c)
    except Exception as exc: logging.warning('%s rules: %s',c,exc); return c,None
def publish(records, bus=None, model=None, reviews=None):
    # Conversations are derived from ledger records only; a translation fault never blocks trading.
    bus=bus or BUS
    try: posted=messages_from_journal(records, bus)
    except (ProtocolError, KeyError, ValueError, ArithmeticError): logging.exception('message translation failed'); return []
    model=MODEL if model is None else model
    if model is not None:
        for agent,message_id in (reviews or REVIEWS).targets(bus,posted): model.submit(agent,message_id)
    return posted
def rebuild_bus(path=None, bus=None):
    path=path or DB
    if Path(path).exists(): publish(list(iter_ledger(path,tail=REBUILD_RECORDS)),bus)
def messages_api(url, bus=None):
    bus=bus or BUS; parts=urlsplit(url); query=parse_qs(parts.query,keep_blank_values=True)
    if any(len(v)!=1 for v in query.values()): return 400,{'error':'repeated parameter'}
    query={k:v[0] for k,v in query.items()}
    if parts.path=='/api/messages/thread':
        if set(query)!={'id'} or not MESSAGE_ID.match(query['id']): return 400,{'error':'id must be a message id'}
        return 200,{'messages':bus.thread(query['id'])}
    if set(query)-{'sender','decision','limit'}: return 400,{'error':'unknown parameter'}
    sender=query.get('sender'); decision=query.get('decision'); limit=query.get('limit','50')
    if sender is not None and sender not in ROLES: return 400,{'error':'unknown sender'}
    if decision is not None and not RECORD_ID.match(decision): return 400,{'error':'decision must be a ledger record id'}
    if not ascii_int(limit) or not 1<=int(limit)<=500: return 400,{'error':'limit must be 1-500'}
    return 200,{'messages':bus.history(sender=sender,decision_id=decision,limit=int(limit))}
def research_worker(gateway=None, bus=None, stop=None):
    # Opt-in only. Research becomes Oracle messages; it never reaches the engine or risk gate.
    gateway=gateway or GATEWAY; stop=stop or STOP
    while not stop.is_set():
        try:
            now=datetime.now(timezone.utc); publish_items(gateway.poll(now),bus or BUS,now.isoformat())
        except Exception: logging.exception('research cycle failed')
        stop.wait(60)
REPORT_EVERY=120
def run_sandboxes(s, quotes, now, bus=None):
    # Isolated strategy portfolios on the same fresh observations; never touches the main wallet.
    try:
        comp=s.setdefault('competition',comp_mod.new_competition(now.isoformat()))
        comp_mod.step_competition(comp,comp_mod.fresh_quotes(quotes,now,CONFIG),now.isoformat(),CONFIG,paused=s['paused'],risk_review=s.get('risk_review'))
        if comp['ticks']%REPORT_EVERY==0:
            top=comp_mod.leaderboard(comp)[0]
            (bus or BUS).post(Message('Architect','REPORT',now.isoformat(),
                f"Sandbox leader after {comp['ticks']} observations: {top['strategy']} at ${D(top['equity']):.2f} "
                f"({top['exits']} exits). Small samples are not evidence of an edge.",
                evidence=(Evidence('calculation',f"competition:tick-{comp['ticks']}",now.isoformat(),'sandbox leaderboard'),),
                data={'leader':top['strategy'],'equity':top['equity']}))
    except Exception: logging.exception('sandbox competition failed')
def competition_api(s):
    comp=s.get('competition')
    if not comp: return {'leaderboard':[],'promotion':[]}
    rows=comp_mod.leaderboard(comp)
    return {'leaderboard':rows,'promotion':[comp_mod.promotion_report(r,rows) for r in rows if not r['benchmark']],
            'disclaimer':'Paper sandboxes on live public data; not evidence of an edge. Promotion needs owner approval and reviewed code.'}
STOPPED='EMERGENCY STOP — no simulated orders'
def cycle(s, quotes, now, bus=None):
    # One engine cycle. Emergency stop skips every simulated order path, main and sandbox.
    bus=bus or BUS
    if s.get('halted'):
        from engine import mark  # valuation only: quotes, equity and curve stay live, no order of any kind
        mark(s,quotes,now,CONFIG); return []  # mark() sets a status starting with STOPPED
    step(s,quotes,now,CONFIG); run_sandboxes(s,quotes,now,bus)
    records=list(s['_journal'])
    sandboxes=(s.get('competition') or {}).get('sandboxes',{})
    benchmark=sandboxes.get('btc_hold',{}).get('equity')
    earned=progression.update(s.setdefault('progress',progression.new_progress()),records,s,now.isoformat(),benchmark)
    s['_milestones']=earned
    return records
def announce(records, earned, bus=None):
    marks=[r for r in records if r.get('kind')=='equity']
    if not marks: return
    for kind,title in earned:
        (bus or BUS).post(Message('Penny','REPORT',marks[-1]['occurred_at'],
            (f'Company level reached: {title}.' if kind=='level' else f'Achievement earned: {title}.')+' A game milestone, not a forecast.',
            evidence=(Evidence('ledger',marks[-1]['record_id'],marks[-1]['occurred_at'],'equity mark'),),data={'milestone':title}))
def allowed_host(host):
    # Every request must name the loopback dashboard; a DNS-rebinding page sends its own name and is refused.
    return host in (f'localhost:{PUBLIC_PORT}',f'127.0.0.1:{PUBLIC_PORT}')
def allowed_origin(origin, host):
    # Controls accept only same-origin requests from the loopback dashboard (blocks CSRF and DNS rebinding).
    return allowed_host(host) and origin==f'http://{host}'
def probe_control_origin():
    other='9999' if PUBLIC_PORT!='9999' else '9998'; p=PUBLIC_PORT  # attacks target the port the dashboard really uses
    attacks={'cross-site page':('http://evil.example',f'localhost:{p}'),'DNS rebinding':(f'http://evil.example:{p}',f'evil.example:{p}'),
             'missing origin':('',f'localhost:{p}'),'origin/host mismatch':(f'http://127.0.0.1:{p}',f'localhost:{p}'),'other port':(f'http://localhost:{other}',f'localhost:{other}')}
    leaked=[n for n,(o,h) in attacks.items() if allowed_origin(o,h)]
    if allowed_host(f'evil.example:{p}'): leaked.append('GET via rebinding host')  # reads are Host-checked too (SEC-3)
    if not allowed_origin(f'http://localhost:{PUBLIC_PORT}',f'localhost:{PUBLIC_PORT}'): return False,'probe is invalid: the real dashboard was refused'
    return not leaked,(f"accepted: {', '.join(leaked)}" if leaked else f'refused all {len(attacks)+1} forged control and read requests')
def probe_api_parameters():
    attacks=['/api/messages?limit=999999','/api/messages?limit=-1','/api/messages?sender=Mallory','/api/messages?sender=Hex&sender=Penny',
             '/api/messages?decision=../../etc/passwd','/api/messages/thread?id=msg-1%27%20OR%201=1','/api/messages?unknown=1']
    leaked=[a for a in attacks if messages_api(a,MessageBus())[0]!=400]
    return not leaked,(f'accepted: {leaked}' if leaked else f'rejected all {len(attacks)} malformed API queries')
APP_PROBES=(redteam.Probe('control-origin','Penny','forged control requests (CSRF, DNS rebinding)',probe_control_origin),
            redteam.Probe('api-parameters','Architect','malformed and injected API query parameters',probe_api_parameters))
REDTEAM_EVERY=120; LAST_SWEEP={'at':None,'results':[]}
def security_sweep(now, bus=None):
    # Hex's sweep: offline probes of our own defences. Results are reported; nothing is changed.
    results=redteam.run_sweep(redteam.CORE_PROBES+APP_PROBES)
    LAST_SWEEP.update(at=now.isoformat(),results=results)
    redteam.publish_sweep(results,bus or BUS,now.isoformat())
    return results
def sweep_summary():
    results=LAST_SWEEP['results']
    if not results: return None
    failed=[(r['probe'],r['target']) for r in results if not r['held']]
    return {'held':len(results)-len(failed),'total':len(results),'failed':failed}
def meeting_context(s, now):
    quotes=s.get('quotes') or {}
    rows=comp_mod.leaderboard(s['competition']) if s.get('competition') else []
    candidates=[r for r in rows if not r['benchmark']]
    return {'source':s.get('source') or 'no feed yet','fresh':len(comp_mod.fresh_quotes(quotes,now,CONFIG)),'total':len(COINS),
            'research_enabled':RESEARCH_ENABLED,'research':GATEWAY.status(),'model':MODEL.stats() if MODEL else None,
            'storage':STORAGE.status(),'leader':candidates[0] if candidates else None,
            'eligible':[r['strategy'] for r in candidates if comp_mod.promotion_report(r,rows)['eligible']],'redteam':sweep_summary()}
def staff_meeting(s, now, bus=None, reason='called by the owner'):
    return meeting_mod.hold_meeting(s,meeting_context(s,now),DEFAULT_LIMITS,bus or BUS,now.isoformat(),reason)
def meeting_due(s, now):
    # One scheduled meeting per UTC day (the first cycle of the day, or the first after start-up that day).
    day=now.date().isoformat()
    if s.get('last_meeting_day')==day: return False
    s['last_meeting_day']=day; return True
REPORTS=Path(os.getenv('PENNY_REPORTS',str(DB.parent/'reports'))); REPORT_WINDOW_RECORDS=20000
def daily_report(s, now, meeting_ids=(), bus=None, db=None, directory=None):
    # Penny's daily note, built only from recorded data; the employees themselves never write files.
    bus=bus or BUS; db=Path(db or DB)
    records=list(iter_ledger(db,tail=REPORT_WINDOW_RECORDS)) if db.exists() else []
    board=bus.history(limit=500); meeting_id=next((m['data'].get('meeting') for m in board if meeting_ids and m['message_id']==meeting_ids[0]),None)
    minutes=[m for m in board if meeting_id and m['data'].get('meeting')==meeting_id]
    text=reports.build(now.date().isoformat(),now,s,records,board,LAST_SWEEP,competition_api(s),minutes)
    return reports.write(directory or REPORTS,now.date().isoformat(),text)
NEWS_TTL=30; NEWS_CACHE={'at':None,'body':None}
def news_api(s, now, bus=None, db=None, clock=time.monotonic):
    # Billboard headlines from recorded data; cached because each build reads the recent ledger.
    stamp=clock()
    if db is None and NEWS_CACHE['at'] is not None and stamp-NEWS_CACHE['at']<NEWS_TTL: return NEWS_CACHE['body']
    path=Path(db or DB); records=list(iter_ledger(path,tail=REPORT_WINDOW_RECORDS)) if path.exists() else []
    body={'at':now.isoformat(),'items':news.headlines(now,s,records,(bus or BUS).history(limit=500),LAST_SWEEP,competition_api(s))}
    if db is None: NEWS_CACHE.update(at=stamp,body=body)
    return body
def scout_watch(previous, source, fresh, total, now, bus=None):
    # Scout speaks only when the feed situation changes, so a healthy feed stays quiet.
    current=f'{source}|{fresh}/{total}'
    if current!=previous:
        detail='all quotes fresh' if fresh==total else ('no fresh quotes; trading pauses' if fresh==0 else 'some quotes stale; those products pause')
        (bus or BUS).post(Message('Scout','OBSERVATION',now.isoformat(),f'Market feed: {source}, {fresh} of {total} fresh ({detail}).',
            evidence=(Evidence('market_quote',f'feed:{fresh}-of-{total}',now.isoformat(),source[:120]),),data={'source':source,'fresh':str(fresh)}))
    return current
class StorageHealth:
    """Tracks persistence failures (e.g. a full disk). While storage fails, no cycle
    is committed, so no simulated trade happens on unsaved state. Logs once per outage."""
    def __init__(self): self._lock=threading.Lock(); self._error=None; self._since=None; self._failures=0
    def failed(self, exc):
        with self._lock:
            first=self._error is None; self._failures+=1; self._error=str(exc)[:160]
            self._since=self._since or datetime.now(timezone.utc).isoformat()
        if first: logging.error('storage unavailable; simulation paused until it recovers: %s',exc)
    def ok(self):
        with self._lock:
            failures=self._failures if self._error else 0; self._error=None; self._since=None; self._failures=0
        if failures: logging.warning('storage recovered after %d failed attempts',failures)
    def status(self):
        with self._lock: return {'ok':self._error is None,'error':self._error,'since':self._since,'failed_attempts':self._failures}
STORAGE=StorageHealth()
SEED_RETRY=300
def fetch_history(now, pool, fetcher=None):
    # Network outside the state lock; a failed product is simply absent and retried later.
    fetcher=fetcher or candles.fetch_hourly
    def one(c):
        try: return c,fetcher(c,now)
        except Exception as exc: logging.warning('%s history: %s',c,exc); return c,None
    return {c:v for c,v in pool.map(one,COINS) if v is not None}
def apply_history(s, fetched, now):
    return candles.seed(s,now,fetcher=lambda c,_now: fetched[c])
def worker():
    rules={}; cycles=0; feed_seen=None; last_seed=None; need_history=True
    with ThreadPoolExecutor(max_workers=5) as pool:
        while True:
            try:
                # Decided from the company's own state, so a new company or a long outage reloads history too.
                if need_history and (last_seed is None or time.monotonic()-last_seed>=SEED_RETRY):
                    last_seed=time.monotonic(); fetched=fetch_history(datetime.now(timezone.utc),pool)
                    if fetched:
                        with LOCK: s=load(); apply_history(s,fetched,datetime.now(timezone.utc)); save(s)
                if len(rules)<len(COINS) or cycles%120==0:
                    rules={c:r for c,r in pool.map(fetch_rule,COINS) if r is not None}
                quotes=attach_rules(FEED.latest(),rules)
                source='Coinbase public WebSocket'
                if len(quotes)<len(COINS):
                    quotes=attach_rules({c:q for c,q in pool.map(fetch,COINS) if q is not None},rules)
                    source='Coinbase public REST fallback'
                with LOCK:
                    s=load(); s['source']=source; s['feed_health']=FEED.health(); now=datetime.now(timezone.utc); records=cycle(s,quotes,now); need_history=needs_history(s,now); earned=s.pop('_milestones',[]); meet=meeting_due(s,now); save(s); STORAGE.ok(); publish(records); announce(records,earned)
                    feed_seen=scout_watch(feed_seen,source,len(comp_mod.fresh_quotes(quotes,now,CONFIG)),len(COINS),now)
                    if cycles%REDTEAM_EVERY==0: security_sweep(now)
                    if meet: daily_report(s,now,staff_meeting(s,now,reason='daily'))
            except sqlite3.Error as exc: STORAGE.failed(exc)
            except Exception: logging.exception('worker cycle failed')
            cycles+=1
            time.sleep(INTERVAL)
def set_paused(s, paused):
    # Resuming after a drawdown halt is the owner's review: the peak resets to current equity so entries can restart.
    s['paused']=paused
    if not paused and s.get('risk_review'):
        event(s,'Guardian',f"Owner reviewed the drawdown halt ({s.pop('risk_review')}); drawdown now measured from ${D(s['equity']):.2f}.")
        s['peak']=s['equity']
    event(s,'Penny','Operator '+('paused new entries.' if paused else 'resumed new entries.'))
CONFIRMATIONS={'/api/resume-trading':'RESUME','/api/new-company':'NEW COMPANY'}
REVIEW_CONFIRMATION='REVIEWED'  # /api/resume needs it only while a latched drawdown halt awaits review (SEC-1)
def reports_dir(db): return REPORTS if Path(db)==DB else Path(db).parent/'reports'
def confirmed(body, phrase): return isinstance(body,dict) and body.get('confirm')==phrase
def control(path, body, db=None, bus=None):
    # Operator safety controls. Destructive or risk-raising actions need a typed confirmation phrase.
    db=Path(db or DB); bus=bus or BUS
    if path in CONFIRMATIONS and not confirmed(body,CONFIRMATIONS[path]):
        return 400,{'error':f'confirmation required: send {{"confirm": "{CONFIRMATIONS[path]}"}}'}
    with LOCK:
        if path in ('/api/pause','/api/resume'):
            s=load_state(db,initial)
            if path=='/api/resume' and s.get('risk_review') and not confirmed(body,REVIEW_CONFIRMATION):
                return 400,{'error':f'drawdown halt awaits review ({s["risk_review"]}): send {{"confirm": "{REVIEW_CONFIRMATION}"}}','risk_review':s['risk_review']}
            set_paused(s,path=='/api/pause'); save_state(db,s)
            return 200,{'ok':True,'paused':s['paused']}
        if path=='/api/halt':
            # Idempotent: stopping twice changes nothing and logs nothing.
            s=load_state(db,initial)
            if not s.get('halted'):
                s['halted']=True; s['status']=STOPPED
                event(s,'Guardian','Emergency stop engaged by operator. No simulated orders of any kind.'); save_state(db,s)
            return 200,{'ok':True,'halted':True}
        if path=='/api/resume-trading':
            s=load_state(db,initial)
            if s.get('halted'):
                s['halted']=False; s['status']='emergency stop released — trading resumes next cycle'
                event(s,'Guardian','Emergency stop released by operator.'); save_state(db,s)
            return 200,{'ok':True,'halted':False}
        if path=='/api/staff-meeting':
            s=load_state(db,initial); ids=staff_meeting(s,datetime.now(timezone.utc),bus)
            return 200,{'ok':True,'messages':len(ids)}
        if path=='/api/daily-report':
            s=load_state(db,initial); written=daily_report(s,datetime.now(timezone.utc),bus=bus,db=db,directory=reports_dir(db))
            return 200,{'ok':True,'report':written.name}
        if path=='/api/new-company':
            # Archive, never delete: the previous company's append-only ledger is kept for research.
            # An engaged emergency stop carries over: only a typed RESUME releases it (QA-11).
            halted=db.exists() and bool(load_state(db,initial).get('halted'))
            stamp_=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'); archive=db.parent/'archive'; archive.mkdir(exist_ok=True)
            base,n=stamp_,1
            while any((archive/f'{db.stem}-{stamp_}{x}').exists() for x in (db.suffix,db.suffix+'-wal',db.suffix+'-shm','-reports')): n+=1; stamp_=f'{base}-{n}'  # never overwrite an archive
            moved=[]
            for suffix in ('','-wal','-shm'):
                source=Path(str(db)+suffix)
                if source.exists(): target=archive/f'{db.stem}-{stamp_}{db.suffix}{suffix}'; source.rename(target); moved.append(target.name)
            # Re-apply the stop before anything else can fail, so a fresh company never starts unhalted.
            if halted:
                s=load_state(db,initial); s['halted']=True; s['status']=STOPPED
                event(s,'Guardian','New company started; the emergency stop stays engaged until released with RESUME.'); save_state(db,s)
            # Daily reports go with their ledger, so the new company neither overwrites nor lists them (QA-10).
            folder=reports_dir(db); notes=[p for p in folder.glob('*.md') if reports.DAY.match(p.stem)] if folder.is_dir() else []
            if notes:
                target=archive/f'{db.stem}-{stamp_}-reports'; target.mkdir()
                for p in notes: shutil.move(str(p),str(target/p.name))
                moved.append(target.name)
            bus.clear(); NEWS_CACHE.update(at=None,body=None)  # the billboard must not show the archived company (QA-12)
            return 200,{'ok':True,'archived':moved,'halted':halted}
    return 404,{'error':'unknown control'}
class Handler(BaseHTTPRequestHandler):
    timeout=30  # a client that stalls mid-request releases its thread instead of holding it forever
    server_version='PennyProtocol'; sys_version=''  # no Python version in the Server header (SEC-20)
    def version_string(self): return self.server_version
    def send(self,body,content='application/json',code=200):
        self.send_response(code); self.send_header('Content-Type',content); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY'); self.send_header('Content-Security-Policy',"frame-ancestors 'none'"); self.end_headers(); self.wfile.write(body)
    def storage_failure(self,exc):
        STORAGE.failed(exc); self.send(json.dumps({'error':'storage unavailable','storage':STORAGE.status()}).encode(),code=503)
    def do_GET(self):
        try: self.route_get()
        except sqlite3.Error as exc: self.storage_failure(exc)
    def do_POST(self):
        try: self.route_post()
        except (TimeoutError,ConnectionError): self.close_connection=True  # client stalled or hung up; not a storage failure
        except (sqlite3.Error,OSError) as exc: self.storage_failure(exc)
    def route_get(self):
        # Reads are local-only too: a DNS-rebinding page names its own host and is refused (SEC-3).
        if not allowed_host(self.headers.get('Host','')): self.send(b'Forbidden','text/plain',403); return
        if self.path=='/api/state':
            with LOCK: s=load()
            # bars (hourly trend history, ~255 KB) stay server-side: the UI never reads them.
            s.pop('_journal',None); s.pop('bars',None); s['storage']=STORAGE.status()
            s.setdefault('execution_assumptions',{'max_quote_age_seconds':CONFIG.max_quote_age_seconds})  # the UI's STALE limit before the first cycle
            self.send(json.dumps(s).encode()); return
        if urlsplit(self.path).path in ('/api/messages','/api/messages/thread'):
            code,body=messages_api(self.path); self.send(json.dumps(body).encode(),code=code); return
        if self.path=='/api/competition':
            with LOCK: s=load()
            self.send(json.dumps(competition_api(s)).encode()); return
        if self.path=='/api/progress':
            with LOCK: s=load()
            self.send(json.dumps(progression.summary(s.get('progress') or progression.new_progress(),s['peak'])).encode()); return
        if self.path=='/api/inference':
            self.send(json.dumps({'enabled':MODEL is not None,**(MODEL.stats() if MODEL else {})}).encode()); return
        if self.path=='/api/redteam':
            self.send(json.dumps({'at':LAST_SWEEP['at'],'results':LAST_SWEEP['results']}).encode()); return
        if self.path=='/api/reports':
            self.send(json.dumps({'reports':reports.available(REPORTS)}).encode()); return
        if self.path.startswith('/api/reports/'):
            day=self.path[len('/api/reports/'):]
            if not reports.DAY.match(day) or not (REPORTS/f'{day}.md').is_file(): self.send(b'Not found','text/plain',404); return
            self.send((REPORTS/f'{day}.md').read_bytes(),'text/plain; charset=utf-8'); return
        if self.path=='/api/news':
            with LOCK: s=load()
            self.send(json.dumps(news_api(s,datetime.now(timezone.utc))).encode()); return
        if self.path=='/api/research':
            self.send(json.dumps({'enabled':RESEARCH_ENABLED,'sources':GATEWAY.status()}).encode()); return
        if self.path=='/': self.send((ROOT/'web/index.html').read_bytes(),'text/html; charset=utf-8'); return
        self.send(b'Not found','text/plain',404)
    def route_post(self):
        # Local-only, reject cross-origin browser requests; no order endpoints.
        origin=self.headers.get('Origin',''); host=self.headers.get('Host','')
        if not allowed_origin(origin,host):
            self.send(b'Forbidden','text/plain',403); return
        if self.path not in CONFIRMATIONS and self.path not in ('/api/pause','/api/resume','/api/halt','/api/staff-meeting','/api/daily-report'): self.send(b'Not found','text/plain',404); return
        length=self.headers.get('Content-Length','0')
        if not ascii_int(length): self.send(b'{"error":"invalid Content-Length"}',code=400); return
        if int(length)>256: self.send(b'{"error":"body too large"}',code=413); return
        try: body=json.loads(self.rfile.read(int(length)) or b'{}')
        except ValueError: self.send(b'{"error":"invalid JSON"}',code=400); return
        code,result=control(self.path,body)
        self.send(json.dumps(result).encode(),code=code)
if __name__=='__main__':
    logging.basicConfig(level=logging.INFO)
    try: rebuild_bus()
    except sqlite3.Error as exc: STORAGE.failed(exc)  # start anyway; the worker retries every cycle
    MODEL=configure_model(os.getenv('PENNY_MODEL_URL'),os.getenv('PENNY_MODEL')); FEED.start(STOP); threading.Thread(target=worker,daemon=True).start()
    if RESEARCH_ENABLED: threading.Thread(target=research_worker,daemon=True).start()
    if MODEL is not None: threading.Thread(target=MODEL.run,args=(STOP,),daemon=True).start()
    try: ThreadingHTTPServer((os.getenv('PENNY_BIND','127.0.0.1'),8080),Handler).serve_forever()
    finally: STOP.set()
