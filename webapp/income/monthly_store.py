"""Append-only profile snapshots and realised outcome evidence for INCOME."""
import json
import sqlite3
from datetime import date
from math import isfinite
from statistics import mean
from investing.repository import InvestingRepository, canonical
from investing.schemas import Observation, timestamp
from .monthly_score import RULES, EVENTS, MOAT, FUTURE, CORE, LENDER, INDUSTRIAL


def unit(key):
    if key in ('cfo_pat','roce_5y','roe_5y','pledge','sales_5y','earnings_5y','roa',
               'dilution','dividend_yield','sustainable_growth','loan_growth','sector_drawdown') or key.endswith(('_growth','_pct')) or key.startswith(('quarterly_','ttm_')):
        return 'percent'
    if key in ('activation','events_through'):return 'YYYYMMDD'
    if key in ('profit','operating_cash_flow','market_cap_cr'):return 'INR crore'
    if key=='normalized_eps':return 'INR'
    if key.endswith('_pe') or key=='debt_equity':return 'ratio'
    if key in (*MOAT,*FUTURE):return 'points'
    if key in ('thesis','correction_reason'):return 'code'
    return 'flag'


def connect(path):
    db=sqlite3.connect(path,timeout=15)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS income_monthly(
      id INTEGER PRIMARY KEY, profile TEXT, month TEXT, action TEXT, payload TEXT);
    CREATE INDEX IF NOT EXISTS income_monthly_owner ON income_monthly(profile,month,id);
    CREATE TABLE IF NOT EXISTS income_monthly_outcomes(
      profile TEXT, reference TEXT, payload TEXT, PRIMARY KEY(profile,reference));
    CREATE TABLE IF NOT EXISTS income_monthly_schedule(
      profile TEXT PRIMARY KEY, enabled INTEGER, claimed TEXT);
    """)
    return db


def latest(path,profile,month=None):
    with connect(path) as db:
        row=db.execute("SELECT payload FROM income_monthly WHERE profile=? AND (? IS NULL OR month=?) ORDER BY id DESC LIMIT 1",
                       (profile,month,month)).fetchone()
    return json.loads(row[0]) if row else {}


def save(path,profile,report):
    with connect(path) as db:
        db.execute("INSERT INTO income_monthly(profile,month,action,payload) VALUES(?,?,?,?)",
                   (profile,report['at'][:7],report['action'],canonical(report)))


def evidence(path,profile,now):
    store=InvestingRepository(path)
    store.ensure_schema()
    with sqlite3.connect(path) as db:
        rows=db.execute("SELECT data FROM investing_v2_evidence WHERE account=? AND exchange='NSE'",(profile,))
        observations=[Observation.parse(json.loads(p)) for p, in rows]
    groups={}
    for o in observations:
        if timestamp(o.fetched_at)<=now:
            groups.setdefault(o.symbol,[]).append(o)
    result={}
    for name,items in groups.items():
        if len({o.isin for o in items})!=1 or len({o.sector.upper() for o in items})!=1:
            continue
        current={}
        for o in sorted(items,key=lambda x:(x.period_end,x.filing_date,x.fetched_at)):
            current[o.metric]=o
        facts={}
        provenance={}
        for key,o in current.items():
            if key not in (*CORE,*INDUSTRIAL,*LENDER,*EVENTS,'activation','sector_drawdown','sector_breakdown'):continue
            if o.state_at(now,180,90)!='VERIFIED' or o.confidence<RULES.confidence:
                continue
            if key in (*EVENTS,'sector_breakdown') and (now-timestamp(o.fetched_at)).total_seconds()>86400:continue
            if key in (*MOAT,*FUTURE) and len(o.source.strip())<8:continue
            if o.unit!=unit(key) and not (unit(key)=='percent' and o.unit=='%'):continue
            if unit(key)=='flag' and o.value not in (0,1):continue
            if unit(key)=='YYYYMMDD' and not o.value.is_integer():continue
            facts[key]=o.value
            provenance[key]=dict(source=o.source,period=o.period_end,at=o.fetched_at,unit=o.unit)
        if facts:
            result[name]=dict(facts=facts,sector=items[0].sector.upper(),sources=provenance)
    return result


def import_results(path,profile,text,now):
    records=json.loads(text)
    if not isinstance(records,list) or not records:raise ValueError('Supply verified outcomes as a JSON array')
    with connect(path) as db:
        for r in records:
            if not r['reference'] or not r['source'] or date.fromisoformat(r['closed'])>now.date():
                raise ValueError('Invalid outcome provenance')
            if type(r['assigned']) is not bool or not all(isfinite(r[k]) for k in
                    ('premium','exit_cost','fees','slippage','cash','equity_pnl','drawdown_pct','delta','dte','correction')):
                raise ValueError('Incomplete realised trade')
            if r['cash']<=0 or min(r['fees'],r['slippage'],r['premium'],r['exit_cost'])<0:
                raise ValueError('Invalid trade amounts')
            if r['assigned']:
                if (date.fromisoformat(r['marked'])-date.fromisoformat(r['closed'])).days!=30 or date.fromisoformat(r['marked'])>now.date():
                    raise ValueError('Verify assignment mark date')
            elif r['equity_pnl']!=0:raise ValueError('Unexpected equity return')
            r['net']=r['premium']-r['exit_cost']-r['fees']-r['slippage']
            r['economic']=r['net']+r['equity_pnl']
            r['bucket']=bucket(r['symbol'],r['dte'],r['delta'],r['regime'],r['correction'])
            db.execute('INSERT INTO income_monthly_outcomes VALUES(?,?,?)',(profile,r['reference'],canonical(r)))


def bucket(stock,dte,delta,regime,correction):
    return [stock,int(dte//10),int(abs(delta)*20),regime,int(correction//10)]


def performance(path,profile,now):
    with connect(path) as db:
        results=[json.loads(p) for p, in db.execute('SELECT payload FROM income_monthly_outcomes WHERE profile=?',(profile,))]
    return [r for r in results if max(r['closed'],r.get('marked') or '')<=now.date().isoformat()]


def expectancy(records,key):
    values=[r['economic'] for r in records if r['bucket']==key]
    return dict(sample=len(values),expectancy=mean(values) if len(values)>=RULES.sample else None)


def ranking(rows,previous):
    prior={r['symbol']:r for r in previous.get('rows',[])}
    rows.sort(key=lambda r:(-r.get('score',-1),r['symbol']))
    count=0
    for i,row in enumerate(rows,1):
        old=prior.get(row['symbol'],{})
        row.update(rank=i,previous=old.get('monthly_rank'),previous_score=old.get('score'))
        if old.get('price') and row.get('price'):
            row['return_since']=100*(row['price']['cmp']/old['price']['cmp']-1)
        if count<10 and row.get('score',-1)>=RULES.minimum and not row.get('blocked',True):
            count+=1
            row['monthly_rank']=count
            if row['previous']:row['change']=row['previous']-count
    return rows

