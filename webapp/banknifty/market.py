"""Kite read-only BANKNIFTY snapshot. No VIX substitution."""
from datetime import date, timedelta
from math import sqrt
from statistics import mean
from app_time import get_quote_age_seconds
from chart_data import ema, technical
from nifty_options_engine.directional_market import historical
from nifty_options_engine.directional_trend import efficiency, timestamp
from nifty_options_engine.market_session import get_nse_market_session
from nifty3.readiness import indicators
from nifty3.market_analytics import midpoint, resolve_expiry_forward, futures_metrics
from nifty3.options_analytics import analytics
from nifty3.capital import finite

from .index_spec import BANK, PLUS

SPOT = 'NSE:NIFTY BANK'
SAMPLE = ['HDFCBANK','ICICIBANK','SBIN','AXISBANK','KOTAKBANK']
RATE = .06


def require(condition, message):
    if not condition:
        raise ValueError(message)


def universe(master, today, expiry=None, desk=BANK):
    if desk==PLUS:
        from .nifty_plus import contracts
        return contracts(master,today,expiry)
    options, futures, last = [], [], {}
    confirmed={str(r.get('expiry'))[:10] for r in master if r.get('exchange')=='NFO'
               and r.get('name')=='BANKNIFTY' and r.get('instrument_type')=='FUT'}
    for row in master:
        if row.get('name') != 'BANKNIFTY' or row.get('exchange') != 'NFO' or not row.get('instrument_token'):
            continue
        day = date.fromisoformat(str(row['expiry'])[:10])
        if day <= today:
            continue
        if row['instrument_type']=='FUT':
            futures.append(dict(row,expiry=str(day)))
        elif row['instrument_type'] in ('PE','CE') and (day.day>=22 or str(day) in confirmed) and row.get('strike',0)>0 and row.get('lot_size',0)>0 and row.get('tick_size',0)>0:
            last[day.strftime('%Y-%m')] = max(day,last.get(day.strftime('%Y-%m'),day))
            options.append(dict(row,expiry=str(day)))
    dates = sorted(last.values())
    require(dates,'No listed BANKNIFTY monthly contracts. Refresh NFO instruments.')
    choices = {str(d):(d-today).days for d in dates}
    expiry = expiry or min(choices,key=lambda e:(not 20<=choices[e]<=45,abs(choices[e]-28)))
    require(expiry in choices,'Select a listed monthly expiry.')
    rows=[r for r in options if r['expiry']==expiry]
    require(len({(r['strike'],r['instrument_type']) for r in rows})==len(rows),'Ambiguous strike listing.')
    return choices,expiry,rows,sorted(futures,key=lambda r:r['expiry'])


def frames(kite,token,now,cache,bank=False,week_chart=False):
    result={}
    intervals=[('day',1440,430),('60minute',60,45),('15minute',15,24),('5minute',5,10)]
    if bank:
        intervals.append(('30minute',30,30))
    for frame,minutes,days in intervals:
        try:
            raw=cache(f'bn:{token}:{frame}:{now.date()}',lambda: historical(kite,token,now-timedelta(days=days),now,frame),30)
            series=technical(raw,now,frame)
            bars=series['candles']
            closes=[r['close'] for r in bars]
            if len(bars)<20:
                continue
            if bank:
                from chart_overlays import hull
                for bar,value in zip(bars,hull(closes)):
                    bar['hma55']=value
            stats=indicators(raw,now,minutes if frame!='day' else 960)['values']
            for r,a,b,c in zip(bars,ema(closes,20),ema(closes,50),ema(closes,200)):
                r.update(e20=a,e50=b,e200=c)
            if week_chart:
                for bar,value in zip(bars,ema(closes,10)):
                    bar['e10']=value
            stats.update(series['indicators'],EMA50=bars[-1]['e50'],ER5=efficiency(closes,len(closes)-1,5))
            gap=(stats.get('plus_di') or 0)-(stats.get('minus_di') or 0)
            bias='BULL' if gap>0 and closes[-1]>bars[-1]['e20'] else 'BEAR' if gap<0 and closes[-1]<bars[-1]['e20'] else 'MIXED'
            result[frame]=dict(bars=bars if frame=="day" else bars[-180:],values=stats,bias=bias,asof=series['asof'])
            if week_chart:
                cutoff=bars[-1]['time']-7*86400
                result[frame]['week']=[b for b in bars if b['time']>cutoff]
        except Exception:
            result[frame]=dict(bars=[],values={},bias='MISSING',asof=None)
    return result


def classify(series,now):
    keys=('day','60minute','15minute','5minute')
    if any(not series.get(k,{}).get('values',{}).get('adx14') for k in keys):
        return 'UNCERTAIN'
    if any(not 0<=(now-timestamp(series[k]['asof'])).total_seconds()<=limit
           for k,limit in [('5minute',900),('15minute',2100),('60minute',7500),('day',7*86400)]):
        return 'UNCERTAIN'
    votes=[series[k]['bias'] for k in keys]
    v=series['15minute']['values']
    if v.get('bollinger_percentile',0) is not None and (v.get('bollinger_percentile') or 0)>90 and (v.get('bollinger_roc') or 0)>10:
        return 'VOLATILITY_EXPANSION'
    if 'BULL' in votes and 'BEAR' in votes:
        return 'UNSTABLE'
    if v['adx14']<20 and v.get('er10') is not None and v['er10']<.35:
        return 'SIDEWAYS'
    for side in ('BULL','BEAR'):
        if votes[-1]==votes[-2]==side and votes.count(side)>=3:
            return ('STRONG_' if v['adx14']>=25 else 'MODERATE_')+side
    return 'UNCERTAIN'


def quotes(kite,keys):
    keys=sorted(set(keys))
    result={}
    for i in range(0,len(keys),400):
        result.update(kite.quote(keys[i:i+400]))
    return result


def test_basket_marks(kite, master, symbols, desk, clock):
    """Read only the listed options for the two most recent rehearsals."""
    require(isinstance(symbols,list) and 1<=len(symbols)<=8 and
            all(isinstance(s,str) and s for s in symbols), 'Select up to eight listed option contracts.')
    listed={r['tradingsymbol']:r for r in master if r.get('name')==desk.symbol and
            r.get('exchange')=='NFO' and r.get('instrument_type') in ('PE','CE')}
    matched=set(symbols)&listed.keys()
    book=quotes(kite,['NFO:'+s for s in matched])
    now=clock()
    regular=get_nse_market_session(now)['regular_session_open']
    marks={}
    for symbol in matched:
        q=book.get('NFO:'+symbol) or {}
        if q.get('instrument_token') is not None and q['instrument_token']!=listed[symbol].get('instrument_token'):
            continue
        ltp=finite(q.get('last_price'))
        age=get_quote_age_seconds(q,now)
        if ltp and ltp>0:
            marks[symbol]=dict(ltp=ltp,expiry=str(listed[symbol]['expiry'])[:10],
                               asof=str(q.get('timestamp') or ''),
                               fresh=regular and age is not None and -1<=age<=15)
    return dict(marks=marks,checked=now.isoformat(),regular=regular)


def market(kite,master,expiry,cache,clock,desk=BANK,weight_source=None,*,include_long=False,week_chart=False,refresh_safe=False,deep_buy=False):
    now=clock()
    dates,expiry,options,futures=universe(master,now.date(),expiry,desk)
    anchor=kite.quote([desk.spot]).get(desk.spot,{})
    require(anchor.get('instrument_token'),desk.symbol+' spot token missing from Kite.')
    longer={}
    if desk==PLUS and include_long:
        from .nifty_plus import long_frames
        # Load history before the executable quote snapshot. Failure only suppresses the highlight.
        try:
            token=anchor['instrument_token']
            period_key=f'np:direction:{token}:{now.date()}:{now.hour>=16}'
            longer=cache(period_key,lambda:long_frames(kite,token,clock,cache),300)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning('NIFTY_PLUS_LONG_HISTORY type=%s',type(exc).__name__)
        now=clock()
    series=frames(kite,anchor['instrument_token'],now,cache,bank=include_long,**({'week_chart':True} if week_chart else {}))
    future=futures[0] if futures else None
    fb=[]
    if future:
        token=future['instrument_token']
        try:
            fb=cache(f'bn:fut:{token}:{now.date()}',lambda:historical(kite,token,now-timedelta(days=6),now,'5minute'),30)
        except Exception:
            pass
    positions=orders=[]
    account_missing=False
    try:
        positions=[p for p in kite.positions()['net'] if p['quantity'] and p.get('exchange')=='NFO']
        orders=kite.orders()
    except Exception:
        if get_nse_market_session(now)['status']!='MARKET_CLOSED':
            raise
        account_missing=True
    from .nifty_plus import VIX, weights, evidence
    constituents=weights(weight_source,now) if desk==PLUS else SAMPLE
    keys=[desk.spot]+['NSE:'+s for s in constituents]+['NFO:'+r['tradingsymbol'] for r in options+futures+positions]
    if desk==PLUS or include_long:
        keys.append(VIX)
    if positions:
        keys.extend('NFO:'+r['tradingsymbol'] for r in master if r.get('name') in ('NIFTY','BANKNIFTY') and r.get('instrument_type')=='FUT')
    book=quotes(kite,keys)
    repeated={}
    if refresh_safe and desk==BANK:
        from .hcredit import safe_condor_keys
        spot=finite((book.get(desk.spot) or {}).get('last_price'))
        if spot and spot>0:
            targets=set(safe_condor_keys(spot))
            retry=[]
            at=clock()
            for r in options:
                if (r['strike'],r['instrument_type']) not in targets:
                    continue
                key='NFO:'+r['tradingsymbol']
                raw=book.get(key) or {}
                try:
                    _,_,stamp,_=midpoint(raw,at,True)
                    if -1<=(at-stamp).total_seconds()<=5 and (finite(raw.get('last_price')) or 0)>0:
                        continue
                except (KeyError,IndexError,TypeError,ValueError):
                    pass
                retry.append(key)
            if retry:
                # One read-only retry, without merging old depth into a new packet.
                started=clock()
                refreshed=quotes(kite,retry)
                if deep_buy:
                    for key in retry:
                        if key in refreshed and key in book:
                            repeated[key]=(book[key],started)
                book.update(refreshed)
    now=clock()
    session=get_nse_market_session(now)
    live=session['regular_session_open']
    research=session['status']=='MARKET_CLOSED'
    require(not account_missing or research,'Refresh account positions and orders.')
    q=book.get(desk.spot) or {}
    spot=finite(q.get('last_price'))
    require(spot and spot>0,desk.symbol+' spot unavailable.')
    age=get_quote_age_seconds(q,now)
    quality='MISSING' if age is None else 'HISTORICAL' if not live else 'LIVE' if -1<=age<=15 else 'STALE'
    def change(quote):
        close=(quote.get('ohlc') or {}).get('close')
        return (quote['last_price']/close-1)*100 if close and quote.get('last_price') else None
    breadth={s:change(book.get('NSE:'+s,{}) ) for s in constituents}
    for s in constituents:
        observed=get_quote_age_seconds(book.get('NSE:'+s,{}),now)
        if desk==PLUS and not live and str(book.get('NSE:'+s,{}).get('timestamp'))[:10]!=session['last_trading_date']:
            breadth[s]=None
        if observed is None or live and not -1<=observed<=15:
            breadth[s]=None
    years=dates[expiry]/365
    forward=metrics=None
    try:
        forward=resolve_expiry_forward(expiry,options,futures,book,now,live,RATE,years,spot)
    except (ValueError,KeyError,TypeError,IndexError):
        pass
    fq=book.get('NFO:'+future['tradingsymbol'],{}) if future else {}
    try:
        metrics=dict(futures_metrics(fq,fb,now,live),symbol='NFO:'+future['tradingsymbol'])
    except (ValueError,KeyError,TypeError,IndexError):
        pass
    chain={}
    for r in options:
        symbol=r['tradingsymbol']
        raw=book.get('NFO:'+symbol,{})
        item={k:r[k] for k in ('tradingsymbol','strike','instrument_type','expiry','lot_size','tick_size','instrument_token')}
        item.update(underlying=desk.symbol,oi=raw.get('oi'),volume=raw.get('volume'),asof=str(raw.get('timestamp') or ''),age=get_quote_age_seconds(raw,now))
        last=finite(raw.get('last_price'))
        if last and last>0:
            item['last_price']=last
            item['last_trade']=str(raw.get('last_trade_time') or raw.get('timestamp') or '')
        chain[symbol]=item
        try:
            key='NFO:'+symbol
            delayed=False
            if live and key in repeated and item['age'] is not None and item['age']>5 and (
                    r['strike'],r['instrument_type']) in safe_condor_keys(spot)[::2]:
                prior,started=repeated[key]
                # Explicit SAFE BUY exception. Repeated reads do not prove
                # liquidity. Preserve exchange time and cap the LIMIT at ask.
                _,old_ask,old_at,_=midpoint(prior,now,False)
                bid,ask,at,_=midpoint(raw,now,False)
                delayed=(old_at.date()==at.date()==now.date() and old_at<=at and
                         0<=(now-started).total_seconds()<=5 and old_ask==ask and
                         all((finite(q['depth']['sell'][0]['quantity']) or 0)>1000 for q in (prior,raw)))
                if delayed:
                    item['deep_checked_at']=started.isoformat()
            if not delayed:
                bid,ask,at,_=midpoint(raw,now,live)
            item.update(bid=bid,ask=ask,bid_qty=raw['depth']['buy'][0]['quantity'],ask_qty=raw['depth']['sell'][0]['quantity'])
            if forward and abs(((now if delayed else at)-timestamp(forward['asof'])).total_seconds())<=15:
                greeks=analytics(forward['price'],r['strike'],years,RATE,bid,ask,r['instrument_type'])
                item.update(iv=greeks['iv_pct'],delta=greeks['forward_delta'])
                item.update({k:greeks.get(k) for k in ('gamma','theta_per_day','vega_per_pp')})
        except (ValueError,KeyError,IndexError,TypeError,ArithmeticError):
            continue
    atm=min((r['strike'] for r in options),key=lambda k:abs(k-spot))
    pair=[r for r in chain.values() if r['strike']==atm and r.get('iv')]
    if len(pair)==2 and all(r.get('age') is not None and (not live or -1<=r['age']<=15) for r in pair) and abs(pair[0]['age']-pair[1]['age'])<=15 and age is not None and all(abs(r['age']-age)<=15 for r in pair):
        iv=mean(r['iv'] for r in pair)
        straddle=sum((r['bid']+r['ask'])/2 for r in pair)
        if desk==PLUS:
            straddle=sum(r['ask'] for r in pair) if all(r['ask_qty']>=r['lot_size'] for r in pair) else None
    else:
        iv=straddle=None
    move=spot*iv/100*sqrt(years) if iv else None
    result=dict(underlying=desk.symbol,asof=now.isoformat(),session=session,quality=quality,spot=spot,spot_time=str(q.get('timestamp') or q.get('last_trade_time') or ''),
                account_missing=account_missing,
                change=change(q),future_time=str(fq.get("timestamp") or ""),future=fq.get('last_price'),futures_metrics=metrics,forward=forward,iv=iv,atm=atm,
                move=move,daily=spot*iv/100/sqrt(252) if iv else None,straddle=straddle,expiry=expiry,dte=dates[expiry],
                dates=dates,chain=chain,frames=series,breadth=breadth,regime=classify(series,now))
    if desk==BANK:
        from .bank_evidence import valid_quote
        context=book.get(VIX) or {}
        result['vix']=finite(context.get('last_price')) if valid_quote(context,session,now) else None
    if desk==PLUS:
        result['long_frames']=longer
        evidence(result,book,now,weight_source)
    return result,positions,orders,book

