import unittest
from datetime import date
import pandas as pd
import numpy as np
import scanner as s
import pattern_detection as orig
class Tests(unittest.TestCase):
    def test_sessions(self):
        d=date(2026,12,7)
        start=s.at(date(2026,12,6),20); end=s.at(d,20)
        result=list(s.segments(start,end,{d}))
        self.assertEqual([x[2] for x in result],['boats','sip'])
        self.assertEqual(result[0][1],result[1][0])
        self.assertEqual(result[0][0],start); self.assertEqual(result[1][1],end)
        self.assertEqual(s.trade_date(start),d)
    def test_delay(self):
        now=pd.Timestamp('2026-12-07 21:21',tz=s.NY)
        self.assertEqual(s.cutoff(now,'basic_delayed'),pd.Timestamp('2026-12-07 21:05',tz=s.NY))
        self.assertEqual(s.cutoff(now,'plus_realtime'),pd.Timestamp('2026-12-07 21:20',tz=s.NY))
    def test_exact_original(self):
        t=pd.date_range('2026-12-07 08:00',periods=48,freq='5min',tz=s.NY)
        x=np.arange(len(t)); c=600+(5-.085*x)*np.sin(x*np.pi/3)
        frame=pd.DataFrame({'open':c-.05,'high':c+.2,'low':c-.2,'close':c,'volume':1000},index=t)
        expected=orig.PatternDetector(); peaks,valleys=expected._find_peaks_and_valleys(frame,'close'); expected._detect_triangles(frame,peaks,valleys,'close')
        actual=s.detect(frame)
        self.assertTrue(actual); self.assertEqual(actual,expected.detected_patterns)
        self.assertNotEqual(s.signature('QQQ',actual[0],frame),s.signature('IWM',actual[0],frame))
if __name__=='__main__': unittest.main()
