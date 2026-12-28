"""Optional frozen HC archive. Only training/validation statistics enter PAPER ranking."""
from collections import defaultdict
from datetime import date
from math import isfinite, sqrt
from statistics import mean, stdev
import json
from nifty_options_engine.directional_trend import timestamp
from .hcredit_dynamic import history_key, WIDTHS
from .hcredit import nearest_hundred
from .movement import percentile
from .engine import liquidation
from .sequence import optimize
from .market import require


def stats(rows):
    if not rows:
        return None
    nets=[r['net'] for r in rows]
    wins=[x for x in nets if x>0]
    losses=[-x for x in nets if x<0]
    months=defaultdict(float)
    equity=peak=drawdown=streak=longest=0
    for r in rows:
        months[r['end'].strftime('%Y-%m')]+=r['net']
        equity+=r['net']
        peak=max(peak,equity)
        drawdown=max(drawdown,peak-equity)
        streak=streak+1 if r['net']<0 else 0
        longest=max(longest,streak)
    budget=rows[0]['budget']
    risks=[-x for x in nets]
    q95=percentile(risks,95)
    es=max(0,mean(x for x in risks if x>=q95))
    deviation=stdev(nets) if len(nets)>1 else 0
    downside=sqrt(mean(min(0,x)**2 for x in nets))
    # Net wins/losses already include all charges. Ratios are per trade.
    return dict(count=len(nets),win_rate=100*len(wins)/len(nets),average_win=mean(wins) if wins else 0,
                average_loss=mean(losses) if losses else 0,expectancy=mean(nets),expectancy_r=mean(nets)/budget,
                factor=sum(wins)/sum(losses) if losses else None,drawdown=drawdown,drawdown_r=drawdown/budget,
                consecutive_losses=longest,p95=max(0,q95),p99=max(0,percentile(risks,99)),es=es,es_r=es/budget,
                margin_return=100*mean(r['net']/r['margin'] for r in rows),risk_return=100*mean(nets)/budget,
                profitable_months=100*sum(x>0 for x in months.values())/len(months),worst_month=min(months.values()),
                sharpe=mean(nets)/deviation if deviation else None,sortino=mean(nets)/downside if downside else None)


def historical_trade(sample,hc,now):
    start=timestamp(sample['decision'])
    expiry=date.fromisoformat(sample['expiry'])
    holding=sample['holding']
    require(holding in ('INTRADAY','POSITIONAL') and start<now and expiry>start.date()
            and sample['calendar_verified'] is True and sample['regime']
            and timestamp(sample['regime_asof'])<=start,'Invalid decision evidence')
    future=sample['future']
    require(future['expiry']==sample['expiry'] and 0<=(start-timestamp(future['asof'])).total_seconds()<=15,
            'Invalid futures evidence')
    centre=nearest_hundred(future['price'])
    symbols=sample['symbols']
    require(len(symbols) in (2,4) and len(set(symbols))==len(symbols),'Invalid basket')
    legs=[]
    for i,s in enumerate(symbols):
        l=sample['chain'][s]
        buy=i%2==0
        qty=l['lot_size']*sample['lots']
        require(l['expiry']==sample['expiry'] and l['tradingsymbol']==s and s.startswith('BANKNIFTY')
                and type(qty) is int and qty>0 and 0<l['bid']<=l['ask']
                and l['ask_qty' if buy else 'bid_qty']>=qty and 0<=(start-timestamp(l['asof'])).total_seconds()<=15,
                'Invalid entry evidence')
        legs.append(dict(l,transaction_type='BUY' if buy else 'SELL',option_type=l['instrument_type'],
                         price=l['ask' if buy else 'bid'],quantity=qty))
    require(len({l['quantity'] for l in legs})==1 and 1<=sample['lots']<=4,'Lot mismatch')
    side='BOTH' if len(legs)==4 else legs[0]['option_type']
    width=abs(legs[0]['strike']-legs[1]['strike'])
    offsets=[]
    costs=sample['charges']+sample['slippage']
    require(width in WIDTHS and sample['charges']>0 and sample['slippage']>=0,'Invalid costs')
    from .hcredit_limits import hcredit_limits
    limits=hcredit_limits(hc,sample['lots'])
    budget=min(10000,hc['loss']*sample['lots'])
    for a,b in zip(legs[::2],legs[1::2]):
        kind=b['option_type']
        sign=1 if kind=='CE' else -1
        require(kind in ('PE','CE') and a['option_type']==kind and sign*(a['strike']-b['strike'])==width
                and 0<width*qty-(b['price']-a['price'])*qty+costs*2/len(legs)<=limits[kind.lower()],
                'Invalid spread')
        offsets.append(sign*(b['strike']-centre))
    offset=min(offsets)
    delta=sample.get('delta_based',False)
    if delta:
        require(holding=='POSITIONAL' and offset>0 and all(.1<=abs(l['delta'])<=.18 for l in legs[1::2]),'Invalid delta')
    else:
        require(len(set(offsets))==1 and offset in (0,300,600,900,1200,1500,2000),'Invalid offset')
    cash=sum(l['price']*qty*(1 if i%2 else -1) for i,l in enumerate(legs))
    net=cash-costs
    loss=width*qty-net
    if offset and side=='BOTH':
        peak=optimize(legs,costs)['peak']
    else:
        peak=max(loss,sum(l['price']*qty for l in legs[::2])+costs)
    margin=sample['margin']
    capture=25 if holding=='INTRADAY' else sample['capture']
    require(0<loss<=budget and peak<=limits['stage'] and 0<margin<=sample['funds']*hc['allocation']/100
            and (holding=='INTRADAY' or capture in (50,55,60)) and net>=max(hc['credit']*sample['lots'],
            loss*hc['stop']*hc['ratio']/capture,7000*sample['lots'] if side=='BOTH' and offset else 0),
            'Not comparable at current risk budget')
    prev=start
    for obs in sample['observations']:
        at=timestamp(obs['asof'])
        require(prev<at<=now and at.date()<expiry and (holding!='INTRADAY' or at.date()==start.date()),'Invalid observation')
        prev=at
        marks=[]
        for i,s in enumerate(symbols):
            q=obs['quotes'][s]
            require(0<=(at-timestamp(q['timestamp'])).total_seconds()<=15,'Future or stale quote')
            marks.append(liquidation(q,qty if i%2==0 else -qty,at))
        require(None not in marks,'Missing exit depth')
        pnl=net+sum(marks)
        due=(at>=timestamp(sample['cutoff']) if holding=='INTRADAY' else
             obs['sessions']>=hc['days'] or (expiry-at.date()).days<=8)
        if due or pnl>=net*capture/100 or pnl<=-loss*hc['stop']/100:
            require(isfinite(pnl),'Invalid P&L')
            key=history_key(holding,sample['regime'],side,offset,width,(expiry-start.date()).days)
            return key,dict(start=start,end=at,net=pnl,margin=margin,budget=budget,delta=delta,capture=capture)
    raise ValueError('Incomplete observations')


def split(rows):
    # Expanding walks 0:40 -> 40:60 and 0:60 -> 60:80. Purge overlapping trades.
    rows=sorted(rows,key=lambda r:r['start'])
    dates=sorted(set(r['start'].date() for r in rows))
    if len(dates)<5:
        return dict(validated=False,count=len(rows))
    cuts=[dates[len(dates)*i//5] for i in (2,3,4)]
    def period(a,b):
        return [r for r in rows if a<=r['start'].date() and r['end'].date()<b]
    walks=[dict(train=stats(period(date.min,a)),validation=stats(period(a,b))) for a,b in zip(cuts,cuts[1:])]
    valid=stats(period(cuts[0],cuts[-1])) or {}
    sufficient=(cuts[-1]-dates[0]).days>=1095 and valid.get('count',0)>=30 and all(
        w['train'] and w['validation'] for w in walks)
    return dict(**valid,validated=bool(sufficient),walks=walks,holdout=stats(period(cuts[-1],date.max)))


def archive_cache(repo,samples,now,hc):
    """Account/config-scoped aggregate cache. No raw option snapshots or identifiers stored."""
    key=json.dumps([hc.get('stage',50000)]+[hc[k] for k in ('credit','loss','allocation','ratio','stop','days','pe','ce')])
    if samples is None:
        with repo.connect() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hc_walks'").fetchone():
                row=db.execute('SELECT report FROM hc_walks WHERE owner=? AND settings=?',(repo.owner,key)).fetchone()
                if row:
                    return json.loads(row[0])
        return dict(scores={},summary='No matched historical option archive · EDGE UNVALIDATED')
    require(isinstance(samples,list) and 0<len(samples)<=3000,'Use 1–3000 dated option snapshots.')
    groups=defaultdict(list)
    missed=0
    for sample in samples:
        try:
            k,row=historical_trade(sample,hc,now)
            groups[(k,row['budget'],row['capture'],row['delta'])].append(row)
        except (ValueError,TypeError,KeyError,IndexError,ArithmeticError):
            missed+=1
    require(groups,'No complete matching historical snapshots. Check timestamps, depth and costs.')
    scores={}
    for (k,budget,capture,delta),trades in groups.items():
        ordered=sorted(trades,key=lambda r:r['start'])
        overlapping=any(a['end']>=b['start'] for a,b in zip(ordered,ordered[1:]))
        report=split(ordered)
        if missed or overlapping:
            report['validated']=False
        scores[f'{k}|{budget}|{capture}|{int(delta)}']=report
    result=dict(scores=scores,summary=f'{len(groups)} research groups · {missed} incomplete · through {now.date()} · PAPER only')
    with repo.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS hc_walks(owner TEXT,settings TEXT,report TEXT,PRIMARY KEY(owner,settings))')
        db.execute('INSERT OR REPLACE INTO hc_walks VALUES(?,?,?)',(repo.owner,key,json.dumps(result,allow_nan=False)))
    return result
