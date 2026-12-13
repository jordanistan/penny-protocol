import json, os, threading, time, logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from concurrent.futures import ThreadPoolExecutor
from engine import COINS, initial, step, event
from execution import ExecutionConfig
from marketdata import attach_rules, parse_book, parse_product
from storage import load as load_state, save as save_state
from websocket_feed import CoinbaseWebSocketFeed

ROOT=Path(__file__).resolve().parent
DB=Path(os.getenv('PENNY_DB','data/penny.sqlite3')); DB.parent.mkdir(parents=True,exist_ok=True)
LOCK=threading.Lock(); INTERVAL=max(15,int(os.getenv('PENNY_INTERVAL','30')))
FEED=CoinbaseWebSocketFeed(); STOP=threading.Event()
CONFIG=ExecutionConfig(fee_rate=os.getenv('PENNY_FEE_RATE','0.006'),slippage_rate=os.getenv('PENNY_SLIPPAGE_RATE','0.001'),max_quote_age_seconds=int(os.getenv('PENNY_MAX_QUOTE_AGE','90')))
def load(): return load_state(DB,initial)
def save(s): save_state(DB,s)
def fetch(c):
    try:
        with urlopen(Request(f'https://api.exchange.coinbase.com/products/{c}/book?level=1',headers={'User-Agent':'PennyProtocol/0.2','Cache-Control':'no-cache'}),timeout=8) as r:
            return c,parse_book(json.load(r))
    except Exception as exc: logging.warning('%s: %s',c,exc); return c,None
def fetch_rule(c):
    try:
        with urlopen(Request(f'https://api.exchange.coinbase.com/products/{c}',headers={'User-Agent':'PennyProtocol/0.2','Cache-Control':'no-cache'}),timeout=8) as r: raw=json.load(r)
        return c,parse_product(raw,c)
    except Exception as exc: logging.warning('%s rules: %s',c,exc); return c,None
def worker():
    rules={}; cycles=0
    with ThreadPoolExecutor(max_workers=5) as pool:
        while True:
            try:
                if len(rules)<len(COINS) or cycles%120==0:
                    rules={c:r for c,r in pool.map(fetch_rule,COINS) if r is not None}
                quotes=attach_rules(FEED.latest(),rules)
                source='Coinbase public WebSocket'
                if len(quotes)<len(COINS):
                    quotes=attach_rules({c:q for c,q in pool.map(fetch,COINS) if q is not None},rules)
                    source='Coinbase public REST fallback'
                with LOCK:
                    s=load(); s['source']=source; s['feed_health']=FEED.health(); step(s,quotes,config=CONFIG); save(s)
            except Exception: logging.exception('worker cycle failed')
            cycles+=1
            time.sleep(INTERVAL)
class Handler(BaseHTTPRequestHandler):
    def send(self,body,content='application/json',code=200):
        self.send_response(code); self.send_header('Content-Type',content); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path=='/api/state':
            with LOCK: s=load()
            self.send(json.dumps(s).encode()); return
        if self.path=='/': self.send((ROOT/'web/index.html').read_bytes(),'text/html; charset=utf-8'); return
        self.send(b'Not found','text/plain',404)
    def do_POST(self):
        # Local-only, reject cross-origin browser requests; no order endpoints.
        origin=self.headers.get('Origin',''); host=self.headers.get('Host','')
        if origin!=f'http://{host}' or host not in ('localhost:8080','127.0.0.1:8080'):
            self.send(b'Forbidden','text/plain',403); return
        if self.path not in ('/api/pause','/api/resume'): self.send(b'Not found','text/plain',404); return
        with LOCK:
            s=load(); s['paused']=self.path.endswith('pause'); event(s,'Penny','Operator '+('paused new entries.' if s['paused'] else 'resumed new entries.')); save(s)
        self.send(b'{"ok":true}')
if __name__=='__main__':
    logging.basicConfig(level=logging.INFO); FEED.start(STOP); threading.Thread(target=worker,daemon=True).start()
    try: ThreadingHTTPServer((os.getenv('PENNY_BIND','127.0.0.1'),8080),Handler).serve_forever()
    finally: STOP.set()
