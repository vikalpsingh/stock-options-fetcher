"""Read-only chart resolver and technical series; no option/order authority."""
from datetime import datetime, timedelta
import math
from zoneinfo import ZoneInfo
from smart_reversal import oscillator_series
from nifty_options_engine.directional_trend import wilder

INDEX_ALIASES={'NIFTY':'NIFTY 50','BANKNIFTY':'NIFTY BANK','CNXIT':'NIFTY IT'}
FRAMES={'5minute':5,'15minute':15,'30minute':30,'60minute':60,'day':1440}


def instrument(row):
    exchange=row.get('exchange');segment=row.get('segment');kind=row.get('instrument_type')
    if exchange not in {'NSE','BSE'} or kind!='EQ' and segment!='INDICES':return None
    if segment=='INDICES' and exchange!='NSE':return None
    if not row.get('instrument_token') or not row.get('tradingsymbol'):return None
    return dict(id=f"KITE:{exchange}:{segment}:{row['instrument_token']}:{row['tradingsymbol']}",
        display_symbol=row['tradingsymbol'],company_name=row.get('name') or row['tradingsymbol'],
        market_category='Index' if kind=='FUT' or segment=='INDICES' else 'Indian Stocks',
        exchange=exchange,segment=segment,asset_type='Futures' if kind=='FUT' else 'Index' if segment=='INDICES' else 'Equity',
        currency='INR',provider='KITE',instrument_token=row['instrument_token'],
        provider_symbol=row['tradingsymbol'],expiry=str(row.get('expiry') or '')[:10] or None,
        chart_supported=True,option_supported=False,data_status='VERIFIED_MASTER')


def search(masters,query,now):
    query=query.strip().upper()
    if not query or len(query)>80:return []
    rows=[]
    for raw in masters:
        row=instrument(raw)
        if not row or row['expiry'] and row['expiry']<now.date().isoformat():continue
        if query in (row['display_symbol']+' '+row['company_name']).upper():rows.append(row)
    rows.sort(key=lambda r:(r['display_symbol'].upper()!=query,r['display_symbol'],r['exchange']))
    return rows[:60]


def resolve(item,masters,now):
    if item['market_category']=='US Stocks' or item['exchange'] not in {'NSE/BSE','NSE','BSE','NFO'}:
        return dict(status='DATA PROVIDER REQUIRED',instrument=item,reason='Connect an authorised provider for this market. No substitute instrument is used.')
    if '!' in item['display_symbol']:
        return dict(status='DATED CONTRACT REQUIRED',instrument=item,reason='Search NIFTY and explicitly select a verified dated NFO future; this is not a continuous futures series.')
    if item['id'].startswith('KITE:'):
        matches=[instrument(r) for r in masters if instrument(r) and instrument(r)['id']==item['id']]
    else:
        symbol=INDEX_ALIASES.get(item['display_symbol'],item['display_symbol']) if item['market_category']=='Index' else item['display_symbol']
        matches=[instrument(r) for r in masters if instrument(r)
                 and r['tradingsymbol'].upper()==symbol.upper()
                 and instrument(r)['market_category']==item['market_category']]
        # Prefer the explicitly requested NSE listing; never silently choose a
        # similarly named company or substitute an international instrument.
        nse=[r for r in matches if r['exchange']=='NSE']
        if item['exchange'] in {'NSE','NSE/BSE'} and nse:matches=nse
    matches=[r for r in matches if not r['expiry'] or r['expiry']>=now.date().isoformat()]
    if len(matches)!=1:
        return dict(status='AMBIGUOUS INSTRUMENT' if matches else 'INSTRUMENT UNVERIFIED',instrument=item,
                    reason='Select an exact exchange-qualified result from search.',matches=matches)
    return dict(status='RESOLVED',instrument=matches[0])


def ema(values,period):
    result=[None]*len(values)
    if len(values)<period:return result
    result[period-1]=sum(values[:period])/period
    for i in range(period,len(values)):result[i]=values[i]*2/(period+1)+result[i-1]*(1-2/(period+1))
    return result


def technical(raw,now,frame,scripts=None,*,limit=500):
    if frame not in FRAMES:raise ValueError('Unsupported timeframe')
    unique={}
    for row in raw:
        stamp=row['date'] if isinstance(row['date'],datetime) else datetime.fromisoformat(str(row['date']))
        if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=ZoneInfo('Asia/Kolkata'))
        end=stamp+timedelta(minutes=FRAMES[frame]) if frame!='day' else stamp.replace(hour=16,minute=0)
        if end>now:continue
        values={k:float(row[k]) for k in ('open','high','low','close')}
        if not all(math.isfinite(v) and v>0 for v in values.values()) or values['low']>min(values['open'],values['close']) or values['high']<max(values['open'],values['close']) or values['high']<values['low']:
            raise ValueError('Invalid OHLC data')
        volume=row.get('volume')
        if volume is not None:
            volume=float(volume)
            if not math.isfinite(volume) or volume<0:raise ValueError('Invalid volume')
        unique[stamp]=dict(date=stamp,volume=volume,**values)
    bars=[unique[k] for k in sorted(unique)]
    if not bars:return dict(candles=[],indicators={},status='NO COMPLETED CANDLES')
    closes=[b['close'] for b in bars];fast,slow=ema(closes,20),ema(closes,200)
    tr=[b['high']-b['low'] if i==0 else max(b['high']-b['low'],abs(b['high']-bars[i-1]['close']),abs(b['low']-bars[i-1]['close'])) for i,b in enumerate(bars)]
    atr=wilder(tr,14);rsi=oscillator_series(bars)[-1]['rsi14']
    latest=bars[-1];regime='UNAVAILABLE' if slow[-1] is None else 'BULL' if closes[-1]>fast[-1]>slow[-1] else 'BEAR' if closes[-1]<fast[-1]<slow[-1] else 'NEUTRAL'
    candles=[dict(time=int(b['date'].timestamp()),**{k:b[k] for k in ('open','high','low','close')}) for b in bars]
    line=lambda values:[dict(time=c['time'],value=v) for c,v in zip(candles,values) if v is not None]
    from chart_overlays import overlays
    overlay=overlays(candles,atr[-1],rsi,scripts or {},limit=limit)
    return dict(overlays=overlay,candles=candles[-limit:],ema10=line(ema(closes,10))[-limit:],ema50=line(ema(closes,50))[-limit:],ema20=line(fast)[-limit:],ema200=line(slow)[-limit:],
        volume=[dict(time=c['time'],value=b['volume']) for c,b in zip(candles,bars) if b['volume'] is not None][-limit:],
        status='READY' if len(bars)>=200 else 'INSUFFICIENT EMA200 WARM-UP',
        indicators=dict(EMA20=fast[-1],EMA200=slow[-1],RSI14=rsi,ATR14=atr[-1],
            ATR_percent=atr[-1]/closes[-1]*100 if atr[-1] is not None else None,regime=regime),
        asof=latest['date'].isoformat(),bars_loaded=len(bars))


def load_chart(item,kite,masters,now,frame,cache,scripts=None,*,months=0,interval='day'):
    resolved=resolve(item,masters,now)
    if resolved['status']!='RESOLVED':return resolved
    row=resolved['instrument']
    if frame not in FRAMES:raise ValueError('Unsupported timeframe')
    if months:
        if frame!='day' or row['provider_symbol']!='NIFTY BANK' or row['segment']!='INDICES':
            raise ValueError('BANKNIFTY daily history required')
        from banknifty.chart import history
        result=history(kite,row['instrument_token'],now,months,interval,cache,scripts)
    else:
        days=450 if frame=='day' else 90 if frame=='60minute' else 60
        start=now-timedelta(days=days);raw=[]
        while start<now:
            end=min(now,start+timedelta(days=450 if frame=='day' else 30))
            raw+=cache('chart-v2:'+row['id']+':'+frame+':'+start.date().isoformat()+':'+end.date().isoformat(),
                lambda start=start,end=end:kite.historical_data(row['instrument_token'],start,end,interval=frame),30)
            start=end
        result=technical(raw,now,frame,scripts)
    quote=kite.quote([row['exchange']+':'+row['provider_symbol']]).get(row['exchange']+':'+row['provider_symbol'],{})
    last=quote.get('last_price');previous=(quote.get('ohlc') or {}).get('close')
    has_options=row['asset_type']=='Equity' and any(r.get('name')==row['provider_symbol'] and r.get('instrument_type') in {'CE','PE'} and str(r.get('expiry') or '')[:10]>=now.date().isoformat() for r in masters)
    from nifty_options_engine.market_session import get_nse_market_session
    session=get_nse_market_session(now)
    from app_time import is_quote_fresh
    quality='FRESH' if is_quote_fresh(quote,120,now) else 'STALE / TIMESTAMP UNAVAILABLE'
    return dict(**result,instrument=row,source='Kite historical OHLC · completed candles',timezone='Asia/Kolkata',
        market_session=session['status'],session_reason=session.get('reason'),
        quote_quality=quality,
        fetched_at=now.isoformat(),last_price=last,day_change_pct=(last/previous-1)*100 if last is not None and previous and previous>0 else None,
        quote_asof=str(quote.get('timestamp') or ''),option_supported=has_options,
        wheel=dict(decision='WAIT',status='WHEEL TECHNICAL OVERLAY',
            reason='Enable Wheel to display its technical filters. Holdings, cash, earnings and executable option strikes are not verified here.'))
