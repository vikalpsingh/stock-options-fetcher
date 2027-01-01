"""Read-only HCredit research. Recommendations never participate in execution."""
from datetime import datetime, date, timedelta
from math import isfinite
from threading import Lock
from nifty_options_engine.market_session import IST
from nifty3.options_analytics import price
from .chart import daily_history, calendar_start
from .movement import percentile
from .market import RATE, SPOT

_lock = Lock()
_history = {}
_iv = {}


def settings(raw):
    raw = raw if isinstance(raw, dict) else {}
    def pick(key, default, allowed):
        v = raw.get(key)
        return v if type(v) in (float, int) and v in allowed else default
    return dict(years=pick('years',2,[1,2,3,5]), benchmark=pick('benchmark',90,[70,80,90,95,99]),
                minutes=pick('minutes',30,[15,30,60]), shock=pick('shock',2,[1,2,3,5]),
                tolerance=pick('tolerance',0,[0,5,10,20]), absorption=pick('absorption',70,[50,70,90]),
                expansion=pick('expansion',.25,[.15,.25,.5]), sharp=pick('sharp',.75,[.6,.75,1]))


def rank(baskets):
    """Equal-weight min-max normalization. Constant dimensions contribute equally."""
    rows = {}
    for key,c in baskets.items():
        a = c.get('conservative') or {}
        values = [a.get('net'),a.get('risk'),c.get('pop'),c.get('margin')]
        if c.get('eligible') and all(type(x) in (int,float) and isfinite(x) for x in values):
            profit,loss,pop,margin = values
            if min(profit,loss,margin)>0 and 0<=pop<=100:
                rows[key] = (profit,-loss,pop,-margin)
    scores = dict.fromkeys(rows,0)
    for i,column in enumerate(zip(*rows.values())):
        low,high = min(column),max(column)
        for key,row in rows.items():
            scores[key] += 25*((row[i]-low)/(high-low) if high>low else 1)
    return sorted(scores,key=lambda k:(-scores[k],-rows[k][1],-rows[k][3]))


def gaps(bars,day,lookback):
    start = calendar_start(day,lookback*12)
    prior = [b for b in bars if b['date'].date()<day]
    sample = [(b['date'].date(),100*abs(b['open']-a['close'])/a['close'])
              for a,b in zip(prior,prior[1:]) if b['date'].date()>=start
              and a['close']>0 and b['open']>0 and isfinite(b['open']+a['close'])]
    if len(sample)<180*lookback:
        return {}
    values = sorted(v for _,v in sample)
    return dict(values=values,start=str(sample[0][0]),end=str(sample[-1][0]),count=len(values),
                levels={p:percentile(values,p) for p in (50,70,80,90,95,99)})


def opening(bars,now,start,minutes,tolerance,previous):
    end = start+timedelta(minutes=minutes)
    step = timedelta(minutes=5)
    candles = {b['time']:b for b in bars if start.timestamp()<=b['time']<=(now-step).timestamp()}
    rows = [candles[k] for k in sorted(candles)]
    touched = any(b['low']<=previous<=b['high'] for b in rows) if previous else None
    if now<end:
        return dict(status='Forming',touched=touched)
    if any((start+i*step).timestamp() not in candles for i in range(int((now-start)/step))):
        return dict(status='Unavailable')
    base = rows[:minutes//5]
    hi,lo = max(b['high'] for b in base),min(b['low'] for b in base)
    after = rows[len(base):]
    directions = [1 if b['close']>hi+tolerance else -1 if b['close']<lo-tolerance else 0 for b in after]
    status = 'Inside range'
    if directions and directions[-1]:
        status = 'Unconfirmed'
        if len(directions)>1 and directions[-2]==directions[-1]:
            status = 'Bullish breakout' if directions[-1]>0 else 'Bearish breakout'
    elif any(directions):
        status = 'Returned to range'
    elif any(b['high']>hi+tolerance or b['low']<lo-tolerance for b in after):
        status = 'False breakout'
    return dict(status=status,high=hi,low=lo,touched=touched,width=hi-lo)


def iv_changes(key,now,iv,previous):
    # Only observed same-expiry ATM samples. No VIX substitution or interpolated history.
    if not iv or not isfinite(iv) or iv<=0:
        return {}
    with _lock:
        for old in list(_iv):
            if old[1]<str(now.date()):
                del _iv[old]
        series = _iv.setdefault(key,{})
        series[now.replace(second=0,microsecond=0)] = iv
        def change(at):
            t = min(series,key=lambda x:abs((x-at).total_seconds()))
            return iv-series[t] if abs((t-at).total_seconds())<=90 else None
        result = dict(current=iv,m15=change(now-timedelta(minutes=15)),m30=change(now-timedelta(minutes=30)))
        if previous:
            result['previous'] = change(datetime.fromisoformat(previous+'T15:29:00').replace(tzinfo=IST))
        return result


def stress(c,m,points,shock):
    a = c.get('conservative')
    if not a or not points or a['risk']<=0:
        return {}
    spot = m['spot']
    forward = (m.get('forward') or {}).get('price')
    nxt = m['session'].get('next_trading_date')
    days = (date.fromisoformat(m['expiry'])-date.fromisoformat(nxt)).days if nxt else -1
    legs = c['legs']
    ready = forward and days>=0 and all(l.get('iv') and l['iv']>0 for l in legs)
    rows = []
    for sign,bump in [(0,0),(1,0),(-1,0),(1,shock),(-1,shock)]:
        s = spot+sign*points
        expiry = model = a['net']
        for leg in legs:
            k,kind = leg['strike'],leg['option_type']
            qty = leg['quantity']*(1 if leg['transaction_type']=='BUY' else -1)
            expiry += qty*max(0,(s-k)*(1 if kind=='CE' else -1))
            if ready:
                model += qty*price(forward*s/spot,k,(days if sign else m['dte'])/365,RATE,(leg['iv']+bump)/100,kind)
        rows.append(dict(sign=sign,bump=bump,spot=s,expiry=expiry,mtm=model if ready else None,
                         consumed=100*max(0,-model)/a['risk'] if ready else None,
                         cushion=min(s-a['lower'],a['upper']-s),
                         hedge=min(s-legs[0]['strike'],legs[2]['strike']-s),
                         short=min(s-legs[1]['strike'],legs[3]['strike']-s)))
    worst = min(r['mtm'] for r in rows[1:]) if ready else None
    return dict(rows=rows,worst=worst,stop=a['stop'],risk=a['risk'],ratio=100*points/a['width'],
                breach=any(r['hedge']<=0 for r in rows))


def decide(info,c,test,alternatives):
    def result(action,why,key=None):
        return dict(action=action,reason=why,suggested=key)
    status = info['range']['status']
    change = info['iv'].get('m15')
    rank_pct = info.get('rank')
    absorbed = info.get('absorbed')
    cfg = info['config']
    if not info['live']:
        return result('INSUFFICIENT DATA','Wait for fresh regular-session prices.')
    if not c.get('conservative') or not c.get('margin') or not info['iv'].get('current'):
        return result('INSUFFICIENT DATA','Refresh option prices, expiry IV and margin.')
    if not c.get('eligible'):
        return result('NO TRADE',' · '.join(c.get('blocks',[])[:3]) or 'Basket failed entry checks.')
    if rank_pct is not None and rank_pct>=95 and absorbed is not None and absorbed<0:
        return result('NO TRADE','Extreme gap expanding. Avoid a neutral entry.')
    if status in ('Bullish breakout','Bearish breakout'):
        return result('NO TRADE',status+' confirmed by two closes. Wait for price to return inside the range.')
    if change is not None and change>=cfg['sharp']:
        return result('NO TRADE','Sharp IV expansion. Reassess when volatility stabilises.')
    if status=='Forming':
        return result('WAIT','Let the opening range finish.')
    if rank_pct is None or status=='Unavailable' or change is None or test.get('worst') is None:
        return result('INSUFFICIENT DATA','Need gap history, completed candles, 15-minute IV history and stress pricing.')
    if status!='Inside range' or change>=cfg['expansion']:
        return result('WAIT','Wait for containment inside the range and stable IV.')
    if rank_pct>=70 and (absorbed is None or absorbed<cfg['absorption']):
        return result('WAIT','Wait for at least '+str(cfg['absorption'])+'% gap absorption.')
    if test['worst']<=-test['stop'] or test['breach']:
        if alternatives:
            return result('CHANGE STRIKE','Compare an eligible basket inside the stress budget.',alternatives[0])
        return result('NO TRADE','Overnight scenario reaches a hedge or planned loss trigger.')
    if (alternatives and c.get('hcredit',{}).get('method')==1
            and (c['conservative'].get('ratio') or 0)<1):
        return result('CHANGE STRIKE','Compare the condor with a better planned target-to-stop ratio.',alternatives[0])
    return result('TRADE','Contained range, stable or falling IV and acceptable stress. Review the quoted basket.')


def active_assessment(row,book,m,now,points,shock):
    from .journal import mark
    v = mark(row,book,now)
    action = 'REVIEW RISK'
    test = {}
    if v['asof'] and v['state']=='OPEN' and not v['exiting'] and not v['incomplete']:
        if v['expiry']==m['expiry'] and len(v['strikes'])==4 and not row.get('exit_legs'):
            legs = row['preview']['legs']
            legs = sorted(legs,key=lambda l:(l['option_type']=='CE',l['transaction_type']=='SELL'))
            legs = [dict(l,iv=m['chain'].get(l['tradingsymbol'],{}).get('iv')) for l in legs]
            net = v['locked_profit']
            offset = net/legs[0]['quantity']
            a = dict(net=net,risk=v['locked_loss'],stop=v['loss_trigger'],width=v['hcredit']['width'],
                     lower=legs[1]['strike']-offset,upper=legs[3]['strike']+offset)
            test = stress(dict(conservative=a,legs=legs),m,points,shock)
        if v['loss_trigger'] and v['net'] is not None and v['net']<=-v['loss_trigger']:
            action = 'CLOSE BASKET'
        elif v['reached']:
            action = 'BOOK PROFIT'
        elif v['action'] in ('Expiry exit due','Holding period complete'):
            action = 'TIME EXIT DUE'
        elif (v['action']=='Hold' and test.get('worst') is not None and test['stop']
              and test['worst']>-test['stop'] and not test['breach']):
            action = 'HOLD'
    return dict(action=action,stress=test)


def assess(m,report,p,raw,kite,book,cache,now,active,*,spot_key=SPOT):
    cfg = settings(raw)
    session = m['session']
    live = bool(session['regular_session_open'] and m['quality']=='LIVE' and not m.get('research'))
    now = now.astimezone(IST)
    q = book.get(spot_key,{})
    ohlc = q.get('ohlc') or {}
    close,op = ohlc.get('close'),ohlc.get('open')
    day = now.date()
    token = q.get('instrument_token')
    sample = {}
    if token:
        key = (token,day,cfg['years'])
        with _lock:
            sample = _history.get(key,{})
        force = isinstance(raw,dict) and raw.get('recalculate') is True
        if not sample or force:
            try:
                source = (lambda k,f,t:f()) if force else cache
                bars = daily_history(kite,token,now,12*cfg['years'],source,7)
                sample = gaps(bars,day,cfg['years'])
                with _lock:
                    for old in list(_history):
                        if old[1]!=day:
                            del _history[old]
                    if sample:
                        _history[key] = sample
            except Exception:
                sample = {}
    info = dict(config=cfg,live=live,session=session['status'],previous=close,opening=op,
                history={k:v for k,v in sample.items() if k!='values'},asof=m['asof'])
    if op and close and min(op,close)>0:
        gap = op-close
        percent = 100*gap/close
        info.update(gap=gap,percent=percent,absorbed=100*(1-(m['spot']-close)/gap) if abs(gap)>=.05 else None)
        if sample:
            info['rank'] = 100*sum(x<=abs(percent) for x in sample['values'])/sample['count']
    points = m['spot']*sample['levels'][cfg['benchmark']]/100 if sample else None
    info['points'] = points
    info['range'] = dict(status='Unavailable')
    if session.get('open_time'):
        start = datetime.fromisoformat(str(day)+'T'+session['open_time']).replace(tzinfo=IST)
        until = min(now,datetime.fromisoformat(str(day)+'T'+session['close_time']).replace(tzinfo=IST))
        info['range'] = opening(m['frames'].get('5minute',{}).get('bars',[]),until,start,
                                cfg['minutes'],cfg['tolerance'],close)
    if info['range']['status']=='Inside range':
        r = info['range']
        if not r['low']-cfg['tolerance']<=m['spot']<=r['high']+cfg['tolerance']:
            r['status'] = 'Unconfirmed'
    info['iv'] = iv_changes((m['underlying'],m['expiry']),now,m['iv'],session.get('last_trading_date')) if live else {}
    if report is None:
        return info
    candidates = report['candidates']
    flies = {key:report['alternatives'].get(key,candidates[index]) for key,index in [('hourly',4),('4',4),('1',1)]}
    for i in (5,6,7):
        if len(candidates)>i:
            flies[str(i)] = candidates[i]
    selection = candidates[p['method']]
    order = rank(flies) if live else []
    info['card_order'] = order
    info['best'] = order[0] if order else None
    info['vix'] = m.get('vix')
    info['stress'] = stress(selection,m,points,cfg['shock'])
    info['alternatives'] = {k:stress(c,m,points,cfg['shock']) for k,c in flies.items()}
    suitable = [k for k in order if (t:=info['alternatives'][k]).get('worst') is not None
                and not t['breach'] and t['worst']>-t['stop']]
    if p['method']==1:
        suitable = [k for k in suitable if k in ('5','6','7')]
        suitable.sort(key=lambda k: flies[k]['conservative']['ratio']<1)
        t=info['stress']
        if t.get('worst') is not None and not t['breach'] and t['worst']>-t['stop']:
            suitable=[k for k in suitable if flies[k]['conservative']['ratio']>=1
                      and flies[k]['conservative']['ratio']>(selection['conservative']['ratio'] or 0)]
    info.update(decide(info,selection,info['stress'],suitable))
    info['positions'] = {}
    for row in active:
        if row['preview'].get('hcredit'):
            try:
                info['positions'][row['id']] = active_assessment(row,book,m,now,points,cfg['shock'])
            except (KeyError,ValueError,TypeError,ArithmeticError):
                info['positions'][row['id']] = dict(action='REVIEW RISK',stress={})
    return info
