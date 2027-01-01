"""Paper-only engine. No credentials, no exchange order methods."""
from decimal import Decimal as D
from datetime import datetime, timezone
from execution import DEFAULT_CONFIG, below_sell_minimum, buy_fill, sell_fill
from datetime import timedelta
from guardian import DEFAULT_LIMITS, entry_check, quote_problem

COINS = ('BTC-USD','ETH-USD','SOL-USD','LINK-USD','AVAX-USD')
ROLES = {'Scout':'Market intelligence','Oracle':'Data reconnaissance','Newton':'Quantitative analysis','Sage':'Strategy','Guardian':'Risk','Ace':'Paper execution','Architect':'Quality assurance','Penny':'Portfolio management','Hex':'Red team'}
def current_time(now=None):
    value=now if now is not None else datetime.now(timezone.utc)
    if value.tzinfo is None: raise ValueError('time must include a timezone')
    return value.astimezone(timezone.utc)
def stamp(now=None): return current_time(now).isoformat()
def initial(now=None):
    return dict(cash='100', equity='100', peak='100', day_start='100', day=stamp(now)[:10], positions={}, quotes={}, history={}, events=[], trades=[], curve=[], agents={}, tick=0, bars={}, targets=[], signal_day=None, entries_today=0, status='warming up', source='Coinbase public REST', paused=False, ledger_seq=0, _journal=[])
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

# A host clock slightly behind the exchange makes fresh quotes look a few seconds in the future.
CLOCK_SKEW_SECONDS=5
PRICE_FLOOR,PRICE_CEILING=D('1e-12'),D('1e12')
def quote(raw, now=None):
    bid,ask=D(str(raw['bid'])),D(str(raw['ask']))
    if not bid.is_finite() or not ask.is_finite() or not (0<bid<=ask): raise ValueError('invalid quote')
    # Absurd magnitudes are finite but overflow later Decimal arithmetic and would abort the whole cycle.
    if not (PRICE_FLOOR<=bid and ask<=PRICE_CEILING): raise ValueError('quote outside plausible range')
    # last trade time is an additional conservative freshness proxy
    t=datetime.fromisoformat(raw['time'].replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('quote time must include a timezone')
    age=(current_time(now)-t.astimezone(timezone.utc)).total_seconds()
    if not -CLOCK_SKEW_SECONDS<=age<=120: raise ValueError('stale ticker')
    result={'bid':str(bid),'ask':str(ask),'time':raw['time']}
    for name in ('bid_size','ask_size','base_increment','quote_increment','min_notional'):
        if name in raw:
            value=D(str(raw[name]))
            if not value.is_finite() or not PRICE_FLOOR<=value<=PRICE_CEILING: raise ValueError(f'invalid {name}')
            result[name]=str(value)
    if 'trading_enabled' in raw:
        if not isinstance(raw['trading_enabled'],bool): raise ValueError('trading_enabled must be boolean')
        result['trading_enabled']=raw['trading_enabled']
    return result

def sell_value(q, bid, config=DEFAULT_CONFIG): return q*bid*(1-config.slippage_rate)*(1-config.fee_rate)
def equity(s, config=DEFAULT_CONFIG):
    return D(s['cash'])+sum((sell_value(D(p['qty']),D(s['quotes'][c]['bid']),config) for c,p in s['positions'].items()), D(0))
def dust(position,market,config=DEFAULT_CONFIG):
    """True when the whole position can never be sold: below the product minimum at sell_fill's own price (after slippage and rounding)."""
    try: return below_sell_minimum(market,position['qty'],config)
    except (KeyError,TypeError,ArithmeticError): return False

# Main-wallet strategy: slow trend rule chosen by the owner on 2026-12-30 (docs/decisions/0006-slow-trend-rule.md).
# Hold up to 3 coins whose 28-day return is positive and whose price is above its 50-day average.
# Signals are checked once per UTC day on hourly closes; this trades a few times a month, not many times a day.
LOOKBACK_HOURS=28*24
SMA_HOURS=50*24
BAR_KEEP=SMA_HOURS+48
MIN_COVERAGE=D('0.9')          # share of the 50-day window that must have real hourly bars
EMERGENCY_STOP=D('-0.15')      # net liquidation return that forces an exit on any tick
def hour_key(now): return current_time(now).replace(minute=0,second=0,microsecond=0).isoformat()
def update_bar(s, coin, mid, now):
    """The latest observed mid in each UTC hour becomes that hour's close."""
    bars=s.setdefault('bars',{}).setdefault(coin,[]); key=hour_key(now)
    if bars and bars[-1][0]==key: bars[-1][1]=str(mid)
    elif not bars or bars[-1][0]<key: bars.append([key,str(mid)])
    del bars[:-BAR_KEEP]
def merge_bars(s, coin, seeded):
    """Add real public candle closes for hours not already observed live. Never invents missing hours."""
    bars=dict((k,v) for k,v in s.setdefault('bars',{}).get(coin,[]))
    for key,close in seeded: bars.setdefault(key,close)
    s['bars'][coin]=[[k,bars[k]] for k in sorted(bars)][-BAR_KEEP:]
def needs_history(s, now):
    """True when any product has under 90% of its 50-day window (new company, long outage or first start)."""
    start=(current_time(now).replace(minute=0,second=0,microsecond=0)-timedelta(hours=SMA_HOURS-1)).isoformat()
    return any(sum(1 for k,_ in s.get('bars',{}).get(c,[]) if k>=start)<SMA_HOURS*MIN_COVERAGE for c in COINS)
def trend_signal(bars, now):
    """28-day return and gap to the 50-day average from hourly closes, or why it cannot be computed."""
    end=current_time(now).replace(minute=0,second=0,microsecond=0)
    start=end-timedelta(hours=SMA_HOURS-1)
    window=[(datetime.fromisoformat(k),D(v)) for k,v in bars if datetime.fromisoformat(k)>=start]
    if not window or len(window)<SMA_HOURS*MIN_COVERAGE or window[0][0]>start+timedelta(hours=24) or window[-1][0]<end-timedelta(hours=3):
        return dict(qualifies=False,reason='insufficient history',bars=len(window))
    past_time=end-timedelta(hours=LOOKBACK_HOURS)
    past=[v for t,v in window if past_time-timedelta(hours=3)<=t<=past_time]
    if not past: return dict(qualifies=False,reason='insufficient history',bars=len(window))
    last=window[-1][1]; sma=sum((v for _,v in window),D(0))/len(window)
    momentum=last/past[-1]-1; gap=last/sma-1
    reason='trend rule passed' if momentum>0 and gap>0 else ('28-day return not positive' if momentum<=0 else 'below 50-day average')
    return dict(qualifies=momentum>0 and gap>0,reason=reason,momentum=momentum,sma_gap=gap,bars=len(window))

def _decide(s, payload, now):
    decision_id=record(s,'decision',dict(tick=s['tick'],**payload),now=now)
    s['_journal'][-1]['decision_id']=decision_id
    return decision_id

def _sell(s, c, q, reason, ret, now, config):
    p=s['positions'][c]
    fill=sell_fill(q,D(p['qty']),config)
    if not fill['filled']:
        _decide(s,dict(coin=c,outcome='ABSTAIN',reason=fill['reason'],intended='SELL'),now)
        event(s,'Guardian',f'Paper exit not filled for {c}: {fill["reason"]}.',now); return
    decision_id=_decide(s,dict(coin=c,outcome='SELL',reason=reason,net_return=str(ret)),now)
    order_id=record(s,'order',dict(tick=s['tick'],coin=c,side='SELL',quantity=p['qty'],order_type='simulated market'),decision_id,now)
    allocated_cost=D(p['cost'])*fill['quantity']/D(p['qty'])
    pnl=fill['cash_change']-allocated_cost
    remaining_qty=D(p['qty'])-fill['quantity']; remaining_cost=D(p['cost'])-allocated_cost
    s['cash']=str(D(s['cash'])+fill['cash_change'])
    if remaining_qty>0: s['positions'][c]=dict(qty=str(remaining_qty),cost=str(remaining_cost),tick=p['tick'])
    else: del s['positions'][c]
    s['trades']=(s['trades']+[dict(time=stamp(now),coin=c,side='SELL',status=fill['status'],qty=str(fill['quantity']),value=str(fill['cash_change']),pnl=str(pnl))])[-500:]
    record(s,'fill',dict(tick=s['tick'],order_id=order_id,coin=c,side='SELL',status=fill['status'],requested_quantity=str(fill['requested_quantity']),quantity=str(fill['quantity']),price=str(fill['price']),gross=str(fill['gross']),fee=str(fill['fee']),net_value=str(fill['cash_change']),pnl=str(pnl),fee_rate=str(config.fee_rate),slippage_rate=str(config.slippage_rate),depth_available=str(fill['depth_available'])),decision_id,now)
    event(s,'Ace',f'Paper {fill["status"]} SELL {c} ({reason}); net P/L ${pnl:.2f}.',now)

def _begin(s, quotes, now, config):
    """Shared start of step() and mark(): count the cycle and keep only fresh, usable quotes."""
    s['tick']+=1
    for key,default in (('bars',{}),('targets',[]),('signal_day',None),('entries_today',0)): s.setdefault(key,default)
    fresh={}
    for coin,market in quotes.items():
        # Unusable quotes are treated as missing (defence in depth; the feed parsers reject them first).
        if quote_problem(market): continue
        try: observed=datetime.fromisoformat(str(market['time']).replace('Z','+00:00'))
        except (KeyError,ValueError): continue
        if observed.tzinfo is not None and -CLOCK_SKEW_SECONDS<=D(str((now-observed.astimezone(timezone.utc)).total_seconds()))<=D(config.max_quote_age_seconds): fresh[coin]=market
    s['execution_assumptions']=dict(fee_rate=str(config.fee_rate),slippage_rate=str(config.slippage_rate),max_quote_age_seconds=config.max_quote_age_seconds)
    return fresh
def _observe(s, quotes, now, config, limits):
    """Shared valuation bookkeeping: record fresh quotes and bars, then day roll-over, peak and the drawdown latch."""
    for c,q in quotes.items():
        s['quotes'][c]=q
        mid=(D(q['bid'])+D(q['ask']))/2
        h=s['history'].setdefault(c,[]); h.append(str(mid)); del h[:-30]
        update_bar(s,c,mid,now)
    value=equity(s,config)
    if s['day']!=stamp(now)[:10]: s['day']=stamp(now)[:10]; s['day_start']=str(value); s['entries_today']=0
    s['peak']=str(max(D(s['peak']),value))
    # Drawdown halt latches: entries stay paused until the owner reviews and resumes (resume resets the peak).
    if value<=D(s['peak'])*(1-limits.drawdown_halt) and not s.get('risk_review'):
        s['risk_review']=f'drawdown {1-value/D(s["peak"]):.1%} from peak ${D(s["peak"]):.2f}'; s['paused']=True
        event(s,'Guardian',f'Drawdown halt: {s["risk_review"]}. New entries paused until the owner reviews and resumes; exits continue.',now)
def _close(s, now, config):
    """Shared end of a valued cycle: equity, peak, curve point and the ledger equity mark."""
    s['equity']=str(equity(s,config)); s['peak']=str(max(D(s['peak']),D(s['equity'])))
    s['curve']=(s['curve']+[dict(time=stamp(now),value=s['equity'])])[-720:]
    record(s,'equity',dict(tick=s['tick'],equity=s['equity'],cash=s['cash'],positions=len(s['positions'])),now=now)

def mark(s, quotes, now=None, config=DEFAULT_CONFIG, limits=DEFAULT_LIMITS):
    """Emergency-stop cycle: mark the wallet to market on fresh quotes and place nothing.

    Same quote filter and equity, peak, day and drawdown bookkeeping as step(), but no signal check,
    no exit (not even the -15% emergency exit), no entry and no write-off: a halt means no simulated orders."""
    now=current_time(now)
    quotes=_begin(s,quotes,now,config)
    if not quotes:
        since=s['curve'][-1]['time'] if s.get('curve') else 'start'
        s['status']=f'EMERGENCY STOP — no simulated orders; no fresh quotes, valuation stale since {since}'
        event(s,'Scout','No fresh market data during the emergency stop; equity shown is stale.',now)
        return
    _observe(s,quotes,now,config,limits)
    blocked=[c for c,p in s['positions'].items() if c in quotes and sell_value(D(p['qty']),D(quotes[c]['bid']),config)/D(p['cost'])-1<=EMERGENCY_STOP]
    _close(s,now,config)
    s['status']=f'EMERGENCY STOP — no simulated orders; valuation live ({len(quotes)} of {len(COINS)} fresh quotes)'
    event(s,'Scout',f'Received {len(quotes)} fresh public ticker snapshots; valuation only, trading stopped.',now)
    if blocked:
        s['status']+=f'; emergency exit blocked by the stop for {", ".join(blocked)}'
        event(s,'Guardian',f'{", ".join(blocked)} at or below the {EMERGENCY_STOP:.0%} emergency exit, but the emergency stop blocked all orders; release the stop to let exits run.',now)
    else:
        event(s,'Guardian','Emergency stop engaged: positions marked at live bids; no simulated orders.',now)
    event(s,'Penny',f'Virtual equity ${D(s["equity"]):.2f} (live mark, trading stopped); cash ${D(s["cash"]):.2f}.',now)

def step(s, quotes, now=None, config=DEFAULT_CONFIG, limits=DEFAULT_LIMITS):
    now=current_time(now)
    quotes=_begin(s,quotes,now,config)
    if not quotes:
        s['status']='feed unavailable — no new fills'; event(s,'Scout','No fresh market data. Trading suspended.',now)
        _decide(s,dict(outcome='ABSTAIN',reason='feed unavailable'),now)
        return
    s['status']='partial feed' if len(quotes)<len(COINS) else 'market data received'
    event(s,'Scout',f'Received {len(quotes)} fresh public ticker snapshots.',now)
    event(s,'Oracle',f'{len(COINS)-len(quotes)} products unavailable; missing quotes cannot be traded.',now)
    _observe(s,quotes,now,config,limits)
    # A remainder worth less than the product minimum can never be sold; write it off so it stops holding a slot.
    for c,p in list(s['positions'].items()):
        if c in quotes and dust(p,quotes[c],config):
            _decide(s,dict(coin=c,outcome='WRITE_OFF',reason='unsellable remainder below product minimum',quantity=p['qty'],written_off_cost=p['cost']),now)
            del s['positions'][c]
            if c in s['targets']: s['targets'].remove(c)
            event(s,'Guardian',f'Wrote off unsellable {c} remainder (cost ${D(p["cost"]):.4f}).',now)
    # Daily signal check, only on a complete feed so every coin is judged on the same hour.
    # If history was missing (new company, seeding not finished), retry hourly rather than waiting a day.
    retry=s.get('signal_incomplete') and s.get('signal_hour')!=hour_key(now)
    if (s['signal_day']!=s['day'] or retry) and len(quotes)==len(COINS):
        signals={c:trend_signal(s['bars'].get(c,[]),now) for c in COINS}
        s['signal_day']=s['day']; s['signal_hour']=hour_key(now)
        s['signal_incomplete']=any(sig['reason']=='insufficient history' for sig in signals.values())
        s['signals']={c:{k:(str(v) if isinstance(v,D) else v) for k,v in sig.items()} for c,sig in signals.items()}
        ranked=sorted((c for c in COINS if signals[c]['qualifies']),key=lambda c:signals[c]['momentum'],reverse=True)
        # Keep holdings that still pass (no churn just because another coin ranks higher); fill free slots by rank.
        keep=[c for c in s['positions'] if signals[c]['qualifies'] or signals[c]['reason']=='insufficient history']  # never sell on missing history
        s['targets']=keep+[c for c in ranked if c not in keep][:max(0,limits.max_positions-len(keep))]
        for c in COINS:
            sig=signals[c]
            if 'momentum' in sig:
                event(s,'Newton',f'{c}: 28-day return {sig["momentum"]:.2%}, {sig["sma_gap"]:+.2%} vs 50-day average ({sig["reason"]}).',now)
        event(s,'Sage',f'Daily trend check: targets {", ".join(s["targets"]) or "none (hold cash)"}. Experimental rule; not a validated edge.',now)
    # Exits: emergency stop on any tick, and coins that left today's targets.
    for c,p in list(s['positions'].items()):
        if c not in quotes: continue  # never sell on a cached quote
        ret=sell_value(D(p['qty']),D(quotes[c]['bid']),config)/D(p['cost'])-1
        if ret<=EMERGENCY_STOP:
            if c in s['targets']: s['targets'].remove(c)  # no re-entry until the next daily check
            _sell(s,c,quotes[c],'emergency stop',ret,now,config)
        elif c not in s['targets']:
            _sell(s,c,quotes[c],'trend exit',ret,now,config)
    # Entries: today's targets not yet held, each through Guardian's deterministic gate.
    value=equity(s,config)
    wanted=[c for c in s['targets'] if c not in s['positions']]
    if not wanted:
        if s['signal_day']!=s['day']: reason='daily check waiting for a complete feed'
        elif s['targets']: reason='trend targets held'
        else: reason='collecting price history' if any(v.get('reason')=='insufficient history' for v in s.get('signals',{}).values()) else 'no coin passes the trend rule; holding cash'
        when='at the top of the hour' if s.get('signal_incomplete') else 'after 00:00 UTC'
        event(s,'Sage',f'{reason[0].upper()+reason[1:]}. Next signal check {when}.',now)
        _decide(s,dict(outcome='ABSTAIN',reason=reason),now)
    for c in wanted:
        sig=s.get('signals',{}).get(c,{})
        payload=dict(coin=c,momentum=sig.get('momentum','0'),sma_gap=sig.get('sma_gap','0'),signal='28-day return and 50-day average')
        if c not in quotes:
            reason='incomplete feed'; spread=D(0)
        else:
            spread=D(quotes[c]['ask'])/D(quotes[c]['bid'])-1
            budget,reason=entry_check(value,D(s['cash']),D(s['peak']),D(s['day_start']),len(s['positions']),s['entries_today'],quotes[c],len(quotes)==len(COINS),s['paused'],limits,risk_review=s.get('risk_review'))
        fill=None
        if not reason:
            fill=buy_fill(quotes[c],budget,config)
            if not fill['filled']: reason=fill['reason']
        decision_id=_decide(s,dict(payload,outcome='ABSTAIN' if reason else 'BUY',reason=reason or 'trend rule passed',spread=str(spread),equity=str(value)),now)
        if reason: event(s,'Guardian',f'No entry for {c}: {reason}.',now); continue
        order_id=record(s,'order',dict(tick=s['tick'],coin=c,side='BUY',notional=str(budget),order_type='simulated market'),decision_id,now)
        cost=-fill['cash_change']; s['cash']=str(D(s['cash'])-cost); s['positions'][c]=dict(qty=str(fill['quantity']),cost=str(cost),tick=s['tick'])
        s['entries_today']+=1
        s['trades']=(s['trades']+[dict(time=stamp(now),coin=c,side='BUY',status=fill['status'],qty=str(fill['quantity']),value=str(cost),pnl=None)])[-500:]
        record(s,'fill',dict(tick=s['tick'],order_id=order_id,coin=c,side='BUY',status=fill['status'],requested_quantity=str(fill['requested_quantity']),quantity=str(fill['quantity']),price=str(fill['price']),gross=str(fill['gross']),fee=str(fill['fee']),net_value=str(cost),pnl=None,fee_rate=str(config.fee_rate),slippage_rate=str(config.slippage_rate),depth_available=str(fill['depth_available'])),decision_id,now)
        event(s,'Guardian',f'Paper entry permitted for {c}: ${cost:.2f} filled; experimental only.',now)
        event(s,'Ace',f'Paper {fill["status"]} BUY {c}; ${cost:.2f} including modeled costs.',now)
        value=equity(s,config)
    _close(s,now,config)
    event(s,'Architect','Ledger marked at estimated liquidation value; stale positions are flagged in UI.',now)
    event(s,'Penny',f'Virtual equity ${D(s["equity"]):.2f}; cash ${D(s["cash"]):.2f}.',now)
