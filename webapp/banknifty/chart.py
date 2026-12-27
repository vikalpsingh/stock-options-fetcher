"""BANKNIFTY cash-index research. Only quotes and historical candles are read."""
from calendar import monthrange
from datetime import datetime, timedelta

from nifty_options_engine.market_session import IST, get_nse_market_session
from nifty_options_engine.directional_trend import timestamp, wilder
from .market import SPOT, frames, historical, universe, futures_metrics
from .movement import study, levels, validated

MONTHS = (1, 3, 6, 12, 24, 36, 60)


def calendar_start(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return day.replace(year=year, month=month+1, day=min(day.day, monthrange(year, month+1)[1]))


def daily_history(kite, token, now, months, cache, warmup_days=340):
    """Anchor pages at today so extending a range reuses the shorter query."""
    if months not in MONTHS:
        raise ValueError('Unsupported BANKNIFTY history')
    end = now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    start = calendar_start(end, months) - timedelta(days=warmup_days)
    rows = {}
    while end > start:
        begin = end - timedelta(days=365)
        key = f'chart-bank-v1:{token}:day:{begin.date()}:{end.date()}'
        try:
            chunk = cache(key, lambda: historical(kite, token, begin, end, 'day'),
                          60 if end.date() == now.date() else 86400)
        except Exception:
            if not rows:
                raise
            break
        for row in chunk:
            at = timestamp(row['date']).astimezone(IST)
            if not begin.date() <= at.date() <= end.date():
                continue
            at = at.replace(hour=0, minute=0, second=0, microsecond=0)
            if at.replace(hour=16) > now:
                continue
            bar = dict(date=at, **{k:float(row[k]) for k in ('open','high','low','close')})
            if at in rows and rows[at] != bar:
                raise ValueError('Conflicting daily candles')
            rows[at] = bar
        end = begin
    return [rows[t] for t in sorted(rows)]


def weekly(rows, now):
    weeks = {}
    monday = now.date() - timedelta(days=now.weekday())
    for row in rows:
        day = row['date'].date()
        key = day - timedelta(days=day.weekday())
        if key == monday and (now.weekday() < 4 or now.weekday() == 4 and now.hour < 16):
            continue
        bar = weeks.setdefault(key, dict(row))
        bar.update(high=max(bar['high'],row['high']), low=min(bar['low'],row['low']), close=row['close'])
    return list(weeks.values())


def history(kite, token, now, months, interval, cache, scripts):
    from chart_data import technical
    if interval not in ('day','week') or interval=='week' and months<6:
        raise ValueError('Select daily or weekly history')
    rows = daily_history(kite, token, now, months, cache, 1420 if interval=='week' else 340)
    end = now.date()
    start = calendar_start(end, months)
    dates = [r['date'].date() for r in rows if r['date'].date() >= start]
    incomplete = (not dates or (dates[0]-start).days>7 or (end-dates[-1]).days>7
                  or any((b-a).days>7 for a,b in zip(dates,dates[1:])))
    bars = weekly(rows,now) if interval=='week' else rows
    size = sum(r['date'].date()>=start for r in bars)
    if not size:
        return dict(candles=[], status='DATA INCOMPLETE · No completed candles in range')
    result = technical(bars,now,'day',scripts,limit=size)
    from chart_overlays import hull
    for bar,value in zip(result['candles'],hull([b['close'] for b in result['candles']])):
        bar['hma55']=value
    if incomplete:
        result['status']='DATA INCOMPLETE · available candles only'
    result['interval']=interval
    return result



def describe(frame, weak, strong):
    bars = frame.get('bars', [])
    v = frame.get('values', {})
    if len(bars)<20 or any(v.get(k) is None for k in ('adx14','plus_di','minus_di','RSI14','ATR14')):
        return None
    last = bars[-1]
    adx = v['adx14']
    changes = [sum((b[k]>a[k])-(b[k]<a[k]) for k in ('high','low'))
               for a,b in zip(bars[-3:-1],bars[-2:])]
    bias = 'MIXED'
    if changes==[2,2] and v['plus_di']>v['minus_di'] and last['close']>last['e20']:
        bias='BULL'
    if changes==[-2,-2] and v['plus_di']<v['minus_di'] and last['close']<last['e20']:
        bias='BEAR'
    tr=[max(b['high'],a['close'])-min(b['low'],a['close']) for a,b in zip(bars,bars[1:])]
    atr=wilder(tr,14)
    return dict(asof=frame['asof'], bias=bias, adx=adx, plus=v['plus_di'], minus=v['minus_di'],
                strength='Weak' if adx<weak else 'Strong' if adx>strong else 'Developing',
                structure='HH / HL' if changes==[2,2] else 'LH / LL' if changes==[-2,-2] else 'Mixed',
                ema=[last[k] for k in ('e20','e50','e200')], rsi=v['RSI14'], atr=v['ATR14'],
                atr_pct=100*v['ATR14']/last['close'],
                volatility='Expanding' if atr[-1]>atr[-5] else 'Contracting' if atr[-1]<atr[-5] else 'Stable')


def direction(rows, inside):
    if not all(rows.values()):
        return 'UNCERTAIN'
    votes=[r['bias'] for r in rows.values()]
    mid=rows['15minute']
    if 'BEAR' in votes and 'BULL' in votes:
        return 'UNCERTAIN'
    if inside and mid['strength']=='Weak' and all(v=='MIXED' for v in votes):
        return 'SIDEWAYS'
    side=mid['bias']
    if side!='MIXED' and rows['5minute']['bias']==side and votes.count(side)>=3 and mid['strength']!='Weak':
        return ('STRONG_' if mid['strength']=='Strong' else 'MODERATE_')+side
    return 'UNCERTAIN'


def snapshot(kite, master, token, now, cache, weak=18, strong=25):
    if not 0 < weak < strong < 100:
        raise ValueError('Invalid ADX thresholds')
    series=frames(kite,token,now,cache)
    try:
        _,expiry,contracts,futures=universe(master,now.date())
    except (ValueError,KeyError,TypeError):
        expiry,contracts,futures=None,[],[]
    session=get_nse_market_session(now)
    live=session['status']=='MARKET_OPEN'
    vwap=None
    if futures:
        future=futures[0]
        symbol='NFO:'+future['tradingsymbol']
        try:
            quote=kite.quote([symbol])[symbol]
            raw=cache(f"bn:fut:{future['instrument_token']}:{now.date()}",
                      lambda:historical(kite,future['instrument_token'],now-timedelta(days=6),now,'5minute'),30)
            metrics=futures_metrics(quote,raw,now,live)
            vwap=dict(symbol=symbol,**metrics)
        except Exception:
            pass
    return summarize(series,now,session,expiry,contracts,vwap,weak,strong)


def summarize(series,now,session,expiry,contracts,vwap,weak=18,strong=25):
    """Share completed-candle analysis without refetching the trading snapshot."""
    keys=('day','60minute','15minute','5minute')
    rows={k:describe(series.get(k,{}),weak,strong) for k in keys}
    missing=[k for k in keys if not rows[k]]
    live=session['status']=='MARKET_OPEN'
    daily=series.get('day',{}).get('bars',[])
    five=series.get('5minute',{}).get('bars',[])
    def at(bar):
        return datetime.fromtimestamp(bar['time'],IST)
    day=now.date() if live or not five else at(five[-1]).date()
    monday=day-timedelta(days=day.weekday())
    previous=[b for b in daily if at(b).date()<day]
    week=[b for b in previous if monday-timedelta(days=7)<=at(b).date()<monday]
    today=[b for b in five if at(b).date()==day]
    opening=[b for b in today if at(b).strftime('%H:%M') in ('09:15','09:20','09:25')]
    ranges={}
    for name,bars in [('Prev day',previous[-1:]),('Prev week',week),('Opening',opening if len(opening)==3 else []),
                      ('20 bars',five[-21:-1] if len(five)>20 else [])]:
        if bars and today:
            high=max(b['high'] for b in bars)
            low=min(b['low'] for b in bars)
            b=today[-1]
            state=('Break up' if b['close']>high else 'Break down' if b['close']<low else
                   'High rejected' if b['high']>high else 'Low rejected' if b['low']<low else 'Inside')
            ranges[name]=dict(high=high,low=low,state=state)
    stale=[k for k,seconds in zip(keys,(604800,7500,2100,900))
           if rows[k] and not 0<=(now-timestamp(rows[k]['asof'])).total_seconds()<=seconds]
    trend=direction(rows,ranges.get('20 bars',{}).get('state')=='Inside')
    if live and (stale or not today):
        trend='UNCERTAIN'
    if vwap and timestamp(vwap['asof']).date()!=day:
        vwap=None
    watch={}
    legs=[dict(strike=r['strike'],kind=r['instrument_type']) for r in contracts]
    if legs and daily:
        try:
            end=at(daily[-1]).date()
            history_rows=validated([dict(b,date=at(b)) for b in daily],calendar_start(end,12),end,1)
            watch=levels(study(history_rows,20,80),daily[-1]['close'],contracts)
        except ValueError:
            pass
    incomplete=bool(missing)
    if not watch:
        missing.append('P80 watch')
    if not vwap:
        missing.append('Futures VWAP')
    bounds=ranges.get('20 bars',{})
    return dict(underlying='BANKNIFTY',asof=now.isoformat(),timeframe='15minute',frames=rows,
                direction=trend,levels=ranges,watch=watch,options=legs,expiry=expiry,vwap=vwap,
                missing=missing,stale=stale,freshness='Historical' if not live else 'Stale' if stale or incomplete or not today else 'Live',
                invalidation=bounds.get('low' if trend.endswith('BULL') else 'high') if trend.endswith(('BULL','BEAR')) else None)



def trading_analysis(m, now):
    """Advisory only. Never influence the order coordinator or its approvals."""
    try:
        data=summarize(m['frames'],now,m['session'],m['expiry'],list(m['chain'].values()),
                       m.get('futures_metrics'))
        data['underlying']=m.get('underlying','BANKNIFTY')
        if m.get('research') or m.get('cached'):
            data['freshness']='Historical'
        elif m['quality']!='LIVE':
            data['freshness']='Stale'
        return data
    except (ValueError, TypeError, KeyError, ArithmeticError, IndexError):
        return None


def highlight(m, candidates, now):
    from .engine import directional_side
    data=m.get('intelligence')
    def wait(reason):
        return dict(id=None,reason=reason)
    if m.get('research') or m.get('cached'):
        return wait('Historical quotes · comparison only')
    if not data or data['freshness']!='Live' or m['quality']!='LIVE':
        return wait('Fresh multi-timeframe data required')
    side=directional_side(data['direction'])
    if not side:
        return wait('No confirmed direction')
    if side!=directional_side(m['regime']):
        return wait('Chart and scanner disagree')
    explanation=""
    remaining=15
    if m.get('underlying')=='NIFTY':
        w=m.get('weights',{})
        if w.get('count')!=50 or not w.get('source'):
            return wait('Refresh for all 50 constituent quotes and verified weights')
        try:
            weight_age=(now-timestamp(w['observed'])).total_seconds()
            quote_age=(now-timestamp(w['oldest'])).total_seconds()
        except (KeyError,ValueError,TypeError,AttributeError):
            return wait('Missing constituent or weight timestamps')
        if not (0<=weight_age<900 and -1<=quote_age<15):
            return wait('Weighted breadth expired · rescan')
        remaining=min(900-weight_age,15-quote_age)
        if w.get('side')!=side:
            rule={'PE':'at least 60% advancing weight and positive impact',
                  'CE':'at least 60% declining weight and negative impact',
                  'BOTH':'less than 60% on each side and net impact within ±0.25 pp'}
            return wait('Weighted breadth does not confirm '+data['direction'].replace('_',' ')+
                        ' · Requires '+rule[side])
        from .nifty_plus import trend_confirmation
        confirmed,reason=trend_confirmation(m,side,now)
        if not confirmed:
            return wait(reason)
        explanation=' · '+reason
    eligible=[c for c in candidates[side] if c['eligible'] and c['aligned'] and not c['blocks']]
    if not eligible:
        return wait('No eligible basket in the confirmed direction')
    best=max(eligible,key=lambda c:c['rank'])
    if explanation:
        explanation+=f" · Ranked first of {len(eligible)} eligible in this direction"
    try:
        times=[m['asof'],m['spot_time'],*[leg['asof'] for leg in best['legs']]]
        ages=[(now-timestamp(t)).total_seconds() for t in times]
    except (KeyError, ValueError, TypeError):
        return wait('Missing price timestamps')
    age=max(ages)
    if min(ages)<-1 or age>=15:
        return wait('Quotes expired · scan again')
    return dict(id=best['id'],reason=data['direction'].replace('_',' ')+' · '+best['strategy_type'].replace('_',' ')+explanation,
                valid_ms=int(1000*min(remaining,15-max(0,age))))

