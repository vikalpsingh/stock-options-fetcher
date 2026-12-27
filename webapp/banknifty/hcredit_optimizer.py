"""On-demand BNF-HCredit research. No journal writes or order APIs."""
from math import isfinite
from .engine import evaluate
from .hcredit import FUTURE_CONDOR, PremiumEquilibriumService, qualify, settings, condor_future
from .market import require
from .sequence import optimize
from .strategy_action_recommendation_service import stress, decide

OFFSETS=(300,600,900,1200)
WIDTHS=(300,400,500,600)


def combinations(raw):
    require(isinstance(raw,dict),'Check optimizer inputs.')
    def values(name,allowed):
        v=raw.get(name,list(allowed))
        require(isinstance(v,list) and 0<len(v)<=4 and all(type(x) is int and x in allowed for x in v),
                'Choose at least one valid '+name)
        return [x for x in allowed if x in v]
    return [(o,w) for o in values('offsets',OFFSETS) for w in values('widths',WIDTHS)]


def quantify(c,m,points,shock):
    """Old envelope = both premiums + costs + larger one-wing residual liability.
    A serial failure leaves a prefix. With one pending leg, partial-fill losses
    are bounded by the previous and next prefix losses (convex in filled qty).
    """
    legs=c['legs']
    plan=optimize(legs,c['costs'],breakdown=True)
    lookup={l['tradingsymbol']:l for l in legs}
    ordered=[lookup[s] for s in plan['symbols']]
    debit=sum(l['quantity']*l['price'] for l in legs if l['transaction_type']=='BUY')
    standard=c['sequence']['standard_peak']
    steps=[]
    cash=-c['costs']
    previous=c['costs']
    for i,l in enumerate(ordered):
        cash+=l['price']*l['quantity']*(1 if l['transaction_type']=='SELL' else -1)
        partial=[dict(x,quantity=x['quantity'] if x in ordered[:i+1] else 0) for x in legs]
        a=dict(c['conservative'],net=cash)
        test=stress(dict(legs=partial,conservative=a),m,points,shock)
        loss=plan['losses'][i]
        steps.append(dict(side=l['transaction_type']+' '+l['option_type'],strike=l['strike'],
                          risk=loss,partial=max(previous,loss),mtm=test.get('worst')))
        previous=loss
    lots=c['lots']
    # Same fills and pro-rata costs: every completed lot has the same losing
    # tail as the next partial wing. Do not reuse or subtract any cash twice.
    staggered=[(n*plan['losses'][-1]+x)/lots for n in range(lots) for x in plan['losses']]
    return dict(steps=steps,paths=plan['paths'],debit=debit,peak=plan['peak'],standard=standard,
                staggered=max(staggered),reduction=100*(standard-plan['peak'])/standard if standard else 0)


def rank(rows):
    valid=[r for r in rows if not r['blocks'] and all(type(r.get(k)) in (int,float)
           and isfinite(r[k]) for k in ('peak','pop','loss','net','spread'))]
    for r in valid:
        r['score']=0
    for key,weight,higher in [('peak',30,False),('pop',25,True),('loss',20,False),
                              ('net',15,True),('spread',10,False)]:
        if not valid:
            break
        values=[r[key] for r in valid]
        lo,hi=min(values),max(values)
        for r in valid:
            normalized=(r[key]-lo)/(hi-lo) if hi>lo else None
            r['score']+=weight*(1 if normalized is None else normalized if higher else 1-normalized)
    return max(valid,key=lambda r:(r['score'],-r['peak'],r['net']),default=None)


def check_market(c,m,info):
    # Also used at review and submission. A past ranking cannot authorize entry.
    if not info or not info.get('live'):
        return ['Regular-session gap and IV data required']
    blocks=[]
    levels=info['history'].get('levels',{})
    for k in (90,95):
        test=stress(c,m,m['spot']*levels.get(k,0)/100,info['config']['shock'])
        if test.get('worst') is None:
            blocks.append(f'P{k} stress unavailable')
        elif test['breach'] or test['worst']<=-test['stop']:
            blocks.append(f'P{k} stress exceeds tolerance')
    if not blocks:
        signal=decide(info,c,test,[])
        if signal['action']!='TRADE':
            blocks.append(signal['reason'])
    return blocks


def grid(m,p,policy,price,info,raw,clock):
    from nifty_options_engine.directional_trend import timestamp
    engine=PremiumEquilibriumService(m,p)
    rows=[]
    info=info or {}
    levels=info.get('history',{}).get('levels',{})
    shock=info.get('config',{}).get('shock',2)
    points={k:m['spot']*levels[k]/100 if k in levels else None for k in (90,95)}
    centre=condor_future(engine.future).get('strike')
    for offset,width in combinations(raw):
        r=dict(offset=offset,width=width,blocks=[])
        rows.append(r)
        if centre:
            r['strikes']=[centre-offset-width,centre-offset,centre+offset,centre+offset+width]
        try:
            cfg=settings(dict(p,method=FUTURE_CONDOR,centre=0,smart=True,offset=offset,width=width))
            symbols=engine.legs(cfg)
            require(info.get('live') and not m.get('research'),'Fresh regular-session quotes required')
            c=evaluate(m,symbols,dict(policy,hcredit=cfg,serial=True))
            # Do not request four staged Kite margin previews for a vetoed path.
            if not c['blocks'] and c['stage_loss']<=c['stage_cap'] and c['profit']>=max(7000,p['credit'])*p['lots']:
                c=price(c)
            c=qualify(c,m,cfg)
            a=c['conservative']
            r.update(net=a['net'],gross=a['gross'],loss=a['risk'],margin=c['margin'],costs=c['costs'],
                     slippage=c['slippage'],pop=c['pop'],symbols=symbols,
                     spread=max(100*(l['ask']/l['bid']-1) for l in c['legs']))
            r.update(quantify(c,m,points[95],shock))
            r['blocks']=list(dict.fromkeys(c['blocks']))
            if not c['eligible'] and not r['blocks']:
                r['blocks'].append('Failed entry checks')
            for k in (90,95):
                test=stress(c,m,points[k],shock)
                r['p'+str(k)]=test.get('worst')
                if test.get('worst') is None:
                    r['blocks'].append(f'P{k} stress unavailable')
                elif test['breach'] or test['worst']<=-a['stop']:
                    r['blocks'].append(f'P{k} stress exceeds tolerance')
            if not r['blocks']:
                signal=decide(info,c,test,[])
                if signal['action']!='TRADE':
                    r['blocks'].append(signal['reason'])
            if not r['blocks'] and not all(-1<=(clock()-timestamp(at)).total_seconds()<=5
                    for at in [engine.future['at']]+[l['asof'] for l in c['legs']]):
                r['blocks'].append('Quotes expired during staged margin preview')
        except (ValueError,KeyError,ArithmeticError,TypeError) as exc:
            r['blocks'].append(str(exc) if isinstance(exc,ValueError) else 'Incomplete market or risk data')
    if (clock()-timestamp(m['asof'])).total_seconds()>15:
        for r in rows:
            if not r['blocks']:
                r['blocks'].append('Quote snapshot expired. Refresh optimizer.')
    best=rank(rows)
    action='WAIT' if info.get('action')=='WAIT' else 'NO TRADE'
    if best:
        action='TRADE' if p['method']==FUTURE_CONDOR and (p['offset'],p['width'])==(best['offset'],best['width']) else 'CHANGE STRIKE'
    return dict(rows=rows,best=rows.index(best) if best else None,action=action,regime=m['regime'],
                centre=centre,expiry=m['expiry'],asof=m['asof'])
