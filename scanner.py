#!/usr/bin/env python3
"""Unified QQQ/IWM 5m alert scanner; no trade execution."""
from __future__ import annotations
import argparse, hashlib, json, os, time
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
from geometry import candidates

NY = ZoneInfo('America/New_York')
SYMBOLS = ('QQQ', 'IWM')
BAR = pd.Timedelta(minutes=5)
COLS = ['open','high','low','close','volume']
STATE = Path('triangle_unified_state.json')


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


def session(now, mode):
    # Use the calendar's actual regular hours, not hard-coded holidays.
    day=trade_date(now)
    cal=get_json('https://paper-api.alpaca.markets/v2/calendar',{'start':day.isoformat(),'end':day.isoformat()})
    if not cal: return None
    item=cal[0]
    regular_open=pd.Timestamp(f"{day} {item['open']}",tz=NY)
    regular_close=pd.Timestamp(f"{day} {item['close']}",tz=NY)
    night=at(day-timedelta(days=1),21)
    pre=at(day,4)
    post=at(day,20)
    if night<=now<pre: start,stop,feed=night,pre,'boats'
    elif pre<=now<regular_open: start,stop,feed=pre,regular_open,'sip'
    elif regular_open<=now<regular_close: start,stop,feed=regular_open,regular_close,'sip'
    elif regular_close<=now<post: start,stop,feed=regular_close,post,'sip'
    else: return None
    if mode != 'plus_realtime':
        if start==regular_open: feed='iex'; delayed=False
        else: delayed=True
    else: delayed=False
    end=min(stop,(now-pd.Timedelta(minutes=16 if delayed else 1)).floor('5min'))
    return start,stop,feed,delayed,end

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
    sess=session(now,mode)
    if sess is None: print('休市/维护时段'); return {},None
    start,stop,feed,delayed,end=sess
    if end<=start: print('等待首根完整K线'); return {},sess
    data=bars(max(start,end-60*BAR),end,feed)
    frames={}
    for symbol in SYMBOLS:
        df=data.get(symbol)
        if df is None or df.empty: print(f'{symbol}: 无行情，feed={feed}'); continue
        df=df.sort_index(); df=df[~df.index.duplicated(keep='last')]
        gap=np.flatnonzero(np.diff(df.index.asi8)!=BAR.value)
        if len(gap): df=df.iloc[gap[-1]+1:]
        if df.index[-1]+BAR!=end:
            print(f'{symbol}: 最新K线缺失，实际 {df.index[-1]+BAR}，应为 {end}'); continue
        if not np.isfinite(df.to_numpy()).all() or (df.low<=0).any() or (df.high<df[['open','close','low']].max(axis=1)).any() or (df.low>df[['open','close']].min(axis=1)).any() or (df.volume<0).any():
            raise ValueError(f'{symbol}: OHLC异常')
        frames[symbol]=df
    return frames,sess

def keys(item,symbol):
    return [hashlib.sha256(f"{symbol}|{a}|{k}".encode()).hexdigest() for a,k in item['anchor']]

def duplicate(record,item,symbol,now):
    if record['symbol']!=symbol: return False
    matches=len(set(record['keys'])&set(keys(item,symbol)))
    delta=abs((pd.Timestamp(record['apex'])-item['apex']).total_seconds())/60
    return matches>=3 or (matches>=2 and delta<=15)

def eligible(item,now,sess):
    start,stop,feed,delayed,end=sess
    remain=(item['apex']-now).total_seconds()/60
    return (not delayed and end == item['df'].index[-1]+BAR and end<=now<stop
            and now-end<pd.Timedelta(minutes=6) and item['apex']<=stop and 0<remain<=8)

def render(item,symbol,path,feed):
    df=item['df']; lo=max(0,item['start']-2); n=len(df)
    fig,ax=plt.subplots(figsize=(10,5),facecolor='#101827'); ax.set_facecolor('#101827')
    for i in range(lo,n):
        row=df.iloc[i]; color='#25b982' if row.close>=row.open else '#ed686b'
        ax.vlines(i,row.low,row.high,color=color,linewidth=1)
        ax.add_patch(plt.Rectangle((i-.28,min(row.open,row.close)),.56,max(abs(row.close-row.open),.0001),color=color))
    xs=np.array([item['start'],item['apex_x']])
    ax.plot(xs,item['u0']+item['mu']*xs,color='#56a6f8',lw=2)
    ax.plot(xs,item['l0']+item['ml']*xs,color='#56a6f8',lw=2)
    ticks=list(range(lo,n,max(1,(n-lo)//7)))
    ax.set_xticks(ticks,[df.index[i].strftime('%m-%d %H:%M') for i in ticks],rotation=25)
    ax.tick_params(colors='#d4dce8'); ax.grid(alpha=.15)
    ax.set_title(f'{symbol} | 5m | {feed} | estimated apex {item["apex"]:%H:%M ET}',color='white')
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
    t=pd.date_range('2026-12-01 08:00',periods=33,freq='5min',tz=NY)
    x=np.arange(len(t)); c=600+(5-.15*x)*np.sin(x*np.pi/3)
    df=pd.DataFrame({'open':c-.025,'high':c+.1,'low':c-.1,'close':c,'volume':1000},index=t)
    found=candidates(df)
    if not found: raise RuntimeError('模拟三角未识别')
    p=found[0]; image=Path('demo.png'); render(p,'QQQ',image,'SIMULATED')
    if send: notify('🧪 QQQ/IWM 统一监控 · Discord 通知测试（模拟图，非交易信号）',image)
    print(f'Demo: {len(found)} candidates, {image}')

def main(mode):
    if mode in ('demo','test-notification'): return demo(mode=='test-notification')
    data_mode=os.getenv('DATA_MODE','basic_realtime')
    if data_mode=='basic_delayed': data_mode='basic_realtime' # migrate old repo variable
    if data_mode not in ('basic_realtime','plus_realtime'): raise ValueError('Invalid DATA_MODE')
    now=pd.Timestamp.now(tz=NY)
    frames,sess=fetch(now,data_mode)
    if sess is None: return
    start,stop,feed,delayed,end=sess
    print(f'时钟 ET={now} 截止={end} feed={feed} 延迟模式={delayed}')
    if not frames:
        if end>start: raise RuntimeError('两个标的最新数据均缺失；检查行情权限/时段')
        return
    state=json.loads(STATE.read_text()) if STATE.exists() else {'sent':[]}
    state['sent']=[r for r in state['sent'] if pd.Timestamp(r['sent_at'])>=now-pd.Timedelta(days=2)]
    failures=[]
    for symbol,df in frames.items():
        found=candidates(df)
        print(f'{symbol}: {len(df)}连续K线, {len(found)}几何候选')
        if found:
            print(f'{symbol}: 最高分候选预计交点 {found[0]["apex"]}，剩余 {(found[0]["apex"]-now).total_seconds()/60:.1f} 分钟')
        for item in found:
            if not eligible(item,now,sess): continue
            if any(duplicate(r,item,symbol,now) for r in state['sent']): continue
            image=Path(f'{symbol}_preview.png')
            render(item,symbol,image,feed)
            if mode=='dry-run': print(f'{symbol}: 符合预警条件，dry-run不发送'); break
            # Render can take time. Re-check wall-clock to avoid a misleading stale alert.
            send_now=pd.Timestamp.now(tz=NY)
            if not eligible(item,send_now,sess): continue
            rem=(item['apex']-send_now).total_seconds()/60
            cn=ZoneInfo('Asia/Shanghai')
            message=(f'📐 {symbol} 5分钟 · {item["kind"]} 收口预警\n'
                     f'预计剩余 {rem:.1f} 分钟 | 预计交点北京时间 {item["apex"].tz_convert(cn):%m-%d %H:%M}\n'
                     f'触点 {item["waves"]} | 宽度收缩 {item["compression"]:.0%} | 上沿 {item["upper"]:.2f} / 下沿 {item["lower"]:.2f}\n'
                     f'行情 {feed.upper()} · K线截止北京时间 {end.tz_convert(cn):%H:%M}\n'
                     '仅形态观察，非突破/入场确认；尖端时间为外推估计。')
            try: notify(message,image)
            except RuntimeError as exc: failures.append(f'{symbol}: {exc}'); break
            state['sent'].append({'symbol':symbol,'keys':keys(item,symbol),'apex':item['apex'].isoformat(),'sent_at':send_now.isoformat()})
            write_state(state)
            break
        else:
            print(f'{symbol}: 无符合8分钟的新鲜预警（延迟行情={delayed}；或未到时/已去重）')
    if failures: raise RuntimeError('; '.join(failures))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--mode',choices=['scan','demo','dry-run','test-notification'],default='scan')
    parser.add_argument('--loop',action='store_true',help='在本地/专用主机持续运行，每60秒检查')
    args=parser.parse_args()
    if not args.loop: main(args.mode)
    elif args.mode!='scan': parser.error('--loop only supports scan')
    else:
        while True:
            started=time.monotonic()
            try: main('scan')
            except Exception as exc:
                # Do not print arbitrary exception strings (may contain URLs).
                print(f'扫描失败: {str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__}',flush=True)
            time.sleep(max(1,60-(time.monotonic()-started)))
