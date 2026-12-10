import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
import scanner as s
from geometry import candidates

def demo(n=28):
    t=pd.date_range('2026-12-10 09:30', periods=n,freq='5min',tz=s.NY)
    x=np.arange(n); c=600+(5-.15*x)*np.sin(x*np.pi/3)
    return pd.DataFrame({'open':c-.025,'high':c+.1,'low':c-.1,'close':c,'volume':1000},index=t)

class Tests(unittest.TestCase):
    def test_geometry(self):
        d=demo(33); p=candidates(d)[0]
        self.assertGreaterEqual(p['waves'],4)
        self.assertGreater(p['apex'],d.index[-1]+s.BAR)
        self.assertLessEqual(p['compression'],1)
        self.assertTrue(all(pd.Timestamp(t)<=d.index[-3] for t,k in p['anchor']))
    def test_flat(self):
        d=demo()
        d.loc[:,['open','high','low','close']]=600.
        self.assertEqual(candidates(d),[])
    def test_breakout_no_candidate(self):
        d=demo()
        d.iloc[-1,d.columns.get_indexer(['open','high','low','close'])]=[620.,621.,619.,620.]
        self.assertEqual(candidates(d),[])
    def test_timing(self):
        d=demo(33); p=candidates(d)[0]
        end=d.index[-1]+s.BAR
        # Select a geometrically valid candidate still 1–8 min away at bar close.
        p=next(x for x in candidates(d) if 0<(x['apex']-end).total_seconds()/60<=8)
        now=end+pd.Timedelta(seconds=15)
        sess=(d.index[0],d.index[0]+pd.Timedelta(hours=8),'iex',False,end)
        self.assertTrue(s.eligible(p,now,sess))
        self.assertFalse(s.eligible(p,p['apex'],sess))
        self.assertFalse(s.eligible(p,now,(*sess[:3],True,end)))
        self.assertFalse(s.eligible(p,now,(*sess[:4],end-pd.Timedelta(minutes=10))))
    def test_dedup(self):
        p=candidates(demo())[0]; now=p['apex']
        record={'symbol':'QQQ','keys':s.keys(p,'QQQ'),'apex':now.isoformat()}
        self.assertTrue(s.duplicate(record,p,'QQQ',now))
        self.assertFalse(s.duplicate(record,p,'IWM',now))
    @patch('scanner.get_json',return_value=[{'date':'2026-12-10','open':'09:30','close':'16:00'}])
    def test_feed(self,get):
        now=pd.Timestamp('2026-12-10 12:02',tz=s.NY)
        self.assertEqual(s.session(now,'basic_realtime')[2:4],('iex',False))
        self.assertEqual(s.session(now,'plus_realtime')[2:4],('sip',False))
        now=pd.Timestamp('2026-12-10 08:02',tz=s.NY)
        self.assertEqual(s.session(now,'basic_realtime')[2:4],('sip',True))
        now=pd.Timestamp('2026-12-09 22:02',tz=s.NY)
        self.assertEqual(s.session(now,'basic_realtime')[2:4],('boats',True))
    @patch('scanner.urlopen')
    def test_notification(self,op):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import MagicMock
        with TemporaryDirectory() as td:
            f=Path(td)/'test.png'; f.write_bytes(b'demo')
            response=MagicMock(); response.read.return_value=b'{"id":"123"}'
            op.return_value.__enter__.return_value=response
            with patch.dict(s.os.environ,{'DISCORD_WEBHOOK':'https://discord.com/api/webhooks/123/example_token'}):
                s.notify('模拟',f)
            req=op.call_args.args[0]
            self.assertIn(b'payload_json',req.data)
            self.assertTrue(req.full_url.endswith('?wait=true'))

if __name__=='__main__': unittest.main()
