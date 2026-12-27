"""BANKNIFTY Best-Fit IC. Research only. No broker write permissions."""
from collections import Counter
from datetime import datetime
from functools import lru_cache
import json
from math import isfinite
from statistics import mean
from uuid import uuid4

from nifty3.capital import finite
from .market import RATE,require
from .movement import percentile

WEIGHTS={'BALANCED':[40,30,15,15],'CONSERVATIVE':[55,15,10,20],'OPPORTUNITY':[20,40,20,20]}
DEFAULTS=dict(mode='BALANCED',conservative=90,opportunity=None,weights=WEIGHTS,
              capital=2500000,target=50000,shock=2,horizon=10,years=2)


def validate(raw):
    require(isinstance(raw,dict) and set(raw)<=set(DEFAULTS),'Invalid income settings.')
    p={**DEFAULTS,**raw}
    require(p['mode'] in WEIGHTS and p['horizon'] in (5,10,15,20) and p['years'] in (1,2,3,5),
            'Select a valid mode and holding horizon.')
    require(p['conservative'] in (90,95) and (p['opportunity'] is None or
            finite(p['opportunity']) is not None and 0<=p['opportunity']<=100),'Invalid joint thresholds.')
    require(isinstance(p['weights'],dict) and set(p['weights'])==set(WEIGHTS),'All mode weights required.')
    for weights in p['weights'].values():
        require(isinstance(weights,list) and len(weights)==4 and all(type(w) in (int,float) and 0<=w<=100 for w in weights)
                and abs(sum(weights)-100)<1e-7,'Each set of four weights must sum to 100%.')
    require(all(finite(p[k]) is not None and 0<p[k]<=1e10 for k in ('capital','shock','target'))
            and p['shock']<=25,'Check planning capital, target and spot shock.')
    return p


def preferences(repo,changes=None):
    # Same versioned preference table, distinct key. Never change scheduled strategy settings.
    from .strategy import preferences as strategy_settings
    strategy_settings(repo)
    key=repo.owner+'/best-fit'
    with repo.connect() as db:
        if changes is not None:
            db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT revision,settings FROM banknifty_preferences WHERE owner=?',(key,)).fetchone()
        rev,p=(row[0],json.loads(row[1])) if row else (0,DEFAULTS)
        if changes is not None:
            require(changes.get('revision')==rev,'Income settings changed. Refresh the page.')
            p=validate(changes['settings'])
            rev+=1
            db.execute('INSERT OR REPLACE INTO banknifty_preferences VALUES(?,?,?)',(key,rev,json.dumps(p)))
        return dict(revision=rev,settings=p)


def threshold(mode,p):
    return {'BALANCED':80,'CONSERVATIVE':p['conservative'],'OPPORTUNITY':p['opportunity'] or 0}[mode]


def coverage(windows,pe,ce):
    require(windows,'Completed daily history unavailable.')
    # A high/low exactly on a short is a touch. Both outcomes use the same future days.
    n=len(windows)
    a=sum(d<pe-1e-9 for u,d in windows)
    b=sum(u<ce-1e-9 for u,d in windows)
    joint=sum(d<pe-1e-9 and u<ce-1e-9 for u,d in windows)
    return dict(pe_safe=100*a/n,ce_safe=100*b/n,joint=100*joint/n,windows=n,pe_otm=pe,ce_otm=ce)


def walk_forward(windows,horizon,p,pe,ce):
    """Expanding training set. Purge overlapping labels before the decision date."""
    results={mode:[] for mode in WEIGHTS}
    for i in range(120+horizon,len(windows),horizon):
        past=windows[:i-horizon+1]
        for mode in WEIGHTS:
            cutoff=threshold(mode,p)
            down,up=pe,ce
            for q in range(50,101,5):
                prior=coverage(past,down,up)
                if prior['joint']>=cutoff or q==100:
                    break
                down=max(pe,percentile([d for u,d in past],q))
                up=max(ce,percentile([u for u,d in past],q))
            if prior['joint']>=cutoff and max(down,up)<=8:
                actual=coverage([windows[i]],down,up)
                results[mode].append((prior['joint'],actual['joint'],down,up))
    return {k:dict(count=len(v),forecast=mean(x[0] for x in v) if v else None,
                   realized=mean(x[1] for x in v) if v else None,
                   pe=mean(x[2] for x in v) if v else None,ce=mean(x[3] for x in v) if v else None)
            for k,v in results.items()}


def stress_model(m,p):
    from nifty3.options_analytics import price
    shifts=sorted({-1500,-1000,-500,0,500,1000,1500,m['spot']*p['shock']/100,-m['spot']*p['shock']/100})
    @lru_cache(None)
    def prices(symbol):
        l=m['chain'][symbol]
        f=m['forward']['price']
        require(f>0 and m['dte']>0 and l['iv']>0,'Stress model unavailable.')
        return [price(f*(1+x/m['spot']),l['strike'],m['dte']/365,RATE,(l['iv']+v)/100,l['instrument_type'])
                for x in shifts for v in (0,2,5,10)]
    def model(c):
        try:
            series=[prices(l['tradingsymbol']) for l in c['legs']]
            net=[sum((value-l['price'])*l['quantity']*(1 if l['transaction_type']=='BUY' else -1)
                     for value,l in zip(values,c['legs']))-c['costs'] for values in zip(*series)]
            require(all(isfinite(x) for x in net),'Invalid model.')
            return dict(loss=max(0,-min(net)),rows=[[x,*net[i*4:i*4+4]] for i,x in enumerate(shifts)])
        except (ValueError,TypeError,KeyError,ArithmeticError):
            return None
    return model


def components(c,m,paths,stress):
    if not stress or not c.get('margin') or not m.get('spread_limit') or not paths:
        return None
    if not all(l.get('ask') and l.get('bid') and l['ask']>=l['bid']>0 for l in c['legs']):
        return None
    worst=max(100*(l['ask']/l['bid']-1) for l in c['legs'])
    liquidity=max(0,100*(1-worst/m['spread_limit']))
    protection=100*c['loss']/(c['loss']+stress['loss'])
    # Bounded ratios, no min/max rescaling when an unrelated candidate changes.
    return dict(history=paths['joint'],reward=100*c['profit']/(c['profit']+c['loss']),
                efficiency=100*c['profit']/(c['profit']+c['margin']),
                resilience=(liquidity+protection)/2,liquidity=liquidity,protection=protection)


def score(parts,weights):
    if not parts:
        return None
    return sum(parts[k]*w for k,w in zip(('history','reward','efficiency','resilience'),weights))/100


def describe(c,mode,p,paths,model,m):
    parts=components(c,m,paths,model)
    weights=p['weights'][mode]
    unwind=0
    for leg in c['legs']:
        long=leg['transaction_type']=='BUY'
        side='bid' if long else 'ask'
        if not leg.get(side) or (leg.get(side+'_qty') or 0)<leg['quantity']:
            unwind=None
            break
        unwind+=(1 if long else -1)*leg[side]*leg['quantity']
    return dict(paths,liquidation_net=None if unwind is None else c['profit']+unwind,mode=mode,minimum=threshold(mode,p),score=score(parts,weights),parts=parts,
                weights=weights,stress=model,horizon=p['horizon'],floor=(c.get('quick') or {}).get('floor'),
                quality=m['quality'])


def compare(repo,m,policy,p,price,history,clock):
    from .strategy import configured
    cfg=policy['risk']
    reasons={mode:Counter() for mode in WEIGHTS}
    result=dict(winners={},reasons=reasons,examined=0,verified=0,settings=p,walk={},limited=False)
    if not history or not history.get('windows'):
        for r in reasons.values():
            r['Daily OHLC missing or last completed session unavailable']+=1
        return result
    windows=history['windows']
    result['walk']=walk_forward(windows,p['horizon'],p,cfg.get('pe_otm') or cfg['otm'],cfg.get('ce_otm') or cfg['otm'])
    result['study']={k:history[k] for k in ('start','end','horizon','up','down','count','levels','expiry')}
    model=stress_model(m,p)
    @lru_cache(None)
    def paths(pe,ce):
        return coverage(windows,pe,ce)
    groups,notes=configured(m,policy,'BOTH',search=True,stream_premium=True,income_search=True)
    pool=[]
    for c in groups['BOTH']:
        result['examined']+=1
        wings=c['budget']['sides']
        path=paths(wings['PE']['otm'],wings['CE']['otm'])
        blockers=list(c['blocks'])
        if max(path['pe_otm'],path['ce_otm'])>8+1e-8:
            blockers.append('Short beyond 8% OTM')
        if not c['aligned']:
            blockers.append('Direction unconfirmed for condor research')
        if blockers:
            for r in reasons.values():
                r.update(blockers)
            continue
        test=model(c)
        if not test:
            for r in reasons.values():
                r['STRESS MODEL UNAVAILABLE']+=1
            continue
        # Optimistic bound only for the broker shortlist, never displayed as a score.
        parts=components(dict(c,margin=1),m,path,test)
        if parts is None:
            for r in reasons.values():
                r['Liquidity data unavailable']+=1
            continue
        parts['efficiency']=100
        bounds={}
        for name in WEIGHTS:
            if path['joint']>=threshold(name,p):
                bounds[name]=score(parts,p['weights'][name])
            else:
                reasons[name]['Joint no-touch below '+str(threshold(name,p))+'%']+=1
        if bounds:
            pool.append((c,path,test,bounds))
    for r in reasons.values():
        r.update(notes)
    # Interleave mode leaders. Bound Kite requests per snapshot. Every winner
    # must pass the same fresh prefix-margin and cash checks as the V6 ticket.
    streams={name:iter(sorted((row for row in pool if name in row[3]),
                  key=lambda row:row[3][name],reverse=True)) for name in WEIGHTS}
    seen=set()
    while streams and len(seen)<6:
        for name in list(streams):
            item=next(streams[name],None)
            if item is None:
                del streams[name]
                continue
            c,path,test,bounds=item
            if c['id'] in seen:
                continue
            seen.add(c['id'])
            price(c)
            result['verified']+=1
            for mode in bounds:
                if not c['eligible']:
                    reasons[mode].update(c['blocks'])
                    continue
                info=describe(c,mode,p,path,test,m)
                old=result['winners'].get(mode)
                if info['score'] is not None and (not old or info['score']>old['income']['score']):
                    result['winners'][mode]=dict(c,income=info)
            if len(seen)>=6:
                break
    result['limited']=len(seen)<len(pool)
    if result['winners']:
        from nifty_options_engine.directional_trend import timestamp
        if (clock()-timestamp(m['asof'])).total_seconds()>15:
            result['winners'].clear()
            for r in reasons.values():
                r['Market snapshot expired during validation']+=1
        with repo.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS banknifty_income_picks(owner TEXT, id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            for mode,c in result['winners'].items():
                key=uuid4().hex
                ref=dict(settings=p,mode=mode,id=c['id'],expiry=c['expiry'],study=history['version'],end=history['end'],
                         policy=c['policy'],original=c['income'])
                db.execute('INSERT INTO banknifty_income_picks VALUES(?,?,?)',(repo.owner,key,json.dumps(ref)))
                c['policy']=dict(c['policy'],income_id=key)
    return result


def attach(repo,c,m):
    with repo.connect() as db:
        row=db.execute('SELECT data FROM banknifty_income_picks WHERE owner=? AND id=?',
                       (repo.owner,c['policy']['income_id'])).fetchone()
        require(row,'Generate this income basket again.')
        ref=json.loads(row[0])
        require(all(c['policy'].get(k)==ref.get('policy',{}).get(k) for k in
                    ('risk','lots','holding','basis','value','capital','stop','revision')),
                'Basket settings changed. Generate again.')
        require(c['id']==ref['id'] and c['expiry']==ref['expiry'] and ref['end']==m['session']['last_trading_date'],
                'Income candidate or historical session changed. Generate again.')
        study=db.execute('SELECT study FROM banknifty_movement WHERE owner=? AND version=?',
                         (repo.owner,ref['study'])).fetchone()
    require(study,'Historical evidence unavailable. Generate again.')
    p=ref['settings']
    latest=preferences(repo)['settings']
    require(all(latest[k]==p[k] for k in ('years','horizon','weights','shock','conservative','opportunity')),
            'Research settings changed. Generate again.')
    sides=c['budget']['sides']
    path=coverage(json.loads(study[0])['windows'],sides['PE']['otm'],sides['CE']['otm'])
    info=describe(c,ref['mode'],p,path,stress_model(m,p)(c),m)
    info['original_score']=ref['original']['score']
    c['income']=info
    if path['joint']<info['minimum'] or info['score'] is None or not c.get('quick'):
        c['blocks'].append('Income threshold or stress evidence unavailable. Generate again.')
        c['eligible']=False



def observe(row,spot):
    """Only positive evidence counts. Silence between samples cannot prove no touch."""
    if not row['preview'].get('income') or row['state']!='OPEN' or not spot:
        return False
    hits=row.setdefault('observed_touches',[])
    old=len(hits)
    for side,wing in row['preview']['budget']['sides'].items():
        if side not in hits and (spot<=wing['short'] if side=='PE' else spot>=wing['short']):
            hits.append(side)
    return len(hits)!=old


def performance(rows):
    result={}
    for mode in WEIGHTS:
        group=[r for r in rows if (r.get('income') or {}).get('mode')==mode]
        if not group:
            result[mode]=dict(count=0)
            continue
        group.sort(key=lambda r:r['closed'])
        values=[r['net'] for r in group]
        wins=[v for v in values if v>0]
        losses=[v for v in values if v<0]
        peak=balance=drawdown=0
        for v in values:
            balance+=v
            peak=max(balance,peak)
            drawdown=max(drawdown,peak-balance)
        def avg(key):
            samples=[r[key] for r in group if r.get(key) is not None]
            return mean(samples) if samples else None
        result[mode]=dict(count=len(group),net=balance,win_rate=100*len(wins)/len(group),
            avg_win=mean(wins) if wins else None,avg_loss=mean(losses) if losses else None,
            expectancy=mean(values),profit_factor=sum(wins)/-sum(losses) if losses else None,
            drawdown=drawdown,rom=avg('margin_return_pct'),credit=avg('entry_credit'),
            execution_slippage=avg('execution_slippage'),minutes=avg('holding_minutes'),
            incomplete=100*sum(r['incomplete'] for r in group)/len(group),
            joint=mean(r['income']['joint'] for r in group),observed_hits=sum(bool(r['touches']) for r in group),
            reasons=dict(Counter(r['reason'] or 'unknown' for r in group)),
            regimes=dict(Counter(r['regime'] or 'unknown' for r in group)))
    return result

