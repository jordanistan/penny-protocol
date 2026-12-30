import unittest
from decimal import Decimal as D
from engine import initial,step,COINS,quote,stamp,equity

def quotes(price):
    return {c:dict(bid=str(price),ask=str(D(price)*D('1.0001')),bid_size='100',ask_size='100',base_increment='0.00000001',quote_increment='0.01',min_notional='1',trading_enabled=True,time=stamp()) for c in COINS}
class EngineTests(unittest.TestCase):
    def test_start(self): self.assertEqual(equity(initial()),D(100))
    def test_outage(self):
        s=initial(); step(s,{}); self.assertEqual(s['cash'],'100'); self.assertIn('unavailable',s['status'])
    def test_reject_invalid(self):
        with self.assertRaises(ValueError): quote(dict(bid='10',ask='9',time=stamp()))
    def test_entry_exit_and_costs(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        step(s,quotes('101')); self.assertEqual(len(s['positions']),1); self.assertGreaterEqual(D(s['cash']),D(90)); self.assertLess(D(s['cash']),D('90.01')); self.assertLess(equity(s),D(100))
        s['paused']=True; step(s,quotes('106')); self.assertEqual(len(s['positions']),0); self.assertGreater(D(s['cash']),D(100))
    def test_no_immediate_exit_from_assumed_fees(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        step(s,quotes('101')); c=next(iter(s['positions']))
        s['paused']=True; step(s,quotes('101')); self.assertIn(c,s['positions'])
    def test_drawdown_gate(self):
        s=initial();s['peak']='120'
        for _ in range(11): step(s,quotes('100'))
        step(s,quotes('105')); self.assertFalse(s['positions'])
    def test_pause(self):
        s=initial();s['paused']=True
        for _ in range(11): step(s,quotes('100'))
        step(s,quotes('105'));self.assertFalse(s['positions'])
    def test_dust_remainders_are_written_off_and_free_position_slots(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        for c in ('AVAX-USD','ETH-USD','SOL-USD'): s['positions'][c]=dict(qty='0.00000012',cost='0.00001',tick=s['tick'])
        s['_journal'].clear()
        step(s,quotes('101'))
        writeoffs=[r for r in s['_journal'] if r['kind']=='decision' and r['payload'].get('outcome')=='WRITE_OFF']
        self.assertEqual(sorted(r['payload']['coin'] for r in writeoffs),['AVAX-USD','ETH-USD','SOL-USD'])
        self.assertEqual(len(s['positions']),1)  # the freed slot allowed a normal entry
        self.assertNotIn('position limit',[r['payload'].get('reason') for r in s['_journal']])
    def test_thin_book_entry_does_not_open_dust_position(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        q=quotes('101')
        for c in q: q[c]['ask_size']='0.00000012'
        step(s,q); self.assertFalse(s['positions']); self.assertEqual(s['cash'],'100')
    def test_partial_feed_no_entry(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        step(s,{'BTC-USD':quotes('105')['BTC-USD']}); self.assertFalse(s['positions'])
    def test_entry_records_linked_decision_order_fill_and_equity(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        s['_journal'].clear()
        step(s,quotes('101'))
        kinds=[record['kind'] for record in s['_journal']]
        self.assertEqual(kinds,['decision','order','fill','equity'])
        decision,order,fill,_=s['_journal']
        self.assertEqual(order['decision_id'],decision['record_id'])
        self.assertEqual(fill['decision_id'],decision['record_id'])
        self.assertEqual(fill['payload']['order_id'],order['record_id'])
    def test_partial_depth_fill_uses_observed_size(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        shallow=quotes('100')
        shallow['BTC-USD']['bid']='101'; shallow['BTC-USD']['ask']='101.0101'; shallow['BTC-USD']['ask_size']='0.02'
        step(s,shallow)
        position=s['positions']['BTC-USD']
        self.assertEqual(D(position['qty']),D('0.02'))
        self.assertEqual(s['trades'][-1]['status'],'PARTIAL')
    def test_missing_rules_and_stale_quotes_cannot_fill(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        missing=quotes('101')
        for market in missing.values(): market.pop('min_notional')
        step(s,missing)
        self.assertFalse(s['positions'])
        self.assertIn('missing market depth',s['agents']['Guardian']['message'])
        stale=quotes('101')
        for market in stale.values(): market['time']='2020-01-01T00:00:00+00:00'
        step(s,stale)
        self.assertIn('unavailable',s['status'])
        self.assertFalse(s['positions'])
    def test_exit_can_fill_partially_without_erasing_remainder(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        step(s,quotes('101'))
        coin=next(iter(s['positions']))
        original=D(s['positions'][coin]['qty'])
        exits=quotes('106'); exits[coin]['bid_size']='0.02'; s['paused']=True
        step(s,exits)
        self.assertIn(coin,s['positions'])
        self.assertEqual(D(s['positions'][coin]['qty']),original-D('0.02'))
        self.assertEqual(s['trades'][-1]['side'],'SELL')
        self.assertEqual(s['trades'][-1]['status'],'PARTIAL')
if __name__=='__main__': unittest.main()
