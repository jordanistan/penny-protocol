"""Paper-only engine. No credentials, no exchange order methods."""
from decimal import Decimal as D
from datetime import datetime, timezone
from execution import DEFAULT_CONFIG, buy_fill, sell_fill
from guardian import quote_problem

COINS = ('BTC-USD','ETH-USD','SOL-USD','LINK-USD','AVAX-USD')
ROLES = {'Scout':'Market intelligence','Oracle':'Data reconnaissance','Newton':'Quantitative analysis','Sage':'Strategy','Guardian':'Risk','Ace':'Paper execution','Architect':'Quality assurance','Penny':'Portfolio management','Hex':'Red team'}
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
    result={'bid':str(bid),'ask':str(ask),'time':raw['time']}
    for name in ('bid_size','ask_size','base_increment','quote_increment','min_notional'):
        if name in raw:
            value=D(str(raw[name]))
            if not value.is_finite() or value<=0: raise ValueError(f'invalid {name}')
            result[name]=str(value)
    if 'trading_enabled' in raw:
        if not isinstance(raw['trading_enabled'],bool): raise ValueError('trading_enabled must be boolean')
        result['trading_enabled']=raw['trading_enabled']
    return result

def sell_value(q, bid, config=DEFAULT_CONFIG): return q*bid*(1-config.slippage_rate)*(1-config.fee_rate)
def equity(s, config=DEFAULT_CONFIG):
    return D(s['cash'])+sum((sell_value(D(p['qty']),D(s['quotes'][c]['bid']),config) for c,p in s['positions'].items()), D(0))
def dust(position,market):
    """True when the whole position at the observed bid is below the public minimum order value."""
    try: minimum=D(str(market['min_notional']))
    except (KeyError,ArithmeticError): return False
    return minimum>0 and D(position['qty'])*D(market['bid'])<minimum

def step(s, quotes, now=None, config=DEFAULT_CONFIG):
    now=current_time(now)
    s['tick']+=1
    fresh={}
    for coin,market in quotes.items():
        # Unusable quotes are treated as missing (defence in depth; the feed parsers reject them first).
        if quote_problem(market): continue
        try: observed=datetime.fromisoformat(str(market['time']).replace('Z','+00:00'))
        except (KeyError,ValueError): continue
        if observed.tzinfo is not None and D(0)<=D(str((now-observed.astimezone(timezone.utc)).total_seconds()))<=D(config.max_quote_age_seconds): fresh[coin]=market
    quotes=fresh
    s['execution_assumptions']=dict(fee_rate=str(config.fee_rate),slippage_rate=str(config.slippage_rate),max_quote_age_seconds=config.max_quote_age_seconds)
    if not quotes:
        s['status']='feed unavailable — no new fills'; event(s,'Scout','No fresh market data. Trading suspended.',now)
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
    value=equity(s,config)
    if s['day']!=stamp(now)[:10]: s['day']=stamp(now)[:10]; s['day_start']=str(value)
    s['peak']=str(max(D(s['peak']),value))
    # Exit logic before entries; never sell on a cached quote.
    for c,p in list(s['positions'].items()):
        if c not in quotes: continue
        if dust(p,quotes[c]):
            # A remainder worth less than the product minimum can never be sold; write it off so it stops holding a slot.
            decision_id=record(s,'decision',dict(tick=s['tick'],coin=c,outcome='WRITE_OFF',reason='unsellable remainder below product minimum',quantity=p['qty'],written_off_cost=p['cost']),now=now)
            s['_journal'][-1]['decision_id']=decision_id
            del s['positions'][c]
            event(s,'Guardian',f'Wrote off unsellable {c} remainder (cost ${D(p["cost"]):.4f}).',now)
            continue
        estimated=sell_value(D(p['qty']),D(quotes[c]['bid']),config); estimated_pnl=estimated-D(p['cost']); ret=estimated_pnl/D(p['cost'])
        if ret>=D('.03') or ret<=D('-.025') or s['tick']-p['tick']>=60:
            fill=sell_fill(quotes[c],D(p['qty']),config)
            if not fill['filled']:
                decision_id=record(s,'decision',dict(tick=s['tick'],coin=c,outcome='ABSTAIN',reason=fill['reason'],intended='SELL'),now=now)
                s['_journal'][-1]['decision_id']=decision_id
                event(s,'Guardian',f'Paper exit not filled for {c}: {fill["reason"]}.',now)
                continue
            decision_id=record(s,'decision',dict(tick=s['tick'],coin=c,outcome='SELL',reason='exit rule',net_return=str(ret)),now=now)
            s['_journal'][-1]['decision_id']=decision_id
            order_id=record(s,'order',dict(tick=s['tick'],coin=c,side='SELL',quantity=p['qty'],order_type='simulated market'),decision_id,now)
            allocated_cost=D(p['cost'])*fill['quantity']/D(p['qty'])
            pnl=fill['cash_change']-allocated_cost
            remaining_qty=D(p['qty'])-fill['quantity']; remaining_cost=D(p['cost'])-allocated_cost
            s['cash']=str(D(s['cash'])+fill['cash_change'])
            if remaining_qty>0: s['positions'][c]=dict(qty=str(remaining_qty),cost=str(remaining_cost),tick=p['tick'])
            else: del s['positions'][c]
            s['trades']=(s['trades']+[dict(time=stamp(now),coin=c,side='SELL',status=fill['status'],qty=str(fill['quantity']),value=str(fill['cash_change']),pnl=str(pnl))])[-500:]
            record(s,'fill',dict(tick=s['tick'],order_id=order_id,coin=c,side='SELL',status=fill['status'],requested_quantity=str(fill['requested_quantity']),quantity=str(fill['quantity']),price=str(fill['price']),gross=str(fill['gross']),fee=str(fill['fee']),net_value=str(fill['cash_change']),pnl=str(pnl),fee_rate=str(config.fee_rate),slippage_rate=str(config.slippage_rate),depth_available=str(fill['depth_available'])),decision_id,now)
            event(s,'Ace',f'Paper {fill["status"]} SELL {c}; net P/L ${pnl:.2f}.',now)
    value=equity(s,config)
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
        fill=None if reason else buy_fill(quotes[c],budget,config)
        if fill is not None and not fill['filled']: reason=fill['reason']
        decision_id=record(s,'decision',dict(tick=s['tick'],coin=c,outcome='ABSTAIN' if reason else 'BUY',reason=reason or 'entry rule passed',momentum=str(momentum),spread=str(spread),equity=str(value)),now=now)
        s['_journal'][-1]['decision_id']=decision_id
        if reason: event(s,'Guardian',f'No entry: {reason}.',now)
        else:
            order_id=record(s,'order',dict(tick=s['tick'],coin=c,side='BUY',notional=str(budget),order_type='simulated market'),decision_id,now)
            cost=-fill['cash_change']; s['cash']=str(D(s['cash'])-cost); s['positions'][c]=dict(qty=str(fill['quantity']),cost=str(cost),tick=s['tick'])
            s['trades']=(s['trades']+[dict(time=stamp(now),coin=c,side='BUY',status=fill['status'],qty=str(fill['quantity']),value=str(cost),pnl=None)])[-500:]
            record(s,'fill',dict(tick=s['tick'],order_id=order_id,coin=c,side='BUY',status=fill['status'],requested_quantity=str(fill['requested_quantity']),quantity=str(fill['quantity']),price=str(fill['price']),gross=str(fill['gross']),fee=str(fill['fee']),net_value=str(cost),pnl=None,fee_rate=str(config.fee_rate),slippage_rate=str(config.slippage_rate),depth_available=str(fill['depth_available'])),decision_id,now)
            event(s,'Guardian',f'Paper entry permitted: ${cost:.2f} filled; experimental only.',now)
            event(s,'Ace',f'Paper {fill["status"]} BUY {c}; ${cost:.2f} including modeled costs.',now)
    s['equity']=str(equity(s,config)); s['peak']=str(max(D(s['peak']),D(s['equity'])))
    event(s,'Architect','Ledger marked at estimated liquidation value; stale positions are flagged in UI.',now)
    event(s,'Penny',f'Virtual equity ${D(s["equity"]):.2f}; cash ${D(s["cash"]):.2f}.',now)
    s['curve']=(s['curve']+[dict(time=stamp(now),value=s['equity'])])[-720:]
    record(s,'equity',dict(tick=s['tick'],equity=s['equity'],cash=s['cash'],positions=len(s['positions'])),now=now)
