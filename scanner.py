#!/usr/bin/env python3
"""24/5 QQQ/IWM adapter; original ajaygm18/chart detector, no trade execution."""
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
COLS = ['open','high','low','close','volume']
STATE = Path('triangle_state.json')
LABELS = {'ascending_triangle':'Ascending', 'descending_triangle':'Descending', 'symmetrical_triangle':'Symmetrical'}


def get_json(url, params):
    key, secret = os.getenv('ALPACA_API_KEY'), os.getenv('ALPACA_SECRET_KEY')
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


def fetch(now,mode):
    end=cutoff(now,mode)
    start=end-pd.Timedelta(hours=24)
    day=trade_date(end-pd.Timedelta(microseconds=1))
    cal=get_json('https://paper-api.alpaca.markets/v2/calendar',{'start':(start.date()-timedelta(days=1)).isoformat(),'end':day.isoformat()})
    days={pd.Timestamp(x['date']).date() for x in cal}
    if day not in days: return {},end
    chunks={s:[] for s in SYMBOLS}
    for a,b,feed in segments(start,end,days):
        for s,df in bars(a,b,feed).items(): chunks[s].append(df)
    result={}
    for s,frames in chunks.items():
        if not frames: continue
        df=pd.concat(frames).sort_index()
        df=df[~df.index.duplicated(keep='last')]
        # Never invent candles. Avoid treating a gap as a continuous 5m sequence.
        gap=np.flatnonzero(np.diff(df.index.asi8)!=BAR.value)
        if len(gap): df=df.iloc[gap[-1]+1:]
        if df.empty or df.index[-1]+BAR!=end:
            print(f'{s}: latest expected candle missing; skip')
            continue
        if not np.isfinite(df.to_numpy()).all(): raise ValueError('Non-finite OHLCV')
        result[s]=df
    return result,end


def detect(df):
    # Exact upstream default parameters. Only call its triangle branch, not
    # unrelated patterns. No extra geometry / score / volume / apex filters.
    detector=original.PatternDetector()
    if len(df)<detector.min_pattern_length: return []
    peaks,valleys=detector._find_peaks_and_valleys(df,'close')
    detector._detect_triangles(df,peaks,valleys,'close')
    return detector.detected_patterns


def signature(symbol,pattern,df):
    anchors=[(df.index[p.index].isoformat(),p.type) for p in pattern.points]
    return hashlib.sha256(json.dumps([symbol,pattern.pattern_type.value,anchors]).encode()).hexdigest()


def render(df,pattern,symbol,path,mode):
    """Draw the same first/last peak and valley endpoints used by the original
    slope calculation. There is no alternate line fit or recognition logic."""
    first=min(p.index for p in pattern.points); last=max(p.index for p in pattern.points)
    lo=max(0,first-3); hi=min(len(df),last+6)
    fig,ax=plt.subplots(figsize=(10,5),facecolor='#101827')
    ax.set_facecolor('#101827')
    for i in range(lo,hi):
        row=df.iloc[i]; color='#25b982' if row.close>=row.open else '#ed686b'
        ax.vlines(i,row.low,row.high,color=color,linewidth=1)
        ax.add_patch(plt.Rectangle((i-.28,min(row.open,row.close)),.56,max(abs(row.close-row.open),.0001),color=color))
    for point_type in ('peak','valley'):
        pts=[p for p in pattern.points if p.type==point_type]
        a,b=pts[0],pts[-1]
        ax.plot([a.index,b.index],[a.price,b.price],color='#56a6f8',lw=2)
        ax.scatter([p.index for p in pts],[p.price for p in pts],color='#56a6f8',s=12)
    ticks=list(range(lo,hi,max(1,(hi-lo)//7)))
    ax.set_xticks(ticks, [df.index[i].strftime('%m-%d %H:%M') for i in ticks],rotation=25)
    ax.tick_params(colors='#d4dce8'); ax.grid(alpha=.15)
    ax.set_title(f'{symbol} | 5m | {LABELS[pattern.pattern_type.value]} triangle | {mode}',color='white')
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
    t=pd.date_range('2026-12-01 08:00',periods=48,freq='5min',tz=NY)
    x=np.arange(len(t)); close=600+(5-.085*x)*np.sin(x*np.pi/3)
    df=pd.DataFrame({'open':close-.05,'high':close+.2,'low':close-.2,'close':close,'volume':1000},index=t)
    found=detect(df)
    if not found: raise RuntimeError('Original algorithm did not detect demo pattern')
    p=found[-1]; image=Path('demo.png'); render(df,p,'QQQ',image,'SIMULATED')
    if send: notify('🧪 QQQ / IWM 三角形通知测试（模拟K线，非交易信号）',image)
    print(f'Demo: {len(found)} original patterns; {image}')


def main(mode):
    if mode in ('demo','test-notification'): return demo(mode=='test-notification')
    data_mode=os.getenv('DATA_MODE','basic_delayed')
    if data_mode not in ('basic_delayed','plus_realtime'): raise ValueError('Invalid DATA_MODE')
    now=pd.Timestamp.now(tz=NY)
    frames,end=fetch(now,data_mode)
    if not frames: print('No current eligible bars'); return
    state=json.loads(STATE.read_text()) if STATE.exists() else {'symbols':{}}
    for symbol,df in frames.items():
        found=detect(df)
        found_by_id={signature(symbol,p,df):p for p in found}
        prev=state['symbols'].get(symbol)
        if mode=='dry-run':
            print(f'{symbol}: {len(df)} bars, {len(found_by_id)} original patterns, cutoff {end}')
            if found: render(df,max(found,key=lambda p:p.points[-1].index),symbol,Path(f'{symbol}_preview.png'),data_mode)
            continue
        # Initialize without broadcasting historical patterns. Thereafter send
        # only new upstream results; exact duplicate IDs are ignored.
        if prev is None:
            state['symbols'][symbol]={'seen':list(found_by_id),'last_bar':df.index[-1].isoformat()}; write_state(state)
            print(f'{symbol}: initial baseline, {len(found_by_id)} patterns')
            continue
        if pd.Timestamp(prev['last_bar'])>=df.index[-1]: continue
        seen=set(prev['seen']); new=[(k,p) for k,p in found_by_id.items() if k not in seen]
        # Store only hashes; no prices or secrets in public repo state.
        if new:
            # Group distinct new results by symbol in one alert; draw latest-ending result.
            key,p=max(new,key=lambda item:item[1].points[-1].index)
            image=Path(f'{symbol}_latest.png'); render(df,p,symbol,image,data_mode)
            lag='历史行情延迟≥15分钟' if data_mode=='basic_delayed' else '实时行情权限（调度可能延迟）'
            message=(f'📐 {symbol} 5分钟 · 第三方原版三角形\n{lag}\n'
                     f'本次新识别 {len(new)} 个结果（可能为历史形成结构，未验证是否仍在收口）\n'
                     f'图示: {LABELS[p.pattern_type.value]} | 最后锚点 {df.index[p.points[-1].index]:%m-%d %H:%M} ET\n'
                     f'行情截止 {end:%m-%d %H:%M} ET | 原版: ajaygm18/chart')
            notify(message,image)
        # Keep previously notified identifiers while any still occur in the 24h window.
        # Bounded state avoids indefinitely growing public files.
        if new or not prev['seen']:
            prev['seen']=list(dict.fromkeys([*prev['seen'],*found_by_id]))[-12000:]
            prev['last_bar']=df.index[-1].isoformat(); write_state(state)
        print(f'{symbol}: {len(found_by_id)} patterns, {len(new)} new')


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--mode',choices=['scan','demo','dry-run','test-notification'],default='scan'); main(parser.parse_args().mode)
