"""BANKNIFTY research inputs. Never authorize execution or substitute NIFTY values."""
import json
import os
import re
from datetime import datetime, timedelta
from math import isfinite, log, sqrt
from pathlib import Path
from statistics import stdev

from app_time import get_quote_age_seconds
from chart_data import technical
from nifty_options_engine.directional_market import historical
from nifty_options_engine.directional_trend import DirectionalDataError, daily_indicators, settings, timestamp
from .market import quotes


def valid_quote(q, session, now):
    if session['regular_session_open']:
        age = get_quote_age_seconds(q, now)
        return age is not None and -1 <= age <= 15
    return bool(session['last_trading_date'] and str(q.get('timestamp'))[:10] == session['last_trading_date'])


def weights(source, session):
    """Trusted server reference only. Never use uncapped free-float or the five-bank sample."""
    if not source or source.get('index') != 'NIFTY BANK' or source.get('verified') is not True:
        return {}
    if not source.get('source') or not source.get('asof') or source['asof'] != session['last_trading_date']:
        return {}
    rows = source.get('constituents', {})
    if len(rows) < 5 or any(not re.fullmatch('[A-Z0-9&-]+', s) or
                            r.get('sector') not in ('Private','PSU','Other') or
                            type(r.get('weight')) not in (float,int) or not 0 < r['weight'] < 100
                            for s,r in rows.items()):
        return {}
    return rows if abs(sum(r['weight'] for r in rows.values())-100) <= .05 else {}


def bank_breadth(kite, session, clock, cache):
    now = clock()
    path = os.getenv('BANKNIFTY_WEIGHTS_FILE')
    if not path:
        return dict(error='Verified BANKNIFTY weights unavailable')
    source = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    rows = weights(source, session)
    if not rows:
        return dict(error='Incomplete, stale or unverified BANKNIFTY weights')
    # Cache daily EMA inputs independently of short-lived price quotes.
    tokens = quotes(kite, ['NSE:'+s for s in rows])
    averages = {}
    for s in rows:
        token = tokens.get('NSE:'+s, {}).get('instrument_token')
        if not token:
            continue
        def average():
            raw = historical(kite, token, now-timedelta(days=90), now, 'day')
            bars = technical(raw,now,'day')
            if bars.get('bars_loaded',0)>=20 and bars['asof'][:10]==session['last_trading_date']:
                return bars['indicators']['EMA20']
        try:
            averages[s] = cache(f"bn:ema:{token}:{session['last_trading_date']}",average,3600)
        except Exception:
            continue
    book = quotes(kite, ['NSE:'+s for s in rows])
    result = breadth(rows, book, averages, session, clock())
    return dict(result, source=source['source'], asof=source['asof'])


def breadth(rows, book, averages, session, now):
    moves = {}
    up = down = above = vwap = 0
    sectors = {}
    for s,r in rows.items():
        q = book.get('NSE:'+s,{})
        price,close = q.get('last_price'), (q.get('ohlc') or {}).get('close')
        if not valid_quote(q,session,now) or not all(v and isfinite(v) and v>0 for v in (price,close)):
            return dict(error='Missing or stale bank quote · '+s)
        weight = r['weight']
        up += weight if price>close else 0
        down += weight if price<close else 0
        if above is not None:
            above = None if not averages.get(s) else above + (weight if price>averages[s] else 0)
        if vwap is not None:
            avg = q.get('average_price')
            vwap = None if not avg or avg<=0 or not q.get('volume',0)>0 else vwap+(weight if price>avg else 0)
        moves[s] = weight*(price/close-1)
        sectors[r['sector']] = sectors.get(r['sector'],0)+moves[s]
    ordered = sorted(moves.items(), key=lambda item:item[1])
    return dict(up=up,down=down,above=above,vwap=vwap,sectors=sectors,
                positive=sum(v for v in moves.values() if v>0),negative=sum(v for v in moves.values() if v<0),
                leaders=[p for p in reversed(ordered) if p[1]>0][:3],
                laggards=[p for p in ordered if p[1]<0][:3],
                observed=min(str(book['NSE:'+s]['timestamp']) for s in rows))


def trends(m, now, config):
    session = m['session']
    live = session['regular_session_open']
    last = session['last_trading_date']
    day = now.date().isoformat() if live else last
    frames = {}
    for key,limit in [('day',0),('60minute',7500),('15minute',2100),('5minute',900)]:
        f = m['frames'].get(key,{})
        at = f.get('asof')
        v = f.get('values',{})
        valid = bool(at and at[:10]==(day if limit else last) and
                     (not live or not limit or {'60minute':3600,'15minute':900,'5minute':300}[key]
                      <= (now-timestamp(at)).total_seconds() <= limit))
        frames[key] = dict(asof=at, bias=f.get('bias') if valid else 'MISSING', adx=v.get('adx14'),
                           status=('Completed' if key=='day' else 'Current' if live else 'Last session') if valid else 'Unavailable')
    bars = [dict(b,date=datetime.fromtimestamp(b['time'],now.tzinfo))
            for b in m['frames'].get('day',{}).get('bars',[])]
    try:
        history = daily_indicators(bars, settings(config))
    except DirectionalDataError:
        history = []
    data = dict(frames=frames, history=history, daily={}, levels={}, volatility='UNKNOWN')
    if not history or frames['day']['bias']=='MISSING' or history[-1]['date']!=last:
        return data
    d = dict(history[-1])
    closes = [b['close'] for b in bars[-21:]]
    d.update(ema50=bars[-1].get('e50'),ema200=bars[-1].get('e200') if len(bars)>=200 else None,
             rsi=m['frames']['day']['values'].get('RSI14'),
             realized=100*sqrt(252)*stdev(log(b/a) for a,b in zip(closes,closes[1:])))
    if len(history)>5 and history[-6]['atr14']>0:
        d['atr_change'] = 100*(d['atr14']/history[-6]['atr14']-1)
        data['volatility'] = 'EXPANDING' if d['atr_change']>=15 else 'COMPRESSING' if d['atr_change']<=-15 else 'STABLE'
    data['daily'] = d
    reference = now.date() if live else bars[-1]['date'].date()
    monday = reference-timedelta(days=reference.weekday())
    previous = [b for b in bars if b['date'].date()<reference]
    week = [b for b in bars if monday-timedelta(days=7)<=b['date'].date()<monday]
    opening = [b for b in m['frames'].get('15minute',{}).get('bars',[])
               if datetime.fromtimestamp(b['time'],now.tzinfo).strftime('%Y-%m-%d %H:%M')==f'{day} 09:15']
    for label,items in [('Previous day',previous[-1:]),('Previous week',week),('20 sessions',bars[-20:]),('Opening 15m',opening)]:
        if items:
            data['levels'][label] = [min(r['low'] for r in items), max(r['high'] for r in items)]
    return data


def mood(t, breadth, m, bands=(40,60)):
    d = t['daily']
    factors = {}
    def add(key, weight, score, at):
        factors[key] = dict(weight=weight, value=max(0,min(100,score)) if score is not None else None, at=at)
    date = d.get('date')
    add('Daily trend',25,50+50*(d['plus_di']-d['minus_di'])/max(.001,d['plus_di']+d['minus_di']) if d else None,date)
    add('Bank breadth',25,50+(breadth['up']-breadth['down'])/2 if 'up' in breadth else None,breadth.get('observed'))
    add('IV vs realized',15,50+2*(d['realized']-m['iv']) if d and m.get('iv') else None,m.get('spot_time'))
    add('5-session momentum',15,50+1000*d['return_5d'] if d else None,date)
    vwap = (m.get('futures_metrics') or {}).get('vwap')
    add('Future vs VWAP',10,50+2500*(m['future']/vwap-1) if m.get('future') and vwap else None,m.get('future_time'))
    add('Macro / events',10,None,None)
    usable = [r for r in factors.values() if r['value'] is not None]
    coverage = sum(r['weight'] for r in usable)
    value = sum(r['weight']*r['value'] for r in usable)/coverage if coverage>=50 else None
    band = 'UNAVAILABLE' if value is None else 'FEAR / RISK OFF' if value<bands[0] else 'RISK ON / GREED' if value>bands[1] else 'NEUTRAL / TRANSITION'
    return dict(value=value,band=band,coverage=coverage,factors=factors)
