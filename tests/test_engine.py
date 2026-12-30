import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from engine import initial,step,COINS,quote,stamp,equity,trend_signal,update_bar,merge_bars,hour_key,needs_history,BAR_KEEP,SMA_HOURS
from redteam import rising_bars

NOW=datetime(2027,1,1,6,0,30,tzinfo=timezone.utc)
def quotes(price,at=NOW):
    return {c:dict(bid=str(price),ask=str(D(price)*D('1.0001')),bid_size='100',ask_size='100',base_increment='0.00000001',quote_increment='0.01',min_notional='1',trading_enabled=True,time=at.isoformat()) for c in COINS}
def falling_bars(now): return rising_bars(now,rate='0.9999')
def ready(now=NOW):
    s=initial(now); s['bars']=rising_bars(now); return s
def entered(now=NOW):
    s=ready(now); step(s,quotes('100',now),now); return s
class EngineTests(unittest.TestCase):
    def test_start(self): self.assertEqual(equity(initial()),D(100))
    def test_outage(self):
        s=initial(); step(s,{}); self.assertEqual(s['cash'],'100'); self.assertIn('unavailable',s['status'])
    def test_reject_invalid(self):
        with self.assertRaises(ValueError): quote(dict(bid='10',ask='9',time=stamp()))
    def test_without_history_it_collects_and_never_trades(self):
        s=initial(NOW); step(s,quotes('100'),NOW)
        self.assertFalse(s['positions'])
        self.assertEqual(s['_journal'][0]['payload']['reason'],'collecting price history')
        self.assertIn('top of the hour',s['agents']['Sage']['message'])
    def test_daily_signal_buys_top_three_at_guardian_size(self):
        s=entered()
        self.assertEqual(sorted(s['positions']),['BTC-USD','ETH-USD','SOL-USD'])
        for p in s['positions'].values(): self.assertLessEqual(D(p['cost']),D('10'))
        self.assertGreater(D(s['cash']),D('69.9')); self.assertLess(equity(s),D(100))
    def test_ranks_by_28_day_return(self):
        s=ready(); s['bars']['AVAX-USD']=rising_bars(NOW,rate='1.0002')['AVAX-USD']
        step(s,quotes('100'),NOW); self.assertIn('AVAX-USD',s['positions'])
    def test_holding_that_still_qualifies_is_kept_when_another_coin_ranks_higher(self):
        s=entered(); tomorrow=NOW+timedelta(days=1)
        s['bars']=rising_bars(tomorrow); s['bars']['AVAX-USD']=rising_bars(tomorrow,rate='1.0002')['AVAX-USD']
        step(s,quotes('100',tomorrow),tomorrow)
        self.assertEqual(sorted(s['positions']),['BTC-USD','ETH-USD','SOL-USD'])
        self.assertFalse(any(t['side']=='SELL' for t in s['trades']))
    def test_history_arriving_later_in_the_day_is_used_within_the_hour(self):
        s=initial(NOW); step(s,quotes('100'),NOW); self.assertFalse(s['positions'])
        s['bars']=rising_bars(NOW)
        same_hour=NOW+timedelta(minutes=10); step(s,quotes('100',same_hour),same_hour); self.assertFalse(s['positions'])
        next_hour=NOW+timedelta(hours=1); s['bars']=rising_bars(next_hour)
        step(s,quotes('100',next_hour),next_hour); self.assertEqual(len(s['positions']),3)
    def test_no_coin_qualifies_holds_cash(self):
        s=initial(NOW); s['bars']=falling_bars(NOW); step(s,quotes('100'),NOW)
        self.assertFalse(s['positions']); self.assertEqual(s['targets'],[])
        self.assertEqual(s['_journal'][0]['payload']['reason'],'no coin passes the trend rule; holding cash')
    def test_signal_is_checked_once_per_utc_day(self):
        s=entered(); held=sorted(s['positions'])
        later=NOW+timedelta(hours=1); s['bars']=falling_bars(later)
        step(s,quotes('100',later),later); self.assertEqual(sorted(s['positions']),held)
        tomorrow=NOW+timedelta(days=1); s['bars']=falling_bars(tomorrow)
        s['_journal'].clear(); step(s,quotes('100',tomorrow),tomorrow)
        self.assertFalse(s['positions'])
        sells=[r['payload'] for r in s['_journal'] if r['kind']=='decision' and r['payload']['outcome']=='SELL']
        self.assertEqual({p['reason'] for p in sells},{'trend exit'})
    def test_holding_after_fees_does_not_churn(self):
        s=entered(); held=dict(s['positions'])
        for minutes in range(1,30):
            t=NOW+timedelta(minutes=minutes); step(s,quotes('100',t),t)
        self.assertEqual(s['positions'],held)
    def test_emergency_stop_exits_on_any_tick_and_blocks_same_day_reentry(self):
        s=entered(); later=NOW+timedelta(minutes=5)
        step(s,quotes('84',later),later)
        self.assertFalse(s['positions'])
        self.assertTrue(all(t['side']=='SELL' for t in s['trades'][-3:]))
        step(s,quotes('84',later+timedelta(minutes=1)),later+timedelta(minutes=1)); self.assertFalse(s['positions'])
    def test_drawdown_halt_latches_until_owner_resumes(self):
        s=ready(); s['peak']='120'; step(s,quotes('100'),NOW)
        self.assertFalse(s['positions']); self.assertTrue(s['paused']); self.assertIn('drawdown',s['risk_review'])
        self.assertIn('owner reviews',s['agents']['Guardian']['message']+' '.join(e['message'] for e in s['events']))
    def test_daily_loss_and_pause_block_entries(self):
        s=ready(); s['day']=NOW.date().isoformat(); s['day_start']='103'; step(s,quotes('100'),NOW); self.assertFalse(s['positions'])
        s=ready(); s['paused']=True; step(s,quotes('100'),NOW); self.assertFalse(s['positions'])
    def test_missing_history_never_forces_a_sale(self):
        s=entered(); held=sorted(s['positions']); tomorrow=NOW+timedelta(days=1); s['bars']={}
        step(s,quotes('100',tomorrow),tomorrow); self.assertEqual(sorted(s['positions']),held)
    def test_dust_remainders_are_written_off_and_free_position_slots(self):
        s=ready()
        for c in ('AVAX-USD','LINK-USD','SOL-USD'): s['positions'][c]=dict(qty='0.00000012',cost='0.00001',tick=0)
        step(s,quotes('100'),NOW)
        writeoffs=[r for r in s['_journal'] if r['kind']=='decision' and r['payload'].get('outcome')=='WRITE_OFF']
        self.assertEqual(sorted(r['payload']['coin'] for r in writeoffs),['AVAX-USD','LINK-USD','SOL-USD'])
        self.assertNotIn('position limit',[r['payload'].get('reason') for r in s['_journal']])
        self.assertEqual(len(s['positions']),3)  # freed slots allowed normal entries the same tick
    def test_thin_book_entry_does_not_open_dust_position(self):
        s=ready(); q=quotes('100')
        for c in q: q[c]['ask_size']='0.00000012'
        step(s,q,NOW); self.assertFalse(s['positions']); self.assertEqual(s['cash'],'100')
    def test_partial_feed_defers_the_daily_check(self):
        s=ready(); step(s,{'BTC-USD':quotes('100')['BTC-USD']},NOW)
        self.assertFalse(s['positions']); self.assertIsNone(s['signal_day'])
        later=NOW+timedelta(minutes=1); step(s,quotes('100',later),later); self.assertEqual(len(s['positions']),3)
    def test_entry_records_linked_decision_order_fill_and_equity(self):
        s=ready(); step(s,quotes('100'),NOW)
        kinds=[record['kind'] for record in s['_journal']]
        self.assertEqual(kinds,['decision','order','fill']*3+['equity'])
        decision,order,fill=s['_journal'][:3]
        self.assertEqual(order['decision_id'],decision['record_id'])
        self.assertEqual(fill['decision_id'],decision['record_id'])
        self.assertEqual(fill['payload']['order_id'],order['record_id'])
        self.assertIn('momentum',decision['payload']); self.assertIn('sma_gap',decision['payload'])
    def test_partial_depth_fill_uses_observed_size(self):
        s=ready(); shallow=quotes('100'); shallow['BTC-USD']['ask_size']='0.02'
        step(s,shallow,NOW)
        self.assertEqual(D(s['positions']['BTC-USD']['qty']),D('0.02'))
        self.assertEqual(s['trades'][0]['status'],'PARTIAL')
    def test_missing_rules_and_stale_quotes_cannot_fill(self):
        s=ready(); missing=quotes('100')
        for market in missing.values(): market.pop('min_notional')
        step(s,missing,NOW)
        self.assertFalse(s['positions'])
        self.assertIn('missing market depth',s['agents']['Guardian']['message'])
        stale=quotes('100',datetime(2020,1,1,tzinfo=timezone.utc))
        step(s,stale,NOW); self.assertIn('unavailable',s['status']); self.assertFalse(s['positions'])
    def test_exit_can_fill_partially_without_erasing_remainder(self):
        s=entered(); coin='BTC-USD'; original=D(s['positions'][coin]['qty'])
        tomorrow=NOW+timedelta(days=1); s['bars']=falling_bars(tomorrow)
        exits=quotes('100',tomorrow); exits[coin]['bid_size']='0.02'
        step(s,exits,tomorrow)
        self.assertEqual(D(s['positions'][coin]['qty']),original-D('0.02'))
        self.assertEqual([t['status'] for t in s['trades'] if t['coin']==coin][-1],'PARTIAL')
class TrendSignalTests(unittest.TestCase):
    def test_signal_needs_ninety_percent_of_fifty_days(self):
        bars=rising_bars(NOW)['BTC-USD']
        self.assertTrue(trend_signal(bars,NOW)['qualifies'])
        self.assertEqual(trend_signal(bars[-int(SMA_HOURS*0.8):],NOW)['reason'],'insufficient history')
        self.assertEqual(trend_signal(bars[:-100],NOW)['reason'],'insufficient history')  # stale: window no longer covered
    def test_signal_reports_which_condition_failed(self):
        bars=rising_bars(NOW)['BTC-USD']; bars[-1][1]='90'
        self.assertEqual(trend_signal(bars,NOW)['reason'],'28-day return not positive')
    def test_needs_history_for_new_company_or_long_gap_only(self):
        self.assertTrue(needs_history(initial(NOW),NOW))
        s=ready(); self.assertFalse(needs_history(s,NOW))
        s['bars']['SOL-USD']=s['bars']['SOL-USD'][:-200]; self.assertTrue(needs_history(s,NOW))
    def test_bars_keep_last_mid_per_hour_and_cap_length(self):
        s=initial(NOW)
        update_bar(s,'BTC-USD',D(1),NOW); update_bar(s,'BTC-USD',D(2),NOW+timedelta(minutes=10))
        update_bar(s,'BTC-USD',D(3),NOW+timedelta(hours=1))
        self.assertEqual([v for _,v in s['bars']['BTC-USD']],['2','3'])
        self.assertEqual(s['bars']['BTC-USD'][0][0],hour_key(NOW))
        for h in range(BAR_KEEP+10): update_bar(s,'ETH-USD',D(1),NOW+timedelta(hours=h))
        self.assertEqual(len(s['bars']['ETH-USD']),BAR_KEEP)
    def test_seeded_candles_fill_gaps_but_never_overwrite_live_bars(self):
        s=initial(NOW); update_bar(s,'BTC-USD',D(5),NOW)
        earlier=(NOW-timedelta(hours=1)).replace(minute=0,second=0,microsecond=0).isoformat()
        merge_bars(s,'BTC-USD',[(earlier,'4'),(hour_key(NOW),'999')])
        self.assertEqual(s['bars']['BTC-USD'],[[earlier,'4'],[hour_key(NOW),'5']])
if __name__=='__main__': unittest.main()
