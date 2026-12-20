"""NIFTY 50-specific inputs for the shared index desk."""
from datetime import date, timedelta
from math import isfinite, sqrt
from app_time import get_quote_age_seconds
from nifty_options_engine.market_session import get_nse_market_session
from nifty3.capital import finite

VIX='NSE:INDIA VIX'


def contracts(master,today,expiry=None):
    options={}
    futures=[]
    for row in master:
        if row.get('name')!='NIFTY' or row.get('exchange')!='NFO' or not row.get('instrument_token'):
            continue
        try:
            day=date.fromisoformat(str(row['expiry'])[:10])
        except (KeyError,ValueError):
            continue
        # No same-day entries. Listed dates already reflect exchange holiday shifts.
        if day<=today or not row.get('tradingsymbol'):
            continue
        key=day.isoformat()
        if row.get('instrument_type')=='FUT':
            futures.append(dict(row,expiry=key))
        elif row.get('instrument_type') in ('CE','PE') and all(
                (finite(row.get(k)) or 0)>0 for k in ('strike','tick_size','lot_size')):
            options.setdefault(key,[]).append(dict(row,expiry=key))
    dates={day:(date.fromisoformat(day)-today).days for day in sorted(options)}
    if not dates:
        raise ValueError('No listed future NIFTY options. Refresh the NFO master.')
    selected=expiry or min(dates,key=lambda key:(abs(dates[key]-28),-dates[key]))
    if selected not in dates:
        raise ValueError('Choose a listed NIFTY expiry.')
    rows=options[selected]
    for fields in [('instrument_type','strike'),('tradingsymbol',),('instrument_token',)]:
        if len({tuple(row[k] for k in fields) for row in rows})!=len(rows):
            raise ValueError('Ambiguous NIFTY option listing.')
    return dates,selected,rows,sorted(futures,key=lambda r:r['expiry'])


def weights(source,now):
    """Accept only a server-supplied dated index file. Never proxy with equal weights."""
    if not isinstance(source,dict) or not source.get('source'):
        return {}
    session=get_nse_market_session(now)
    if not source.get('asof') or source['asof'] not in (session['last_trading_date'],now.date().isoformat()):
        return {}
    rows=source.get('constituents')
    if not isinstance(rows,dict) or len(rows)!=50:
        return {}
    if any(not isinstance(symbol,str) or not symbol.strip() or ':' in symbol for symbol in rows):
        return {}
    if any(not isinstance(v,dict) or not isinstance(v.get('sector'),str) or not v.get('sector') or (finite(v.get('weight')) or 0)<=0 for v in rows.values()):
        return {}
    if abs(sum(float(v['weight']) for v in rows.values())-100)>.15:
        return {}
    return rows


def evidence(m,book,now,source):
    rows=weights(source,now)
    breadth=m['breadth']
    sectors={}
    advances=declines=0
    contributions={}
    for symbol,row in rows.items():
        change=breadth.get(symbol)
        if change is None or not isfinite(change):
            continue
        weight=float(row['weight'])
        if change>0:
            advances+=weight
        elif change<0:
            declines+=weight
        contributions[symbol]=weight*change/100
        sector=row['sector']
        sectors[sector]=sectors.get(sector,0)+contributions[symbol]
    q=book.get(VIX,{})
    age=get_quote_age_seconds(q,now)
    live=m['session']['regular_session_open']
    when=str(q.get('timestamp') or q.get('last_trade_time') or '')
    valid=(age is not None and -1<=age<=15) if live else when[:10]==m['session']['last_trading_date']
    vix=finite(q.get('last_price')) if valid else None
    m['vix']=vix if vix and vix>0 else None
    if not live and m['spot_time'][:10]!=m['session']['last_trading_date']:
        m.update(iv=None,move=None,straddle=None,quality='STALE')
    m['vix_time']=when
    m['daily']=m['spot']*m['vix']/100/sqrt(252) if m['vix'] and m['quality'] in ('LIVE','HISTORICAL') else None
    m['weights']=dict(count=len(contributions),asof=source.get('asof') if rows else None,
        source=source.get('source') if rows else None,positive=advances,negative=declines,
        contributions=contributions,sectors=sectors)
    w=m['weights']
    w['drivers']=[dict(symbol=s,weight=float(rows[s]['weight']),change=breadth[s],impact=impact)
                  for s,impact in sorted(contributions.items(),key=lambda item:(-abs(item[1]),item[0]))
                  if impact][:5]
    if len(contributions)==50:
        net=sum(contributions.values())
        # Advisory research thresholds only. Flat weight counts toward neither direction.
        side=('PE' if advances>=60 and net>0 else 'CE' if declines>=60 and net<0
              else 'BOTH' if max(advances,declines)<60 and abs(net)<=.25 else None)
        w.update(net=net,side=side,observed=source.get('observed'))
        if live:
            ages=[get_quote_age_seconds(book.get('NSE:'+s,{}),now) for s in contributions]
            if all(age is not None and -1<=age<15 for age in ages):
                w['oldest']=(now-timedelta(seconds=max(ages))).isoformat()
    sessions=0
    day=now.date()
    end=date.fromisoformat(m['expiry'])
    while day<end:
        day+=timedelta(days=1)
        session=get_nse_market_session(now.replace(year=day.year,month=day.month,day=day.day))
        if session['status']=='SESSION_UNKNOWN':
            sessions=None
            break
        sessions+=int(bool(session['open_time']))
    from nifty_options_engine.market_session import calendar_2027
    m['calendar_ready']=bool(calendar_2027())
    m['sessions']=sessions



def completed_periods(rows,now,monthly):
    # A period closes only when no further session can add a candle.
    from nifty_options_engine.directional_trend import timestamp
    def period(d):
        return (d.year,d.month) if monthly else d.isocalendar()[:2]
    boundary=now.date()
    if now.hour>=16:
        session=get_nse_market_session(now)
        if session['next_trading_date']:
            boundary=date.fromisoformat(session['next_trading_date'])
        else:
            boundary+=timedelta(days=1)
    grouped={}
    for row in rows:
        at=timestamp(row['date'])
        key=period(at.date())
        if key>=period(boundary) or at.replace(hour=16)>now:
            continue
        bar=grouped.setdefault(key,dict(row))
        bar.update(date=at,high=max(bar['high'],row['high']),low=min(bar['low'],row['low']),close=row['close'])
    return list(grouped.values())


def long_frames(kite,token,clock,cache):
    from .market import historical,technical,ema,indicators,efficiency,timestamp
    now=clock()
    end=now.replace(hour=0,minute=0,second=0,microsecond=0)
    daily={}
    # Four non-overlapping daily history pages cover more than 200 months.
    for i in range(4):
        begin=end-timedelta(days=1699)
        key=f'np:long:{token}:{begin.date()}:{end.date()}:{now.hour>=16}'
        try:
            rows=cache(key,lambda:historical(kite,token,begin,end,'day'),86400)
        except Exception:
            if not i:
                raise
            break
        if not rows:
            break
        for row in rows:
            day=timestamp(row['date']).date()
            if begin.date()<=day<=end.date():
                bar=dict(date=begin.replace(year=day.year,month=day.month,day=day.day),
                         **{k:float(row[k]) for k in ('open','high','low','close')})
                if day in daily and daily[day]!=bar:
                    raise ValueError('Conflicting NIFTY daily prices')
                daily[day]=bar
        end=begin-timedelta(days=1)
    result={}
    rows=[daily[d] for d in sorted(daily)]
    for name in ('Monthly','Weekly'):
        bars=completed_periods(rows,now,name=='Monthly')
        if bars:
            bars=bars[1:]  # oldest period may start partway through the page
        if len(bars)<100:
            result[name]=dict(bias='Insufficient history',values={},asof=None)
            continue
        series=technical(bars,now,'day')
        stats=indicators(bars,now,960)['values']
        closes=[bar['close'] for bar in bars]
        stats.update(series['indicators'],EMA50=ema(closes,50)[-1],ER5=efficiency(closes,len(closes)-1,5))
        gap=stats['plus_di']-stats['minus_di']
        bias='BULL' if gap>0 and closes[-1]>stats['EMA20'] else 'BEAR' if gap<0 and closes[-1]<stats['EMA20'] else 'MIXED'
        result[name]=dict(bias=bias,values=stats,asof=series['asof'])
    return result


def trend_confirmation(market,side,now):
    """Confirm a scan only. This never changes candidate eligibility or execution."""
    from .market import timestamp
    start=now.replace(hour=0,minute=0,second=0,microsecond=0)
    periods={'Monthly':start.replace(day=1),'Weekly':start-timedelta(days=start.weekday())}
    signals=[]
    for name,boundary in periods.items():
        row=market.get('long_frames',{}).get(name,{})
        bias=row.get('bias')
        if bias not in ('BULL','BEAR','MIXED') or not row.get('asof'):
            return False,name+' direction unavailable · refresh history'
        expected=get_nse_market_session(boundary)['last_trading_date']
        try:
            actual=timestamp(row['asof']).date().isoformat()
        except (TypeError,ValueError):
            actual=None
        if not expected or actual!=expected:
            return False,name+' candle is stale or unverified · expected '+str(expected or 'a verified close')
        signals.append(bias)
    detail='Monthly '+signals[0]+' · Weekly '+signals[1]
    if side=='BOTH':
        if signals!=['MIXED','MIXED']:
            return False,detail+' · Iron Condor needs two mixed longer trends'
        return True,detail+' · Sideways chart and balanced breadth agree'
    desired,opposing=('BULL','BEAR') if side=='PE' else ('BEAR','BULL')
    if opposing in signals:
        return False,detail+' · Longer trend opposes the '+side+' spread'
    if desired not in signals:
        return False,detail+' · No longer trend supports the '+side+' spread'
    return True,detail+' · Chart, scanner and weighted breadth agree'
