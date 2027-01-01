"""BNF-HCredit only. Illustrative TEST bands never grant LIVE permissions."""
from datetime import datetime, timedelta
from math import floor, isfinite
from .movement import percentile
from nifty_options_engine.directional_trend import timestamp
from nifty_options_engine.market_session import IST

P = (10,20,30,40,50,60,70,80,90,95,96)
DEFAULT = tuple(zip((11,12,13,14,15,16.5,18,20,24,28,30), (0,50,75,100,100,100,75,50,25,0,0)))
REGIMES = ('Extremely low','Low','Low-normal','Normal','Normal','Moderate','Elevated','High','Very high','Severe','Extreme')


def reference(raw=None):
    if raw is None:
        return DEFAULT
    if not isinstance(raw,list) or len(raw)!=len(P):
        raise ValueError('Expected 11 iVX reference rows.')
    previous=0
    for row in raw:
        if (not isinstance(row,list) or len(row)!=2 or
            any(type(v) not in (float,int) or v<0 or not isfinite(v) for v in row)
            or row[0]<=previous or row[1]>100):
            raise ValueError('Use increasing positive iVX levels and sizes from 0 to 100%.')
        previous=row[0]
    return raw


def classify(value,maximum,raw=None,history=()):
    config=reference(raw)
    valid=type(value) in (int,float) and isfinite(value) and value>0
    i=sum(value>=level for level,_ in config)-1 if valid else -2
    band=('DATA_UNAVAILABLE' if not valid else 'Below P10' if i<0 else 'P96+' if i==10
          else f'P{P[i]}–P{P[i+1]}')
    size=config[i][1] if i>=0 else 0
    samples=history[-252:]
    complete=len(samples)==252 and all(type(x) in (float,int) and isfinite(x) and x>0 for x in samples)
    rank=100*sum(v<value for v in samples)/252 if complete and valid else None
    rows=[dict(p=p,level=level,size=weight,active=j==i,regime=REGIMES[j],
               actual=percentile(samples,p) if complete else None,
               production=(100 if p<=90 else 0) if complete else None)
          for j,(p,(level,weight)) in enumerate(zip(P,config))]
    return dict(value=value if valid else None,band=band,regime=REGIMES[max(i,0)] if valid else band,
                size=size,maximum=maximum,reference_lots=floor(maximum*size/100),rank=rank,
                samples=len(samples),rows=rows,defaults=DEFAULT,
                tone='grey' if i<=0 else 'red' if i>=9 else 'orange' if i>=7 else
                     'amber' if i in (1,2,6) or size<100 else 'green')


def observations(repo,m,now,value):
    # Only server-observed ATM pairs in the last minute. No backfilling from
    # spot candles, user archives, intraday samples or India VIX.
    session=m['session']
    day=now.date().isoformat()
    previous=session.get('last_trading_date')
    with repo.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS hc_atm_closes(
            day TEXT, expiry TEXT, observed TEXT, iv REAL NOT NULL, previous TEXT,
            PRIMARY KEY(day,expiry))""")
        if value and session.get('close_time'):
            end=datetime.fromisoformat(day+'T'+session['close_time']).replace(tzinfo=IST)
            if end-timedelta(minutes=1)<=now<end:
                db.execute("""INSERT INTO hc_atm_closes VALUES(?,?,?,?,?)
                    ON CONFLICT(day,expiry) DO UPDATE SET observed=excluded.observed,iv=excluded.iv
                    WHERE excluded.observed>hc_atm_closes.observed""",
                    (day,m['expiry'],now.isoformat(),value,previous))
        prior=db.execute('SELECT iv FROM hc_atm_closes WHERE day=? AND expiry=? AND day<?',
                         (previous,m['expiry'],day)).fetchone()
        rows=db.execute("""SELECT day,iv,previous FROM hc_atm_closes WHERE day<?
                ORDER BY day DESC,abs(julianday(expiry)-julianday(day)-30),expiry""",(day,)).fetchall()
    # One observation per session, nearest observed monthly expiry to 30 DTE.
    series={}
    expected=previous
    for date,iv,prior_day in rows:
        if date in series:
            continue
        if date!=expected:
            break
        series[date]=iv
        expected=prior_day
        if len(series)==252:
            break
    return prior[0] if prior else None,list(reversed(series.values()))


def assess(repo,m,now,lots,raw=None):
    now=now.astimezone(IST)
    value=None
    if (m['underlying']=='BANKNIFTY' and m['quality']=='LIVE' and m['session']['regular_session_open']
            and not m.get('cached') and not m.get('research') and m.get('iv') and isfinite(m['iv']) and m['iv']>0
            and -1<=(now-timestamp(m['asof'])).total_seconds()<=15):
        value=m['iv']
    previous,samples=observations(repo,m,now,value)
    info=classify(value,lots,raw,samples)
    change=value-previous if value and previous else None
    return dict(info,expiry=m['expiry'],asof=m['asof'],previous=previous,change=change,
                change_pct=100*change/previous if change is not None else None)


def veto(info,automated=False):
    if info['value'] is None:
        return 'BANKNIFTY ATM IV unavailable · refresh live quotes'
    if info['rank'] is None:
        return '252-session ATM IV history unavailable for automated entry' if automated else None
    if info['rank']>90 or info['value']>next(r['actual'] for r in info['rows'] if r['p']==90):
        return 'BANKNIFTY ATM IV above historical P90 · fresh entry blocked'
    return None


def event_veto(repo,day,event=None):
    # A missing flag on a later review must not erase an operator's event veto.
    with repo.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS hc_event_flags(
            owner TEXT,day TEXT,flag TEXT,PRIMARY KEY(owner,day))""")
        if event in ('MAJOR','CLEAR'):
            db.execute('INSERT OR REPLACE INTO hc_event_flags VALUES(?,?,?)',(repo.owner,day,event))
        row=db.execute('SELECT flag FROM hc_event_flags WHERE owner=? AND day=?',(repo.owner,day)).fetchone()
    return bool(row and row[0]=='MAJOR')


def approval(info,candidate):
    """Never infer approval for a smaller unpriced basket or from TEST bands."""
    lots=candidate.get('lots',0)
    eligible=(candidate.get('eligible') and not candidate.get('blocks') and
              not veto(info) and 0<lots<=info['maximum'])
    candidate['approved_lots']=lots if eligible else 0
    if not eligible:
        candidate['eligible']=False
