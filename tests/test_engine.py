import unittest
from decimal import Decimal as D
from engine import initial,step,COINS,quote,stamp,equity

def quotes(price):
    return {c:dict(bid=str(price),ask=str(D(price)*D('1.0001')),time=stamp()) for c in COINS}
class EngineTests(unittest.TestCase):
    def test_start(self): self.assertEqual(equity(initial()),D(100))
    def test_outage(self):
        s=initial(); step(s,{}); self.assertEqual(s['cash'],'100'); self.assertIn('unavailable',s['status'])
    def test_reject_invalid(self):
        with self.assertRaises(ValueError): quote(dict(bid='10',ask='9',time=stamp()))
    def test_entry_exit_and_costs(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        step(s,quotes('101')); self.assertEqual(len(s['positions']),1); self.assertEqual(D(s['cash']),D(90)); self.assertLess(equity(s),D(100))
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
    def test_partial_feed_no_entry(self):
        s=initial()
        for _ in range(11): step(s,quotes('100'))
        step(s,{'BTC-USD':quotes('105')['BTC-USD']}); self.assertFalse(s['positions'])
if __name__=='__main__': unittest.main()
