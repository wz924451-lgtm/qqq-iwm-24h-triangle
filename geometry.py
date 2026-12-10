"""Causal 5-minute triangle geometry. No forward bars or trade execution."""
from itertools import combinations
import math
import numpy as np
import pandas as pd

BAR = pd.Timedelta(minutes=5)

def candidates(df):
    """Four alternating confirmed high/low pivots plus narrowing/containment.
    All prices use actual wick extrema; two right bars must already be closed.
    """
    df = df.tail(49)
    n = len(df)
    if n < 10: return []
    h,l,c = (df[k].to_numpy(float) for k in ('high','low','close'))
    tr = np.maximum(h-l, np.maximum(abs(h-np.r_[c[0],c[:-1]]), abs(l-np.r_[c[0],c[:-1]])))
    atr = float(np.median(tr[-14:]))
    if not math.isfinite(atr) or atr <= 0: return []
    tolerance = max(0.16*atr, 0.01)
    highs = [i for i in range(2,n-2) if h[i] == max(h[i-2:i+3]) and h[i]>max(h[i-2:i]) and h[i]>max(h[i+1:i+3])]
    lows = [i for i in range(2,n-2) if l[i] == min(l[i-2:i+3]) and l[i]<min(l[i-2:i]) and l[i]<min(l[i+1:i+3])]
    results=[]
    for (a,b),(d,e) in ((u,v) for u in combinations(highs[-7:],2) for v in combinations(lows[-7:],2)):
        points = sorted([(a,'H'),(b,'H'),(d,'L'),(e,'L')])
        if len({x[0] for x in points})<4 or any(x[1]==y[1] for x,y in zip(points,points[1:])): continue
        start,end = points[0][0],points[-1][0]
        if end-start<6 or n-1-end>7 or n-1-start>40: continue
        mu=(h[b]-h[a])/(b-a); ml=(l[e]-l[d])/(e-d)
        if mu>tolerance/(b-a) or ml< -tolerance/(e-d) or ml-mu<=0: continue
        u0=h[a]-mu*a; l0=l[d]-ml*d
        apex=(u0-l0)/(ml-mu)
        x=n-1 # bar start coordinates; latest known close is 5m later
        if not x+1 < apex <= x+9: continue
        upper=u0+mu*x; lower=l0+ml*x
        width=upper-lower; initial=(u0+mu*start)-(l0+ml*start)
        if not (0<width<=initial*.65 and initial>=1.5*atr and width<=max(2.0*atr,.02)): continue
        idx=np.arange(start,n)
        up=u0+mu*idx; low=l0+ml*idx
        if np.any(up<=low): continue
        contained=(h[idx]<=up+tolerance)&(l[idx]>=low-tolerance)
        if contained.mean()<.9 or np.max(np.maximum(h[idx]-up,low-l[idx]))>max(.5*atr,tolerance): continue
        if not lower<=c[-1]<=upper: continue
        touches=[(i,'H') for i in highs if i>=start and abs(h[i]-(u0+mu*i))<=tolerance]
        touches += [(i,'L') for i in lows if i>=start and abs(l[i]-(l0+ml*i))<=tolerance]
        # independent alternating contacts only; nearby repeat touches count once
        waves=[]
        for t in sorted(touches):
            if not waves or (t[1]!=waves[-1][1] and t[0]>waves[-1][0]): waves.append(t)
        if len(waves)<4: continue
        kind='上升三角' if abs(mu)*(b-a)<=tolerance else ('下降三角' if abs(ml)*(e-d)<=tolerance else '对称三角')
        score=(len(waves),float(contained.mean()),1-width/initial,end)
        results.append(dict(kind=kind,apex=df.index[0]+apex*BAR,anchor=[(df.index[i].isoformat(),k) for i,k in points],
                            upper=upper,lower=lower,mu=mu,ml=ml,u0=u0,l0=l0,start=start,last=x,apex_x=apex,
                            score=score,waves=len(waves),compression=1-width/initial,df=df))
    return sorted(results,key=lambda x:x['score'],reverse=True)
