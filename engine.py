"""Paper-only engine. No credentials, no exchange order methods."""
from decimal import Decimal as D
from datetime import datetime, timezone

COINS = ('BTC-USD','ETH-USD','SOL-USD','LINK-USD','AVAX-USD')
ROLES = {'Scout':'Market intelligence','Oracle':'Data reconnaissance','Newton':'Quantitative analysis','Sage':'Strategy','Guardian':'Risk','Ace':'Paper execution','Architect':'Quality assurance','Penny':'Portfolio management'}
FEE = D('0.006')  # illustrative per side, configurable in later release
SLIP = D('0.001')

def current_time(now=None):
    value=now if now is not None else datetime.now(timezone.utc)
    if value.tzinfo is None: raise ValueError('time must include a timezone')
    return value.astimezone(timezone.utc)
def stamp(now=None): return current_time(now).isoformat()
def initial(now=None):
    return dict(cash='100', equity='100', peak='100', day_start='100', day=stamp(now)[:10], positions={}, quotes={}, history={}, events=[], trades=[], curve=[], agents={}, tick=0, status='warming up', source='Coinbase public REST', paused=False, ledger_seq=0, _journal=[])
def event(s, agent, message, now=None):
    e=dict(time=stamp(now),agent=agent,message=message)
    s['events']=(s['events']+[e])[-160:]; s['agents'][agent]=e

def record(s, kind, payload, decision_id=None, now=None):
    if kind not in ('decision','order','fill','equity'): raise ValueError('invalid ledger kind')
    s['ledger_seq']=s.get('ledger_seq',0)+1
    record_id=f'ledger-{s["ledger_seq"]:020d}'
    r=dict(sequence=s['ledger_seq'],record_id=record_id,kind=kind,occurred_at=stamp(now),payload=payload)
    if decision_id is not None: r['decision_id']=decision_id
    s.setdefault('_journal',[]).append(r)
    return record_id

def quote(raw, now=None):
    bid,ask=D(str(raw['bid'])),D(str(raw['ask']))
    if not bid.is_finite() or not ask.is_finite() or not (0<bid<=ask): raise ValueError('invalid quote')
    # last trade time is an additional conservative freshness proxy
    t=datetime.fromisoformat(raw['time'].replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('quote time must include a timezone')
    age=(current_time(now)-t.astimezone(timezone.utc)).total_seconds()
    if not -5<=age<=120: raise ValueError('stale ticker')
    return {'bid':str(bid),'ask':str(ask),'time':raw['time']}

def sell_value(q, bid): return q*bid*(1-SLIP)*(1-FEE)
def equity(s):
    return D(s['cash'])+sum((sell_value(D(p['qty']),D(s['quotes'][c]['bid'])) for c,p in s['positions'].items()), D(0))
def step(s, quotes, now=None):
    now=current_time(now)
    s['tick']+=1
    if not quotes:
        s['status']='feed unavailable — no new fills'; event(s,'Oracle','No fresh market data. Trading suspended.',now)
        decision_id=record(s,'decision',dict(tick=s['tick'],outcome='ABSTAIN',reason='feed unavailable'),now=now)
        s['_journal'][-1]['decision_id']=decision_id
        return
    s['status']='partial feed' if len(quotes)<len(COINS) else 'market data received'
    event(s,'Scout',f'Received {len(quotes)} fresh public ticker snapshots.',now)
    event(s,'Oracle',f'{len(COINS)-len(quotes)} products unavailable; missing quotes cannot be traded.',now)
    for c,q in quotes.items():
        s['quotes'][c]=q
        h=s['history'].setdefault(c,[])
        h.append(str((D(q['bid'])+D(q['ask']))/2)); del h[:-30]
    value=equity(s)
    if s['day']!=stamp(now)[:10]: s['day']=stamp(now)[:10]; s['day_start']=str(value)
    s['peak']=str(max(D(s['peak']),value))
    # Exit logic before entries; never sell on a cached quote.
    for c,p in list(s['positions'].items()):
        if c not in quotes: continue
        proceeds=sell_value(D(p['qty']),D(quotes[c]['bid'])); pnl=proceeds-D(p['cost']); ret=pnl/D(p['cost'])
        if ret>=D('.03') or ret<=D('-.025') or s['tick']-p['tick']>=60:
            decision_id=record(s,'decision',dict(tick=s['tick'],coin=c,outcome='SELL',reason='exit rule',net_return=str(ret)),now=now)
            s['_journal'][-1]['decision_id']=decision_id
            order_id=record(s,'order',dict(tick=s['tick'],coin=c,side='SELL',quantity=p['qty'],order_type='simulated market'),decision_id,now)
            s['cash']=str(D(s['cash'])+proceeds); del s['positions'][c]
            s['trades']=(s['trades']+[dict(time=stamp(now),coin=c,side='SELL',value=str(proceeds),pnl=str(pnl))])[-500:]
            record(s,'fill',dict(tick=s['tick'],order_id=order_id,coin=c,side='SELL',quantity=p['qty'],price=quotes[c]['bid'],net_value=str(proceeds),pnl=str(pnl),fee_rate=str(FEE),slippage_rate=str(SLIP)),decision_id,now)
            event(s,'Ace',f'Paper SELL {c}; net P/L ${pnl:.2f}.',now)
    value=equity(s)
    candidates=[]
    for c,q in quotes.items():
        h=s['history'][c]
        if len(h)<12 or c in s['positions']: continue
        momentum=D(h[-1])/D(h[-12])-1
        spread=D(q['ask'])/D(q['bid'])-1
        candidates.append((momentum,c,spread))
    if not candidates:
        event(s,'Sage','Collecting observations or monitoring open positions.',now)
        decision_id=record(s,'decision',dict(tick=s['tick'],outcome='ABSTAIN',reason='no eligible entry candidate'),now=now)
        s['_journal'][-1]['decision_id']=decision_id
    else:
        momentum,c,spread=max(candidates)
        event(s,'Newton',f'{c}: 12-sample momentum {momentum:.2%}; spread {spread:.2%}. No calibrated win probability yet.',now)
        event(s,'Sage','Experimental momentum rule; not a validated statistical edge.',now)
        halted=value<=D(s['day_start'])*D('.98') or value<=D(s['peak'])*D('.90')
        reason=None
        if s['paused']: reason='operator paused entries'
        elif halted: reason='loss or drawdown threshold'
        elif len(quotes)!=len(COINS): reason='incomplete feed'
        elif len(s['positions'])>=3: reason='position limit'
        elif momentum<D('.008') or spread>D('.003'): reason='signal or spread filter'
        budget=min(value*D('.10'),D(s['cash']))
        if budget<D('5'): reason='virtual order below $5'
        decision_id=record(s,'decision',dict(tick=s['tick'],coin=c,outcome='ABSTAIN' if reason else 'BUY',reason=reason or 'entry rule passed',momentum=str(momentum),spread=str(spread),equity=str(value)),now=now)
        s['_journal'][-1]['decision_id']=decision_id
        if reason: event(s,'Guardian',f'No entry: {reason}.',now)
        else:
            ask=D(quotes[c]['ask']); qty=budget/(ask*(1+SLIP)*(1+FEE))
            order_id=record(s,'order',dict(tick=s['tick'],coin=c,side='BUY',notional=str(budget),order_type='simulated market'),decision_id,now)
            s['cash']=str(D(s['cash'])-budget); s['positions'][c]=dict(qty=str(qty),cost=str(budget),tick=s['tick'])
            s['trades']=(s['trades']+[dict(time=stamp(now),coin=c,side='BUY',value=str(budget),pnl=None)])[-500:]
            record(s,'fill',dict(tick=s['tick'],order_id=order_id,coin=c,side='BUY',quantity=str(qty),price=str(ask),net_value=str(budget),pnl=None,fee_rate=str(FEE),slippage_rate=str(SLIP)),decision_id,now)
            event(s,'Guardian',f'Paper entry permitted: ${budget:.2f} exposure; experimental only.',now)
            event(s,'Ace',f'Paper BUY {c}; ${budget:.2f} including assumed costs.',now)
    s['equity']=str(equity(s)); s['peak']=str(max(D(s['peak']),D(s['equity'])))
    event(s,'Architect','Ledger marked at estimated liquidation value; stale positions are flagged in UI.',now)
    event(s,'Penny',f'Virtual equity ${D(s["equity"]):.2f}; cash ${D(s["cash"]):.2f}.',now)
    s['curve']=(s['curve']+[dict(time=stamp(now),value=s['equity'])])[-720:]
    record(s,'equity',dict(tick=s['tick'],equity=s['equity'],cash=s['cash'],positions=len(s['positions'])),now=now)
