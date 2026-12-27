"""Completed-session excursion studies. No execution dependencies."""
import json
from datetime import date, timedelta
from math import isfinite
from statistics import mean
from nifty_options_engine.directional_trend import timestamp
from nifty_options_engine.market_session import get_nse_market_session, IST
from .market import SPOT, historical, require, universe


def percentile(values,p):
    # Linear interpolation at zero-based rank (n-1)p/100 (type 7).
    ordered=sorted(values)
    rank=(len(values)-1)*p/100
    i=int(rank)
    return ordered[i]+(rank-i)*(ordered[min(i+1,len(values)-1)]-ordered[i])


def study(bars,n,p):
    require(len(bars)>n,'DATA INCOMPLETE · no complete rolling windows')
    windows=[]
    for i in range(len(bars)-n):
        base=bars[i]['close']
        future=bars[i+1:i+n+1]
        up=max(0,100*(max(b['high'] for b in future)/base-1))
        down=max(0,100*(1-min(b['low'] for b in future)/base))
        windows.append((up,down,abs(future[-1]['close']/base-1)*100))
    u,d,final=zip(*windows)
    absolute=[max(a,b) for a,b in zip(u,d)]
    hi,lo=percentile(u,p),percentile(d,p)
    rate=lambda flags:100*sum(flags)/len(windows)
    return dict(up=hi,down=lo,absolute=percentile(absolute,p),mean_final=mean(final),
                mean_max=mean(absolute),count=len(windows),windows=list(zip(u,d)),
                up_cover=rate(a<=hi for a in u),down_cover=rate(b<=lo for b in d),
                joint=rate(a<=hi and b<=lo for a,b in zip(u,d)),
                breach=max(max(u)-hi,max(d)-lo))


def levels(data,spot,contracts):
    result={}
    for kind,sign,key in [('PE',-1,'down'),('CE',1,'up')]:
        ref=spot*(1+sign*data[key]/100)
        choices=[r for r in contracts if r['instrument_type']==kind and r.get('tradingsymbol')
                 and sign*(r['strike']-ref)>=-1e-8 and sign*(r['strike']-spot)>0]
        match=min(choices,key=lambda r:abs(r['strike']-ref),default={})
        result[kind]=dict(reference=ref,strike=match.get('strike'),symbol=match.get('tradingsymbol'))
    return result


def validated(raw,start,end,years):
    rows={}
    for r in raw:
        day=timestamp(r['date']).astimezone(IST).date()
        if not start<day<=end:
            continue
        bar={k:float(r[k]) for k in ('open','high','low','close')}
        require(day not in rows and all(isfinite(x) and bar['low']<=x<=bar['high'] and x>0
                for x in bar.values()),'DATA INCOMPLETE · duplicate or invalid daily candle')
        rows[day]=dict(bar,date=day.isoformat())
    dates=sorted(rows)
    require(len(dates)>=230*years and dates[-1]==end and (dates[0]-start).days<=7 and
            all((b-a).days<=7 for a,b in zip(dates,dates[1:])),
            'DATA INCOMPLETE · insufficient coverage or stale daily close')
    return [rows[d] for d in dates]


def calculate(repo,body,kite,master,clock):
    years,n,p=(body.get(k,v) for k,v in [('years',2),('sessions',20),('percentile',80)])
    bank=repo.desk.symbol=='BANKNIFTY'
    require(years in (1,2,3,5) and n in ((0,5,10,15,20) if bank else (0,3,5,10,15,20)) and p in (70,80,85,90,95) and
            all(type(x) is int for x in (years,n,p)),'Invalid historical settings')
    now=clock().astimezone(IST)
    day=get_nse_market_session(now)['last_trading_date']
    require(day,'DATA INCOMPLETE · session calendar unavailable')
    end=date.fromisoformat(day)
    start=end.replace(year=end.year-years,day=28 if (end.month,end.day)==(2,29) else end.day)
    quote={}
    warnings=['Kite session sequence. Independent exchange calendar coverage not verified.']
    with repo.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS banknifty_movement(
            version INTEGER PRIMARY KEY,owner TEXT,session TEXT,years INTEGER,study TEXT,bars TEXT)""")
        try:
            cached=db.execute('SELECT bars FROM banknifty_movement WHERE owner=? AND session=? AND years>=? ORDER BY version DESC LIMIT 1',
                              (repo.owner,day,years)).fetchone()
            if cached:
                bars=validated(json.loads(cached[0]),start,end,years)
                if not bank and get_nse_market_session(now)['regular_session_open']:
                    quote=kite.quote([repo.desk.spot])[repo.desk.spot]
            else:
                bars=None
            if bars is None:
                quote=kite.quote([repo.desk.spot])[repo.desk.spot]
                token=quote['instrument_token']
                raw=historical(kite,token,now-timedelta(days=years*366+7),now,'day')
                bars=validated(raw,start,end,years)
        except Exception:
            record=db.execute('SELECT bars FROM banknifty_movement WHERE owner=? AND session=? AND years>=? ORDER BY version DESC LIMIT 1',
                              (repo.owner,day,years)).fetchone()
            require(record,'DATA INCOMPLETE · reconnect Kite and check daily history coverage')
            bars=validated(json.loads(record[0]),start,end,years)
            warnings.append('Reused saved daily candles through the last completed session.')

        expiry=body.get('expiry')
        try:
            _,expiry,contracts,_=universe(master,now.date(),expiry,repo.desk)
        except ValueError:
            contracts=[]
            warnings.append('NFO listing unavailable. Reference levels only.')
        from .condor import sessions
        remaining=sessions(now.date(),expiry,bank) if expiry and contracts else None
        auto=n==0
        if auto:
            require(remaining and remaining>0,'Expiry sessions unavailable')
            n=remaining
        result=study(bars,n,p)
        result.update(expiry_mode=auto,expiry_sessions=remaining,
                worst_up=max(u for u,d in result['windows']),worst_down=max(d for u,d in result['windows']),
                settlements=[100*(bars[i]['close']/bars[i-remaining]['close']-1)
                             for i in range(remaining,len(bars))] if remaining else [])
        spot=bars[-1]['close']
        if repo.desk.symbol=='NIFTY' and get_nse_market_session(now)['regular_session_open']:
            from app_time import get_quote_age_seconds
            age=get_quote_age_seconds(quote,now) if quote else None
            require(age is not None and -1<=age<=15 and quote.get('last_price',0)>0,'Refresh NIFTY spot for watch strikes.')
            spot=quote['last_price']
            warnings.append('Watch strikes use live NIFTY spot and completed daily excursions.')
        result.update(levels=levels(result,spot,contracts),reference=spot,expiry=expiry,years=years,
                      horizon=n,percentile=p,sessions=len(bars),start=bars[0]['date'],end=day,
                      source='Kite · '+repo.desk.spot[4:]+' daily OHLC',asof=clock().isoformat(),warnings=warnings,
                      freshness='LAST COMPLETED SESSION',method='Linear type 7',model='BN-MOVE-1')
        result['version']=db.execute('INSERT INTO banknifty_movement(owner,session,years,study,bars) VALUES(?,?,?,?,?)',
               (repo.owner,day,years,json.dumps(result,allow_nan=False),json.dumps(bars))).lastrowid
    return result


def watch_basket(repo, version, market, policy, side='BOTH'):
    """Pin the chosen historical shorts. Compare only listed, further OTM hedges."""
    from itertools import product
    from .engine import WIDTHS, evaluate, ranking_key

    missing='Historical study unavailable for this profile, session or expiry. Recalculate.'
    require(type(version) is int and 0<version<2**63,missing)
    with repo.connect() as db:
        require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='banknifty_movement'").fetchone(),missing)
        row=db.execute('SELECT study FROM banknifty_movement WHERE owner=? AND session=? AND version=?',
                       (repo.owner,market['session']['last_trading_date'],version)).fetchone()
    require(row,missing)
    study_data=json.loads(row[0])
    require(study_data['expiry']==market['expiry'],missing)
    chain=market['chain']
    require(side in ('PE','CE','BOTH'),'Choose PE, CE or both watch strikes.')
    wings=[]
    for kind,sign in [('PE',-1),('CE',1)]:
        if side not in (kind,'BOTH'):
            continue
        level=study_data['levels'][kind]
        short=chain.get(level['symbol'])
        require(short and short['instrument_type']==kind and short['strike']==level['strike']
                and short['expiry']==market['expiry'],f'{kind} watch contract unavailable. Recalculate.')
        require(sign*(short['strike']-market['spot'])>0,f'{kind} watch strike is no longer OTM.')
        pairs=[[symbol,level['symbol']] for symbol,h in chain.items()
               if h['instrument_type']==kind and h['expiry']==short['expiry']
               and h['lot_size']==short['lot_size'] and sign*(h['strike']-short['strike']) in ((policy.get('risk',{}).get('gap',300),) if repo.desk.symbol=='NIFTY' else WIDTHS)]
        require(pairs,f'No listed protective {kind} hedge within 100–500 points. Try another expiry.')
        wings.append(pairs)
    candidates=[]
    for pairs in product(*wings):
        try:
            candidates.append(evaluate(market,[symbol for pair in pairs for symbol in pair],policy))
        except ValueError:
            continue
    require(candidates,'No priced, positive-net-credit basket for these exact watch strikes. Refresh quotes or change the study.')
    return min(candidates,key=lambda c:(len(c['blocks']),ranking_key(market,c),c['stage_loss']))
