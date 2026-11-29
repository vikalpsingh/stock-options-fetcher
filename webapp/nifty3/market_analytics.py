"""Read-only full-quote enrichment; market observation time is never retrieval time."""
from datetime import datetime, timedelta, time
from math import exp, isfinite
from statistics import median
from zoneinfo import ZoneInfo
import json
from .options_analytics import analytics, combine
from nifty_options_engine.directional_trend import timestamp

IST=ZoneInfo('Asia/Kolkata')


def quote_quality(q, now, live):
    at=timestamp(q['timestamp'])
    age=(now-at).total_seconds()
    if age < -2 or live and age>15:raise ValueError('Stale or future exchange quote')
    if q.get('last_trade_time') and timestamp(q['last_trade_time'])>at+timedelta(seconds=2):
        raise ValueError('Inconsistent last-trade timestamp')
    return at, 'LIVE' if live else 'LAST_COMPLETED'


def midpoint(q,now,live):
    at,quality=quote_quality(q,now,live)
    bid=q['depth']['buy'][0];ask=q['depth']['sell'][0]
    b=float(bid['price']);a=float(ask['price'])
    if not all(isfinite(x) and x>0 for x in (a,b,float(bid['quantity']),float(ask['quantity']))) or b>a:
        raise ValueError('No positive uncrossed market depth')
    return b,a,at,quality


def resolve_expiry_forward(expiry, options, futures, quotes, now, live, rate, years, spot):
    matching=[f for f in futures if str(f['expiry'])[:10]==expiry]
    for f in matching:
        try:
            q=quotes['NFO:'+f['tradingsymbol']];b,a,at,quality=midpoint(q,now,live)
            return dict(price=(a+b)/2,source=f['tradingsymbol'],asof=at.isoformat(),quality=quality)
        except (KeyError,ValueError,IndexError,TypeError):pass
    pairs=[]
    strikes=sorted({float(o['strike']) for o in options},key=lambda k:abs(k-spot))[:5]
    for k in strikes:
        try:
            ce=next(o for o in options if float(o['strike'])==k and o['instrument_type']=='CE')
            pe=next(o for o in options if float(o['strike'])==k and o['instrument_type']=='PE')
            cb,ca,ct,_=midpoint(quotes['NFO:'+ce['tradingsymbol']],now,live)
            pb,pa,pt,_=midpoint(quotes['NFO:'+pe['tradingsymbol']],now,live)
            if abs((ct-pt).total_seconds())>2:continue
            if (ca-cb)/((ca+cb)/2)>.1 or (pa-pb)/((pa+pb)/2)>.1:continue
            pair_years=(datetime.combine(datetime.fromisoformat(expiry).date(),time(15,30),IST)-min(ct,pt)).total_seconds()/(365*86400)
            if pair_years<=0:continue
            pairs.append((k+exp(rate*pair_years)*((ca+cb-pb-pa)/2),min(ct,pt)))
        except (StopIteration,KeyError,ValueError,IndexError,TypeError):continue
    if not pairs:raise ValueError('Missing matching-expiry future or synchronized liquid ATM CE/PE')
    value=median(p[0] for p in pairs)
    if value<=0 or max(abs(p[0]/value-1) for p in pairs)>.002:
        raise ValueError('Inconsistent synthetic forwards')
    return dict(price=value,source='SYNTHETIC_PARITY_MEDIAN',asof=min(p[1] for p in pairs).isoformat(),quality='LIVE' if live else 'LAST_COMPLETED')


def iv_history(repo,account,expiry,current):
    """Idempotent exchange-time observations, isolated by account and expiry."""
    with repo.connect() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS nifty3_expiry_iv_history(
            account TEXT, expiry TEXT, observed_at TEXT, payload TEXT,
            PRIMARY KEY(account,expiry,observed_at))''')
        c.execute('INSERT OR IGNORE INTO nifty3_expiry_iv_history VALUES(?,?,?,?)',
                  (account,expiry,current['asof'],json.dumps(current,allow_nan=False)))
        rows=[json.loads(r[0]) for r in c.execute('SELECT payload FROM nifty3_expiry_iv_history WHERE account=? AND expiry=? AND observed_at<=? ORDER BY observed_at DESC LIMIT 500',
                                               (account,expiry,current['asof']))]
    at=timestamp(current['asof'])
    changes={}
    for minutes in (5,15,60):
        candidates=[r for r in rows if timestamp(r['asof']).date()==at.date() and r['atm_strike']==current['atm_strike']
                    and 0 <= (at-timedelta(minutes=minutes)-timestamp(r['asof'])).total_seconds() <= 90]
        changes['change_'+str(minutes)+'m']=current['atm_iv']-candidates[0]['atm_iv'] if candidates else None
    changes['acceleration']=None
    # Two comparable five-minute slopes; never bridge a strike switch/overnight.
    prior=[r for r in rows if r['atm_strike']==current['atm_strike'] and timestamp(r['asof']).date()==at.date()
           and 0 <= (at-timedelta(minutes=10)-timestamp(r['asof'])).total_seconds() <= 90]
    if changes['change_5m'] is not None and prior:
        changes['acceleration']=(2*changes['change_5m']-(current['atm_iv']-prior[0]['atm_iv']))/25
    return changes


def futures_metrics(q,bars,now,live):
    at,quality=quote_quality(q,now,live)
    day=at.astimezone(IST).date();start=datetime.combine(day,time(9,15),IST)
    rows={timestamp(b['date']):b for b in bars if timestamp(b['date']).date()==day and timestamp(b['date'])+timedelta(minutes=5)<=min(now,at)}
    expected=[start+timedelta(minutes=m) for m in (0,5,10)]
    if any(t not in rows for t in expected):raise ValueError('Incomplete 09:15–09:30 opening range')
    if at<start+timedelta(minutes=30):raise ValueError('Insufficient completed candles after opening range')
    ordered=[rows[t] for t in sorted(rows) if t>=start]
    if len(ordered)<6 or any(b-a!=timedelta(minutes=5) for a,b in zip(sorted(rows),sorted(rows)[1:])):
        raise ValueError('Missing current-session futures candles')
    for b in ordered:
        if not all(isfinite(float(b[k])) and float(b[k])>0 for k in ('high','low','close','volume')) or not b['low']<=b['close']<=b['high']:
            raise ValueError('Invalid futures OHLC/volume')
    ltp=float(q['last_price']);volume=float(q.get('volume',0));vwap=float(q.get('average_price') or 0)
    if not isfinite(ltp) or ltp<=0 or volume<=0:raise ValueError('Missing futures volume/price')
    source='KITE_AVERAGE_PRICE'
    if not isfinite(vwap) or vwap<=0:
        vwap=sum((b['high']+b['low']+b['close'])/3*b['volume'] for b in ordered)/sum(b['volume'] for b in ordered)
        source='CANDLE_VWAP_APPROXIMATE'
    high=max(rows[t]['high'] for t in expected);low=min(rows[t]['low'] for t in expected)
    last=ordered[-2:]
    regime='BULLISH_BREAKOUT' if all(b['close']>high for b in last) else 'BEARISH_BREAKDOWN' if all(b['close']<low for b in last) else 'INSIDE_RANGE' if all(low<=b['close']<=high for b in last) else 'UNCONFIRMED'
    return dict(ltp=ltp,vwap=vwap,confirmation_closes=[b['close'] for b in last],distance_pct=100*(ltp-vwap)/vwap,opening_high=high,opening_low=low,
                opening_width=high-low,regime=regime,source=source,quality=quality,asof=at.isoformat())


def collect(kite,context,basket,now,repo=None,account=None):
    result=dict(expiry_iv=None,futures=None,greeks=None,legs=[],diagnostics=[])
    c=basket['config'];expiry=c['expiry'];live=context['market_session']['status']=='MARKET_OPEN'
    master=context.get('instruments',[])
    options=[m for m in master if m.get('name')=='NIFTY' and str(m.get('expiry'))[:10]==expiry and m.get('instrument_type') in {'CE','PE'}]
    futures=sorted([m for m in master if m.get('name')=='NIFTY' and m.get('instrument_type')=='FUT' and str(m['expiry'])[:10]>=now.date().isoformat()],key=lambda m:str(m['expiry']))
    strikes=sorted({float(m['strike']) for m in options},key=lambda k:abs(k-context['spot']))[:5]
    needed=[m for m in options if float(m['strike']) in strikes or m['tradingsymbol'] in {l['symbol'] for l in basket['legs']}]+futures[:1]+[f for f in futures if str(f['expiry'])[:10]==expiry]
    try:quotes=kite.quote(sorted({'NFO:'+m['tradingsymbol'] for m in needed}))
    except Exception as exc:
        result['diagnostics'].append('Full market quotes unavailable: '+type(exc).__name__);return result
    if futures:
        try:
            f=futures[0];q=quotes['NFO:'+f['tradingsymbol']];at=timestamp(q['timestamp'])
            bars=kite.historical_data(f['instrument_token'],datetime.combine(at.date(),time(9,15),IST),at,interval='5minute')
            result['futures']=dict(symbol=f['tradingsymbol'],**futures_metrics(q,bars,now,live))
        except (KeyError,ValueError,TypeError,IndexError) as exc:result['diagnostics'].append('Futures: '+str(exc))
        except Exception as exc:result['diagnostics'].append('Futures history unavailable: '+type(exc).__name__)
    else:result['diagnostics'].append('Missing NIFTY futures in instrument master')
    try:
        rate=float(c.get('analytics_rate_pct'))/100;rate_day=datetime.fromisoformat(c['analytics_rate_date']).date()
        if not isfinite(rate) or not 0<=rate<=.25 or not 0<=(now.date()-rate_day).days<=31:raise ValueError()
    except (ValueError,TypeError,KeyError):
        result['diagnostics'].append('Configure a dated INR risk-free rate (at most 31 days old)');return result
    try:
        forward=resolve_expiry_forward(expiry,options,futures,quotes,now,live,rate,
            (datetime.combine(datetime.fromisoformat(expiry).date(),time(15,30),IST)-now).total_seconds()/(365*86400),context['spot'])
        at=timestamp(forward['asof']);years=(datetime.combine(datetime.fromisoformat(expiry).date(),time(15,30),IST)-at).total_seconds()/(365*86400)
        if years<=0:raise ValueError('Expired contract')
        def option(m):
            b,a,qt,quality=midpoint(quotes['NFO:'+m['tradingsymbol']],now,live)
            if abs((qt-at).total_seconds())>2:raise ValueError('Option and forward are not synchronized')
            return dict(analytics(forward['price'],float(m['strike']),years,rate,b,a,m['instrument_type']),quality=quality,asof=qt.isoformat())
        for leg in basket['legs']:
            try:
                m=next(m for m in options if m['tradingsymbol']==leg['symbol'])
                if leg['quantity']%int(m['lot_size']):raise ValueError('Quantity does not match instrument lot size')
                result['legs'].append(dict(leg,analytics=option(m)))
            except (ValueError,KeyError,StopIteration,IndexError,TypeError) as exc:
                result['diagnostics'].append(leg['symbol']+': '+str(exc))
        if len(result['legs'])==len(basket['legs']):
            result['greeks']=combine(result['legs'],forward['price'],years,rate,float(basket.get('estimated_costs') or 0))
        strike=min({float(m['strike']) for m in options},key=lambda k:abs(k-forward['price']))
        ce=option(next(m for m in options if float(m['strike'])==strike and m['instrument_type']=='CE'))
        pe=option(next(m for m in options if float(m['strike'])==strike and m['instrument_type']=='PE'))
        iv=dict(expiry=expiry,forward=forward,atm_strike=strike,atm_call_iv=ce['iv_pct'],atm_put_iv=pe['iv_pct'],
                atm_iv=(ce['iv_pct']+pe['iv_pct'])/2,asof=at.isoformat(),quality=forward['quality'],rate_pct=rate*100,rate_date=c['analytics_rate_date'])
        iv.update(iv_history(repo,account,expiry,iv) if repo is not None else {})
        result['expiry_iv']=iv
    except (ValueError,KeyError,TypeError,IndexError,StopIteration) as exc:result['diagnostics'].append('Expiry analytics: '+str(exc))
    return result
