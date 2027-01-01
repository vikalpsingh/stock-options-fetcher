"""Research on dated, user-supplied executable option snapshots, never synthetic spot premiums."""
import json
from collections import defaultdict
from datetime import date, time
from math import sqrt
from statistics import mean

from nifty_options_engine.directional_trend import timestamp
from nifty_options_engine.market_session import IST
from .engine import liquidation
from .hcredit_history import stats, split
from .hcredit_expectancy import BANDS, PREFER, number, select
from .hcredit_limits import hcredit_limits
from .market import require
from .sequence import optimize


def charge(schedules,day,buy,sell,orders):
    matches=[s for s in schedules if s['from']<=day.isoformat()<=s['through']]
    require(len(matches)==1,'Missing or overlapping dated fee schedules')
    s=matches[0]
    keys=('brokerage','stt','exchange','sebi','gst','stamp','additional')
    require(all(number(s[k]) and s[k]>=0 for k in keys) and all(0<s[k]<1 for k in keys[1:-1]),
            'Supply dated charges as fractional rates')
    taxable=orders*s['brokerage']+(buy+sell)*(s['exchange']+s['sebi'])
    return round(taxable*(1+s['gst'])+sell*s['stt']+buy*s['stamp']+orders*s['additional'],2)


def replay(sample,p,hc,schedules,calendar,now,spread):
    start=timestamp(sample['decision']).astimezone(IST)
    day=start.date()
    expiry=date.fromisoformat(sample['expiry'])
    sid=sample['strategy']
    holding=sample['holding']
    require(sid in BANDS and start<now and day in calendar and start.strftime('%H:%M')==p['entry']
            and sample['calendar_verified'] is True and sample['chain_complete'] is True
            and sample['regime'] in PREFER and timestamp(sample['regime_asof'])<=start
            and 0<=(start-timestamp(sample['spot_asof'])).total_seconds()<=5
            and p['min_dte']<=(expiry-day).days<=p['max_dte'] and sample['lots']==p['lots']
            and holding in ('INTRADAY','POSITIONAL') and sample['spot']>0,
            'Invalid entry evidence or unmatched settings')
    r=select(sample['chain'],sample['expiry'],sample['spot'],start,p,sid,spread)
    require(r['symbols']==sample['symbols'] and timestamp(sample['margin_asof'])<=start,
            'Historical strikes or margin snapshot do not match')
    legs=[]; buy=sell=0
    for i,s in enumerate(r['symbols']):
        l=sample['chain'][s]
        qty=l['lot_size']*p['lots']
        px=l['bid' if i%2 else 'ask']
        if i%2:
            sell+=qty*px
        else:
            buy+=qty*px
        legs.append(dict(l,quantity=qty,price=px,option_type=l['instrument_type'],
                         transaction_type='SELL' if i%2 else 'BUY'))
    require(len({l['quantity'] for l in legs})==1,'Unequal quantities')
    credit=sell-buy
    # Only contemporaneous quotes enter estimated risk. Actual closing turnover is charged below.
    entry_fee=charge(schedules,day,buy,sell,len(legs))
    slip=p['slippage']*len(legs)*qty*2
    costs=entry_fee+charge(schedules,day,sell,buy,len(legs))+slip
    loss=p['width']*qty-credit+costs
    limits=hcredit_limits(hc,p['lots'])
    peak=optimize(legs,costs)['peak'] if len(legs)==4 else max(loss,buy+costs)
    margin=sample['margin']
    require(0<margin<=sample['funds']*min(p['utilisation'],hc['allocation'])/100 and
            credit>costs and 0<loss<=min(p['basket'],p['risk']*p['lots'],hc['loss']*p['lots'],25000,10000*p['lots'])
            and peak<=limits['stage'],'Historical funding or risk failed')
    for a,b in zip(legs[::2],legs[1::2]):
        require(0<(p['width']-b['price']+a['price'])*qty+costs*2/len(legs)<=limits[b['option_type'].lower()],
                'Historical wing risk failed')
    intra=holding=='INTRADAY'
    target=(credit-costs)*p['target']/100
    stop=loss*p['stop']/100
    if intra and p['preset']:
        target,stop=p['fixed_profit'],p['fixed_stop']
    return exit_path(sample,p,schedules,calendar,now,start,expiry,sid,r['symbols'],qty,margin,credit,
                     loss,entry_fee,slip,target,stop,intra)


def exit_path(sample,p,schedules,calendar,now,start,expiry,sid,symbols,qty,margin,credit,
              loss,entry_fee,slip,target,stop,intra):
    day=start.date()
    prev=start
    peak_margin=margin
    path=[]
    for obs in sample['observations']:
        at=timestamp(obs['asof']).astimezone(IST)
        require(prev<at<=now and at.date() in calendar and at.date()<expiry and
                (not intra or at.date()==day and at.time()<=time(14,40)),'Invalid monitoring time')
        prev=at
        closing_buy=closing_sell=0
        for i,s in enumerate(symbols):
            q=obs['quotes'][s]
            require(0<=(at-timestamp(q['timestamp'])).total_seconds()<=5,'Future or stale exit depth')
            amount=liquidation(q,-qty if i%2 else qty,at)
            require(amount is not None,'Incomplete exit depth')
            if i%2:
                closing_buy-=amount
            else:
                closing_sell+=amount
        debit=closing_buy-closing_sell
        fees=entry_fee+charge(schedules,at.date(),closing_buy,closing_sell,len(symbols))
        net=round(credit-debit-fees-slip,2)
        require(number(net) and number(obs['margin']) and obs['margin']>=0,'Missing observation margin')
        path.append(net)
        peak_margin=max(peak_margin,obs['margin'])
        sessions=calendar[at.date()]-calendar[day]
        reason=('STOP_LOSS' if net<=-stop else 'PROFIT_TARGET' if net>=target else
                'TIME_EXIT' if intra and at.time()==time(14,40) else
                'EXPIRY_RISK' if not intra and (expiry-at.date()).days<=8 else
                'TIME_EXIT' if not intra and sessions>=p['days'] else None)
        if reason:
            return dict(start=start,end=at,regime=sample['regime'],strategy=sid,expiry=sample['expiry'],
                        symbols=symbols,quantity=qty,lots=p['lots'],credit=credit,debit=debit,
                        entry_margin=margin,margin=peak_margin,budget=loss,net=net,gross=credit-debit,
                        fees=fees,slippage=slip,mae=min(0,min(path)),mfe=max(0,max(path)),exit_reason=reason,
                        days=max(1,sessions),entry_session=calendar[day],session=calendar[at.date()],
                        minutes=(at-start).total_seconds()/60,quality='ARCHIVED_DEPTH')
    raise ValueError('Missing completed exit')


def metrics(rows):
    if not rows:
        return None
    rows=sorted(rows,key=lambda r:r['end'])
    base=stats(rows)
    nets=[r['net'] for r in rows]
    n=len(rows)
    wins=[v for v in nets if v>0]
    losses=[-v for v in nets if v<0]
    formula=(len(wins)*mean(wins or [0])-len(losses)*mean(losses or [0]))/n
    require(abs(formula-mean(nets))<1e-6,'Expectancy mismatch')
    # Bartlett HAC on session residuals. Include at least the longest holding window.
    ci=None
    residual=defaultdict(float)
    for r in rows:
        residual[r['session']]+=r['net']-formula
    if len(residual)>=20:
        lag=max(5,max(r['days'] for r in rows),int(n**.25))
        var=sum(v*v for v in residual.values())+2*sum((1-j/(lag+1))*v*residual.get(i-j,0)
            for i,v in residual.items() for j in range(1,lag+1))
        radius=1.96*sqrt(max(var,0))/n
        ci=[formula-radius,formula+radius]
    result={k:base[k] for k in ('count','win_rate','expectancy','factor','drawdown','consecutive_losses','p95','p99','es')}
    result.update(formula=formula,average_win=mean(wins) if wins else None,
        average_loss=mean(losses) if losses else None,reward_risk=mean(wins)/mean(losses) if wins and losses else None,
        loss_rate=100*len(losses)/n,flat=n-len(wins)-len(losses),ci=ci,
        per_lakh=100000*mean(r['net']/r['margin'] for r in rows),margin_pct=base['margin_return'],
        risk_pct=100*mean(r['net']/r['budget'] for r in rows),per_lot=mean(r['net']/r['lots'] for r in rows),
        per_day=mean(r['net']/r['days'] for r in rows))
    return result


def summarize(rows,last):
    rows=sorted(rows,key=lambda r:r['end'])
    if not rows:
        return {}
    days=sorted({r['entry_session'] for r in rows})
    cut=days[int(.8*len(days))]
    train=[r for r in rows if r['session']<cut]
    holdout=[r for r in rows if r['entry_session']>=cut]
    walks=split(rows)
    equity=peak=0
    series=[]
    for i,r in enumerate(rows):
        equity+=r['net'];peak=max(equity,peak)
        if i==len(rows)-1 or rows[i+1]['session']!=r['session']:
            series.append([r['end'].date().isoformat(),equity,equity-peak]+[
                mean(t['net'] for t in rows[:i+1] if t['session']>r['session']-window)
                if r['session']-days[0]+1>=window else None for window in (30,60,120)])
    return dict(overall=metrics(rows),training=metrics(train),out_of_sample=metrics(holdout),
        walks=walks.get('walks',[]),by_regime={k:metrics([r for r in train if r['regime']==k]) for k in PREFER},
        recent={str(d):metrics([r for r in rows if r['session']>last-d]) if last-days[0]+1>=d else None for d in (30,60,120)},
        first=min(r['start'] for r in rows).date().isoformat(),last=rows[-1]['end'].date().isoformat(),
        coverage_days=(rows[-1]['end']-min(r['start'] for r in rows)).days,series=series)


def archive(repo,raw,now,p,hc,holding,spread):
    # Use the existing owner-scoped aggregate table, never persist input quotes.
    cfg={k:v for k,v in p.items() if k not in ('prefer','objective','samples','comparable','holdout','factor','min_net')}
    key='expectancy-v1:'+json.dumps([cfg,holding,spread,{k:hc[k] for k in ('loss','pe','ce','stage','allocation')}],sort_keys=True)
    if raw is None:
        with repo.connect() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hc_walks'").fetchone():
                row=db.execute('SELECT report FROM hc_walks WHERE owner=? AND settings=?',(repo.owner,key)).fetchone()
                if row:
                    return json.loads(row[0])
        return dict(groups={},status='INSUFFICIENT_DATA')
    require(isinstance(raw,dict) and 0<len(raw['samples'])<=5000,'Supply up to 5,000 option snapshots')
    days=[date.fromisoformat(s) for s in raw['sessions']]
    require(days and days==sorted(set(days)) and days[-1]<=now.date(),'Check archived NSE sessions')
    calendar={day:i for i,day in enumerate(days)}
    groups=defaultdict(list);errors=defaultdict(int);seen=set()
    for sample in raw['samples']:
        try:
            if sample['holding']!=holding or timestamp(sample['decision']).astimezone(IST).strftime('%H:%M')!=p['entry']:
                continue
            row=replay(sample,p,hc,raw['schedules'],calendar,now,spread)
            identity=row['strategy'],row['entry_session']
            require(identity not in seen,'Repeated decision for strategy and session')
            seen.add(identity)
            groups[row['strategy']].append(row)
        except (TypeError,ValueError,IndexError,KeyError,ArithmeticError) as exc:
            errors[str(exc)[:120] if isinstance(exc,ValueError) else 'Missing historical fields']+=1
    report=dict(groups={k:summarize(v,len(days)-1) for k,v in groups.items()},errors=dict(errors),
                status='INCOMPLETE_ARCHIVE' if errors else 'REPLAYED' if groups else 'INSUFFICIENT_DATA',
                through=days[-1].isoformat())
    with repo.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS hc_walks(owner TEXT,settings TEXT,report TEXT,PRIMARY KEY(owner,settings))')
        db.execute('INSERT OR REPLACE INTO hc_walks VALUES(?,?,?)',(repo.owner,key,json.dumps(report,allow_nan=False)))
    report['trades']=[dict(r,start=r['start'].isoformat(),end=r['end'].isoformat()) for rows in groups.values() for r in rows]
    return report

