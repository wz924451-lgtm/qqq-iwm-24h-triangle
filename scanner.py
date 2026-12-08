#!/usr/bin/env python3
"""24/5 QQQ/IWM 5/10/15-minute adapter; original ajaygm18/chart detector, no trade execution."""
from __future__ import annotations
import argparse, hashlib, json, os
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError, URLError
import re, uuid
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pattern_detection as original

NY = ZoneInfo('America/New_York')
SYMBOLS = ('QQQ', 'IWM')
BAR = pd.Timedelta(minutes=5)
TIMEFRAMES = (5, 10, 15)
COLS = ['open','high','low','close','volume']
STATE = Path('triangle_state.json')
LABELS = {'ascending_triangle':'Ascending', 'descending_triangle':'Descending', 'symmetrical_triangle':'Symmetrical'}


def get_json(url, params):
    key, secret = os.getenv('ALPACA_API_KEY','').strip(), os.getenv('ALPACA_SECRET_KEY','').strip()
    if not key or not secret: raise RuntimeError('Missing Alpaca secrets')
    req = Request(url+'?'+urlencode(params), headers={'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret})
    try:
        with urlopen(req, timeout=30) as response: return json.load(response)
    except HTTPError as exc: raise RuntimeError(f'Alpaca HTTP {exc.code}; check feed access') from None
    except (URLError, TimeoutError): raise RuntimeError('Alpaca connection failed') from None


def at(day, hour):
    return pd.Timestamp(f'{day} {hour:02d}:00', tz=NY)


def trade_date(t):
    return t.date() + timedelta(days=int(t.hour >= 20))


def cutoff(now, mode):
    # Allow one minute for aggregation/permission boundary. On Basic, both
    # SIP and BOATS historical data must be at least 15 minutes old.
    return (now - pd.Timedelta(minutes=16 if mode == 'basic_delayed' else 1)).floor('5min')


def segments(start, end, days):
    for day in sorted(days):
        night_start = at(day - timedelta(days=1), 20)
        night_end = at(day, 4)
        day_end = at(day, 20)
        for a,b,feed in [(night_start,night_end,'boats'), (night_end,day_end,'sip')]:
            lo,hi = max(start,a),min(end,b)
            if lo < hi: yield lo,hi,feed


def bars(start,end,feed):
    params={'symbols':','.join(SYMBOLS),'timeframe':'5Min','feed':feed,'adjustment':'raw',
            'start':start.tz_convert('UTC').isoformat(),'end':end.tz_convert('UTC').isoformat(),'limit':10000}
    rows={s:[] for s in SYMBOLS}
    while True:
        r=get_json('https://data.alpaca.markets/v2/stocks/bars',params)
        for s in SYMBOLS: rows[s].extend((r.get('bars') or {}).get(s,[]))
        token=r.get('next_page_token')
        if not token: break
        params['page_token']=token
    result={}
    for s,recs in rows.items():
        if not recs: continue
        df=pd.DataFrame(recs)
        df.index=pd.to_datetime(df['t'],utc=True).dt.tz_convert(NY)
        df=df.rename(columns={'o':'open','h':'high','l':'low','c':'close','v':'volume'})[COLS].astype(float)
        df=df[(df.index>=start)&(df.index+BAR<=end)]
        result[s]=df
    return result


def rth_bounds(row):
    # The calendar supplies the actual regular-session open/close, including
    # early closes. Do not assume 16:00 on shortened trading days.
    day = row['date']
    return tuple(pd.Timestamp(f"{day} {row[k]}",tz=NY) for k in ('open','close'))


def hybrid_plan(now, calendar):
    fast = cutoff(now,'plus_realtime')
    slow = cutoff(now,'basic_delayed')
    sessions = {pd.Timestamp(r['date']).date():rth_bounds(r) for r in calendar}
    day = trade_date(fast-pd.Timedelta(microseconds=1))
    end = slow
    if day in sessions:
        op,cl = sessions[day]
        if fast > op:
            end=max(slow,min(fast,cl))
    start = end-pd.Timedelta(hours=24)
    if trade_date(end-pd.Timedelta(microseconds=1)) not in sessions:
        return end,[]
    plan=[]
    for d,(op,cl) in sorted(sessions.items()):
        night_start=at(d-timedelta(days=1),20)
        day_start=at(d,4)
        day_end=at(d,20)
        for a,b,feed in [(night_start,day_start,'boats'),
                         (day_start,op,'sip'),(op,cl,'iex'),(cl,day_end,'sip')]:
            lo=max(start,a)
            hi=min(end,b,fast if feed=='iex' else slow)
            if lo<hi: plan.append((lo,hi,feed))
    return end,plan


def fetch(now,mode):
    # Retain old workflow's basic_delayed value as the hybrid alias.
    # all_delayed is available for users wanting the former all-delayed mode.
    hybrid=mode=='basic_hybrid'
    end=cutoff(now,'plus_realtime' if hybrid else
               'basic_delayed' if mode=='all_delayed' else mode)
    start=end-pd.Timedelta(hours=24)
    day=trade_date(end-pd.Timedelta(microseconds=1))
    cal=get_json('https://paper-api.alpaca.markets/v2/calendar',{'start':(start.date()-timedelta(days=1)).isoformat(),'end':day.isoformat()})
    if hybrid:
        end,plan=hybrid_plan(now,cal)
    else:
        days={pd.Timestamp(x['date']).date() for x in cal}
        if day not in days: return {},end
        plan=list(segments(start,end,days))
    chunks={s:[] for s in SYMBOLS}
    for a,b,feed in plan:
        for s,df in bars(a,b,feed).items():
            df=df.copy()
            df['_feed']=feed
            chunks[s].append(df)
    result={}
    for s,frames in chunks.items():
        if not frames: continue
        df=pd.concat(frames).sort_index()
        df=df[~df.index.duplicated(keep='last')]
        gap=np.flatnonzero(np.diff(df.index.asi8)!=BAR.value)
        if len(gap): df=df.iloc[gap[-1]+1:]
        if df.empty or df.index[-1]+BAR!=end:
            print(f'{s}: latest expected candle missing; skip')
            continue
        feed=df['_feed'].iloc[-1]
        sources=','.join(dict.fromkeys(df['_feed']))
        feed_by_bar={t.isoformat():str(f) for t,f in df['_feed'].items()}
        df=df[COLS].copy()
        df.attrs['feed_by_bar']=feed_by_bar
        df.attrs['feed']=feed
        df.attrs['sources']=sources
        if not np.isfinite(df.to_numpy()).all(): raise ValueError('Non-finite OHLCV')
        result[s]=df
    return result,end


def aggregate(df, minutes):
    """Build only complete aligned candles from genuine consecutive 5m bars."""
    if minutes == 5:
        return df
    if minutes not in TIMEFRAMES:
        raise ValueError("Unsupported timeframe")
    rule=f"{minutes}min"
    n=minutes//5
    grouped=df.resample(rule,origin="start_day",label="left",closed="left")
    out=grouped.agg({"open":"first","high":"max","low":"min","close":"last","volume":"sum"})
    out=out.loc[grouped["close"].count()==n].dropna()
    # The base frame is contiguous and on the 5m grid. No partial candle,
    # no forward-filled OHLC, and no bridging a missing interval.
    step=pd.Timedelta(minutes=minutes)
    gaps=np.flatnonzero(np.diff(out.index.asi8)!=step.value)
    if len(gaps):
        out=out.iloc[gaps[-1]+1:]
    out.attrs.update(df.attrs)
    return out


def detect(df):
    # Exact upstream default parameters. Only call its triangle branch, not
    # unrelated patterns. Geometry is validated separately before notification.
    detector=original.PatternDetector()
    if len(df)<detector.min_pattern_length: return []
    peaks,valleys=detector._find_peaks_and_valleys(df,'close')
    detector._detect_triangles(df,peaks,valleys,'close')
    return detector.detected_patterns


def signature(symbol,pattern,df):
    anchors=[(df.index[p.index].isoformat(),p.type) for p in pattern.points]
    return hashlib.sha256(json.dumps([symbol,pattern.pattern_type.value,anchors]).encode()).hexdigest()


def geometry(df, pattern, minutes=5):
    """Validate upstream candidates against actual candle wicks, without
    rewriting the upstream detector or manufacturing independent candidates."""
    pts=sorted(pattern.points,key=lambda p:p.index)
    if len(pts)<4 or len({p.index for p in pts})!=len(pts): return None
    peaks=[p.index for p in pts if p.type=='peak']
    valleys=[p.index for p in pts if p.type=='valley']
    if len(peaks)<2 or len(valleys)<2: return None
    first,last=pts[0].index,pts[-1].index
    latest=len(df)-1
    # Four alternating swings, at least 12 bars, no stale historical shapes.
    if last-first+1<12 or latest-last>3: return None
    transitions=sum(a.type!=b.type for a,b in zip(pts,pts[1:]))
    if transitions<3: return None
    high=df.high.to_numpy(float); low=df.low.to_numpy(float)
    close=df.close.to_numpy(float); opening=df.open.to_numpy(float)
    # ATR uses only already closed candles.
    prev=np.r_[close[0],close[:-1]]
    tr=np.maximum(high-low,np.maximum(abs(high-prev),abs(low-prev)))
    atr=float(np.median(tr[max(first,latest-19):latest+1]))
    if not np.isfinite(atr) or atr<=0: return None
    u0,u1=peaks[0],peaks[-1]; l0,l1=valleys[0],valleys[-1]
    mu=(high[u1]-high[u0])/(u1-u0); ml=(low[l1]-low[l0])/(l1-l0)
    bu=high[u0]-mu*u0; bl=low[l0]-ml*l0
    common=max(u0,l0)
    if common>=last or ml<=mu: return None
    width0=(mu-ml)*common+bu-bl
    widthnow=(mu-ml)*latest+bu-bl
    if width0<2*atr or not 0<widthnow<=0.75*width0: return None
    apex=(bu-bl)/(ml-mu)
    # A valid current triangle has a future intersection; cap extremely
    # distant theoretical crossings to avoid nearly parallel fake triangles.
    if not np.isfinite(apex) or not latest+1<apex<=latest+(last-first): return None
    kind=pattern.pattern_type.value
    flat=.25*atr
    duration=last-first
    if kind=='symmetrical_triangle' and not (mu*duration<-flat and ml*duration>flat): return None
    if kind=='ascending_triangle' and not (abs(mu*duration)<=flat and ml*duration>flat): return None
    if kind=='descending_triangle' and not (mu*duration<-flat and abs(ml*duration)<=flat): return None
    # Every intermediate pivot must actually touch the corresponding line.
    if any(abs(high[i]-(mu*i+bu))>.4*atr for i in peaks): return None
    if any(abs(low[i]-(ml*i+bl))>.4*atr for i in valleys): return None
    # Check the entire visible section of each trend line, including the
    # earlier anchor before both sides overlap.
    ui=np.arange(u0,common); li=np.arange(l0,common)
    if np.any(np.maximum(opening[ui],close[ui])>mu*ui+bu+.08*atr): return None
    if np.any(np.minimum(opening[li],close[li])<ml*li+bl-.08*atr): return None
    if np.any(high[ui]>mu*ui+bu+.45*atr) or np.any(low[li]<ml*li+bl-.45*atr): return None
    ix=np.arange(common,latest+1)
    upper=mu*ix+bu; lower=ml*ix+bl
    body_hi=np.maximum(opening[ix],close[ix]); body_lo=np.minimum(opening[ix],close[ix])
    # Reject any material body crossing; tolerate bounded isolated wicks only.
    if np.any(body_hi>upper+.08*atr) or np.any(body_lo<lower-.08*atr): return None
    outside=np.maximum(high[ix]-upper,lower-low[ix])
    if np.any(outside>.45*atr) or np.mean(outside<=.12*atr)<.9: return None
    # No meaningful breach since the last anchor, including the latest bar.
    tail=ix>=last
    if np.any(outside[tail]>.12*atr): return None
    return dict(first=first,last=last,common=common,apex=apex,mu=mu,ml=ml,bu=bu,bl=bl,
                minutes_to_apex=(apex-(latest+1))*minutes,ratio=widthnow/width0,
                peaks=peaks,valleys=valleys)


def render(df,pattern,symbol,path,mode,minutes=5,geom=None):
    """Plot actual wick anchors and the validated enclosing trend lines."""
    g=geom or geometry(df,pattern,minutes)
    if not g: raise ValueError('Cannot render invalid triangle')
    lo=max(0,g['first']-3); hi=len(df)
    latest=hi-1
    fig,ax=plt.subplots(figsize=(11,6),facecolor='#101827')
    ax.set_facecolor('#101827')
    for i in range(lo,hi):
        row=df.iloc[i]; color='#25b982' if row.close>=row.open else '#ed686b'
        ax.vlines(i,row.low,row.high,color=color,linewidth=1)
        ax.add_patch(plt.Rectangle((i-.28,min(row.open,row.close)),.56,max(abs(row.close-row.open),.0001),color=color))
    end=min(g['apex'],latest+6)
    for side,ix,m,b,col in [('upper',g['peaks'],g['mu'],g['bu'],'high'),
                            ('lower',g['valleys'],g['ml'],g['bl'],'low')]:
        x0=ix[0]
        ax.plot([x0,latest],[m*x0+b,m*latest+b],color='#56a6f8',lw=2)
        ax.plot([latest,end],[m*latest+b,m*end+b],color='#56a6f8',lw=1.5,ls='--')
        ax.scatter(ix,df[col].iloc[ix],color='#fbbf24',s=22,zorder=5)
    if g['apex']<=latest+6:
        ax.scatter([g['apex']],[g['mu']*g['apex']+g['bu']],color='#fbbf24',s=25,zorder=5)
        ax.annotate('Apex',(g['apex'],g['mu']*g['apex']+g['bu']),xytext=(3,8),textcoords='offset points',color='#fbbf24',fontsize=9)
    ticks=list(range(lo,hi,max(1,(hi-lo)//7)))
    ax.set_xticks(ticks,[df.index[i].strftime('%m-%d %H:%M') for i in ticks],rotation=25)
    ax.tick_params(colors='#d4dce8'); ax.grid(alpha=.15)
    ax.set_xlim(lo-1,end+1)
    ax.set_title(f'{symbol} | {minutes}m | {LABELS[pattern.pattern_type.value]} triangle | {mode}',color='white')
    fig.tight_layout(); fig.savefig(path,dpi=130); plt.close(fig)


def notify(message, image):
    png = image.read_bytes()
    """Upload a single Discord message + chart; never log or persist secrets."""
    url = os.getenv("DISCORD_WEBHOOK", "").strip()
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.hostname not in {"discord.com","discordapp.com"}
        or not re.fullmatch(r"/api/(?:v\d+/)?webhooks/\d+/[A-Za-z0-9_.-]+",parts.path)
        or parts.query or parts.fragment or parts.username or parts.password):
        raise RuntimeError("请在Secret DISCORD_WEBHOOK填入完整的Discord webhook地址")
    boundary = "----qqq" + uuid.uuid4().hex
    payload = json.dumps({"content":message, "allowed_mentions":{"parse":[]},
                          "attachments":[{"id":0,"filename":"qqq_triangle.png"}]},ensure_ascii=False).encode()
    body = b"".join([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n".encode(), payload, b"\r\n",
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[0]\"; filename=\"qqq_triangle.png\"\r\nContent-Type: image/png\r\n\r\n".encode(), png,
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    req = Request(url+"?wait=true",data=body,headers={"Content-Type":f"multipart/form-data; boundary={boundary}",
                  "User-Agent":"QQQ-IWM-Chart/1.0"},method="POST")
    try:
        with urlopen(req,timeout=20) as resp:
            reply=json.load(resp)
            if not isinstance(reply,dict) or not reply.get("id"):
                raise RuntimeError("Discord未确认消息ID")
    except HTTPError as exc:
        raise RuntimeError(f"Discord HTTP {exc.code}（未确认成功）") from None
    except (URLError,TimeoutError):
        raise RuntimeError("Discord网络异常；消息结果可能未知，请查看频道") from None
    print("Discord通知已确认发送")


def write_state(state):
    tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps(state,indent=2)+'\n'); tmp.replace(STATE)


def demo(send=False):
    t=pd.date_range('2026-12-01 08:00',periods=47,freq='5min',tz=NY)
    x=np.arange(len(t)); close=600+(5-.09*x)*np.sin(x*np.pi/3)
    df=pd.DataFrame({'open':close-.015*np.cos(x),'high':close+.04,'low':close-.04,'close':close,'volume':1000.},index=t)
    found=[(p,geometry(df,p,5)) for p in detect(df)]
    found=[(p,g) for p,g in found if g]
    if not found: raise RuntimeError('No validated demo triangle')
    p,g=max(found,key=lambda item:(item[1]['last'],item[1]['last']-item[1]['first'])); image=Path('demo.png'); render(df,p,'QQQ',image,'SIMULATED',5,g)
    if send: notify('🧪 QQQ / IWM 三角形通知测试（模拟K线，非交易信号）',image)
    print(f'Demo: {len(found)} original patterns; {image}')


def main(mode):
    if mode in ('demo','test-notification'): return demo(mode=='test-notification')
    data_mode=os.getenv('DATA_MODE','basic_hybrid')
    if data_mode=='basic_delayed': data_mode='basic_hybrid'  # compatibility with existing workflow
    if data_mode not in ('basic_hybrid','all_delayed','plus_realtime'): raise ValueError('Invalid DATA_MODE')
    now=pd.Timestamp.now(tz=NY)
    frames,end=fetch(now,data_mode)
    if not frames: print('No current eligible bars'); return
    state=json.loads(STATE.read_text()) if STATE.exists() else {'symbols':{}}
    for symbol,base_df in frames.items():
        for minutes in TIMEFRAMES:
            df=aggregate(base_df,minutes)
            if df.empty:
                continue
            tf_key=symbol if minutes==5 else f"{symbol}:{minutes}m"
            tf_end=df.index[-1]+pd.Timedelta(minutes=minutes)
            # Keep 5m legacy IDs/state; higher periods have independent namespaces.
            raw=detect(df)
            found=[]
            geometries={}
            for p in raw:
                g=geometry(df,p,minutes)
                if g:
                    found.append(p); geometries[id(p)]=g
            found_by_id={signature(tf_key,p,df):p for p in found}
            print(f'{symbol} {minutes}m: upstream {len(raw)}, geometry passed {len(found_by_id)}')
            prev=state['symbols'].get(tf_key)
            feed=df.attrs.get('feed_by_bar',{}).get((tf_end-BAR).isoformat(),df.attrs.get('feed','unknown'))
            source_desc=df.attrs.get('sources',feed)
            chart_mode=f'{data_mode} / {feed}'
            print(f'{symbol} {minutes}m: latest feed={feed}, window feeds={source_desc}, cutoff={tf_end}')
            if mode=='dry-run':
                print(f'{symbol} {minutes}m: {len(df)} bars, {len(found_by_id)} original patterns, cutoff {tf_end}')
                if found: render(df,max(found,key=lambda p:(geometries[id(p)]['last'],geometries[id(p)]['last']-geometries[id(p)]['first'])),symbol,Path(f'{symbol}_{minutes}m_preview.png'),chart_mode,minutes)
                continue
            # Initialize without broadcasting historical patterns. Thereafter send
            # only new upstream results; exact duplicate IDs are ignored.
            if prev is None or prev.get('data_mode')!=data_mode:
                state['symbols'][tf_key]={'seen':list(found_by_id),'last_bar':df.index[-1].isoformat(),'data_mode':data_mode}; write_state(state)
                print(f'{symbol} {minutes}m: initial baseline, {len(found_by_id)} patterns')
                continue
            if pd.Timestamp(prev['last_bar'])>=df.index[-1]: continue
            seen=set(prev['seen']); new=[(k,p) for k,p in found_by_id.items() if k not in seen]
            # Store only hashes; no prices or secrets in public repo state.
            if new:
                # Group distinct new results by symbol in one alert; draw latest-ending result.
                key,p=max(new,key=lambda item:(geometries[id(item[1])]['last'],geometries[id(item[1])]['last']-geometries[id(item[1])]['first']))
                g=geometries[id(p)]
                image=Path(f'{symbol}_{minutes}m_latest.png'); render(df,p,symbol,image,chart_mode,minutes,g)
                lag=('IEX实时行情（单一交易所，收盘K线；调度可能延迟）' if feed=='iex' else
                     '历史行情延迟≥15分钟' if data_mode!='plus_realtime' else '实时行情权限（调度可能延迟）')
                message=(f'📐 {symbol} {minutes}分钟 · 第三方原版候选 · K线几何复核\n{lag}\n'
                         f'已通过边线与K线约束；理论交点约 {g["minutes_to_apex"]:.1f} 分钟（行情时钟，不代表实时到点）\n'
                         f'K线数据源: {source_desc} | 最新: {feed}\n'
                         f'图示: {LABELS[p.pattern_type.value]} | 最后锚点 {df.index[p.points[-1].index]:%m-%d %H:%M} ET\n'
                         f'行情截止 {tf_end:%m-%d %H:%M} ET | 原版: ajaygm18/chart')
                notify(message,image)
            # Keep previously notified identifiers while any still occur in the 24h window.
            # Bounded state avoids indefinitely growing public files.
            if new or not prev['seen']:
                prev['seen']=list(dict.fromkeys([*prev['seen'],*found_by_id]))[-12000:]
                prev['last_bar']=df.index[-1].isoformat(); write_state(state)
            print(f'{symbol} {minutes}m: {len(found_by_id)} patterns, {len(new)} new')


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--mode',choices=['scan','demo','dry-run','test-notification'],default='scan'); main(parser.parse_args().mode)
