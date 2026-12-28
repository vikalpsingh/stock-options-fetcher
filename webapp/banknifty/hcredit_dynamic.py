"""HC PAPER candidate selection. No order API access or automatic submission."""
from datetime import date
from .hcredit import nearest_hundred, usable, curves
from .hcredit_regime import classify, config
from .engine import evaluate
from .sequence import optimize
from .market import RATE, require

WIDTHS=(600,300,400,500,700,800,900)
NAMES={'PE':'Bull put credit spread','CE':'Bear call credit spread','BOTH':'Iron condor'}


def family(regime):
    if regime.endswith('_BULLISH'):
        return 'PE'
    if regime.endswith('_BEARISH'):
        return 'CE'
    if regime in ('RANGE_BOUND','NARROW_RANGE','VOLATILE'):
        return 'BOTH'


def choices(m,state,p):
    side=family(state['regime'])
    if not side:
        return
    kinds=('PE','CE') if side=='BOTH' else (side,)
    centre=nearest_hundred(m['future_fly']['price'])
    index={(l['instrument_type'],l['strike']):l for l in m['chain'].values()
           if l['expiry']==m['expiry'] and l['instrument_type'] in kinds}
    offsets=[600,900,300,1200]+([1500,2000] if p['far'] else [])
    if state['regime']=='NARROW_RANGE':
        offsets=[300,600,900,1200]+offsets[4:]
    if state['regime']=='VOLATILE':
        offsets=[x for x in offsets if x>=1200]
    if p['holding']=='POSITIONAL':
        by_side={}
        for kind in kinds:
            sign=-1 if kind=='PE' else 1
            def quality(l):
                dist=sign*(l['strike']-centre)
                # Prefer clearance beyond technical levels, directional P90 and
                # expected move adjusted by same-side IV skew.
                level=state['support' if kind=='PE' else 'resistance']
                goal=max(sign*(level-centre),state['down' if kind=='PE' else 'up'],
                         state['expected']*l['iv']/m['iv'])
                return (dist<goal,abs(dist-goal))
            by_side[kind]=sorted([l for (k,s),l in index.items() if k==kind and
                sign*(s-centre)>0 and l.get('iv') and .10<=abs(l.get('delta') or 0)<=.18
                and (state['regime']!='VOLATILE' or sign*(s-centre)>=1200)],key=quality)[:4]
        from itertools import product
        shorts=([l['strike'] for l in combo] for combo in product(*(by_side[k] for k in kinds)))
    else:
        shorts=([centre+(-x if k=='PE' else x) for k in kinds] for x in offsets)
    for strikes in shorts:
        for width in WIDTHS:
            keys=[(kind,k) for kind,s in zip(kinds,strikes) for k in (s+(-width if kind=='PE' else width),s)]
            legs=[index.get(key) for key in keys]
            offset=min(abs(s-centre) for s in strikes)
            name=NAMES[side]
            if side=='BOTH':
                name=('Delta-based' if p['holding']=='POSITIONAL' else 'Near ATM' if offset==300
                      else 'Far OTM' if offset>=1200 else 'Moderate OTM')+' iron condor'
            yield dict(side=side,name=name,offset=offset,width=width,
                       strikes=[dict(kind=k,strike=s,side='SELL' if i%2 else 'BUY',
                                     delta=l.get('delta') if l else None) for i,((k,s),l) in enumerate(zip(keys,legs))],
                       symbols=[l['tradingsymbol'] for l in legs if l],blocks=[])


def edge(r,history,p):
    """All factors clipped to 0..1. Expectancy saturates at +10% of risk.
    Drawdown (5 risk units) and expected shortfall (1 unit) share 20 points.
    Missing validation never gets imputed points or a total score.
    """
    def clip(x):
        return max(0,min(1,x))
    parts=dict(regime=15*r['fit'],execution=15*clip(1-r['peak']/r['cap']),
               distance=10*clip(r['offset']/r['expected']),reward=10*clip(r['net']/r['loss']),
               liquidity=5*clip(1-r['spread']/r['spread_limit']-r['costs']/r['gross']))
    r.update(score=None,components=parts,expectancy=None,label='EDGE UNVALIDATED')
    if not history or not history.get('validated'):
        return
    r['expectancy']=history['expectancy']
    parts.update(expectancy=25*clip(history['expectancy_r']/.10),
                 tail=10*clip(1-history['drawdown_r']/5)+10*clip(1-history['es_r']))
    r['score']=round(sum(parts.values()),2)
    r['label']=next((label for key,label in [('high','HIGH EDGE'),('good','GOOD EDGE'),('watch','WATCH')]
                     if r['score']>=p[key]),'NO TRADE')
    if history['expectancy']<=0 or r['score']<p['good']:
        r['blocks'].append('Non-positive validation expectancy or below good-edge threshold')


def stress_path(m,c,state,shock,plan):
    from nifty3.options_analytics import price
    next_day=m['session'].get('next_trading_date')
    require(next_day and m.get('forward'),'Missing next session or forward')
    years=(date.fromisoformat(m['expiry'])-date.fromisoformat(next_day)).days/365
    require(years>0,'Expiry too close for stress test')
    by_symbol={l['tradingsymbol']:l for l in c['legs']}
    path=[by_symbol[s] for s in plan['symbols']]
    stages=[]
    for n,loss in enumerate(plan['losses']):
        row=dict(symbol=plan['symbols'][n],risk=loss,
                 partial=max(loss,plan['losses'][n-1] if n else c['costs']))
        for k in ('gap90','gap95'):
            pnls=[]
            for sign in (-1,1):
                scenario=m['forward']['price']*(1+sign*state[k]/m['spot'])
                for bump in (0,shock):
                    pnls.append(-c['costs']+sum(l['quantity']*(1 if l['transaction_type']=='BUY' else -1)*
                        (price(scenario,l['strike'],years,RATE,(l['iv']+bump)/100,l['option_type'])-l['price'])
                        for l in path[:n+1]))
            row[k]=min(pnls)
        stages.append(row)
    return stages


def screen(m,r,state,p,hc,policy,info,lots,*,capture=None,diagnostic=False):
    require(len(r['symbols'])==len(r['strikes']),'Missing listed contracts')
    require(all(usable(m['chain'][s]) and m['chain'][s]['age']<=5 for s in r['symbols']),
            'Stale quote or missing depth')
    require(all((x['strike']-m['spot'])*(1 if x['kind']=='CE' else -1)>0
                for x in r['strikes'] if x['side']=='SELL'),'Short is no longer OTM')
    both=r['side']=='BOTH'
    target=capture if capture is not None else (25 if p['holding']=='INTRADAY' else p['capture'])
    params=dict(hc,width=r['width'],lots=lots,target=target,offset=r['offset'],smart=True)
    # smart selects executable depth. Only four-leg entries use the serial journal.
    proposal=dict(policy,hcredit=params,serial=both,lots=lots,holding=p['holding'],value=target)
    c=evaluate(m,r['symbols'],proposal)
    cap=min(c['stage_cap'],m.get('remaining') or 0)
    net,loss=c['profit'],c['loss']
    floor=max(hc['credit']*lots,(7000*lots if both else 0),loss*hc['stop']*hc['ratio']/target)
    plan=optimize(c['legs'],c['costs'],breakdown=True) if both else dict(
        symbols=r['symbols'],losses=[c['entry_outlay'],loss],peak=c['stage_loss'])
    r.update(net=net,loss=loss,cap=cap,peak=plan['peak'],debit=c['entry_outlay']-c['costs'],
             costs=c['costs'],gross=c['credit'],lots=lots,plan=plan,expected=state['expected'],
             spread=max(100*(l['ask']/l['bid']-1) for l in c['legs']),spread_limit=m['spread_limit'],
             target=net*target/100,stop=loss*hc['stop']/100)
    r['blocks'].extend(c['blocks'])
    if r['peak']>cap or loss>cap:
        r['blocks'].append(f'Peak or final loss exceeds ₹{cap:,.2f}')
    if net<floor:
        r['blocks'].append(f'Net below ₹{floor:,.2f} required')
    for side,b in c['budget']['sides'].items():
        if b['loss']>hc[side.lower()]:
            r['blocks'].append(side+' page loss limit exceeded')
    if not diagnostic and all(l.get('iv') for l in c['legs']):
        r['steps']=stress_path(m,c,state,info['config']['shock'],plan)
        if any(min(x['gap90'],x['gap95'])<-cap for x in r['steps']):
            r['blocks'].append('Intermediate gap stress exceeds allowance')
        if min(r['steps'][-1][k] for k in ('gap90','gap95'))<=-r['stop'] or any(
                abs(l['strike']-m['spot'])<=state['gap95'] for l in c['legs'][::2]):
            r['blocks'].append('Gap stress hits stop or reaches hedge')
    if p['holding']=='POSITIONAL':
        hedge_fit=sum(.03<=abs(l.get('delta') or 0)<=.06 for l in c['legs'][::2])/len(c['legs'][::2])
        r['fit']=.7+.2*hedge_fit+.1*int(21<=m['dte']<=35)
    else:
        r['fit']=1 if (r['offset']==300 if state['regime']=='NARROW_RANGE' else
                       r['offset'] in (600,900) or state['regime']=='VOLATILE') else .75
    c.update(hcredit=params,strategy_type=r['name'],stop=r['stop'],conservative=dict(net=net,risk=loss),
             dynamic_floor=floor)
    return c


def evaluate_desk(m,info,hc,policy,price,raw,clock,history=None,selected=None):
    from nifty_options_engine.directional_trend import timestamp
    from .strategy import exit_limits
    from .condor import sessions
    p=config(raw)
    state=classify(m,info,p,clock())
    rows=[]
    report=dict(**state,rows=rows,top=[],selected=None,expiry=m['expiry'],dte=m['dte'],holding=p['holding'])
    report['day']=clock().date().isoformat()
    if state['action']!='EVALUATE':
        return report,None
    now=clock()
    report['action']='NO_TRADE'
    if not sessions(now.date(),m['expiry'],True):
        report['reasons']=['Trading calendar unverified']
        return report,None
    if p['holding']=='INTRADAY':
        end=m['session'].get('close_time')
        if not end or now.hour*60+now.minute>=int(end[:2])*60+int(end[3:5])-exit_limits(dict(policy=policy))[0]:
            report['reasons']=['Intraday exit window or session close unavailable']
            return report,None
    if selected:
        require(selected.get('regime')==state['regime'],'Regime changed. Refresh and review.')
    book={}
    for lots in range(hc['lots'],0,-1):
        candidates=[]
        for r in choices(m,state,p):
            if selected and (r['symbols']!=selected['symbols'] or lots!=selected['lots']):
                continue
            rows.append(r)
            try:
                c=screen(m,r,state,p,hc,policy,info,lots)
                if r['blocks']:
                    continue
                key=history_key(p['holding'],state['regime'],r['side'],r['offset'],r['width'],m['dte'])
                capture=25 if p['holding']=='INTRADAY' else p['capture']
                key+=f"|{min(10000,hc['loss']*lots)}|{capture}|{int(p['holding']=='POSITIONAL')}"
                edge(r,(history or {}).get(key),p)
                if not r['blocks']:
                    candidates.append((r,c))
            except (KeyError,TypeError,ArithmeticError,ValueError) as e:
                r['blocks'].append(str(e) if isinstance(e,ValueError) else 'Missing quote or stress inputs')
        # Budget staged margin requests. Only checked candidates may be selected.
        candidates.sort(key=lambda pair: (-(pair[0].get('score') or 0),-pair[0]['fit'],
                        -sum(pair[0]['components'].values()),pair[0]['peak']))
        attempts=0
        for r,c in candidates:
            if attempts>=4 or len(report['top'])>=3:
                r['blocks'].append('Staged margin not checked · preview budget')
                continue
            attempts+=1
            try:
                c=price(c)
                r['margin']=c['margin']
                r['portfolio_stress']=c.get('stress')
                if m.get('positions') and not r['portfolio_stress']:
                    r['blocks'].append('Correlated portfolio stress unavailable')
                if r['portfolio_stress'] and min(r['portfolio_stress'].values())<-(m.get('remaining') or 0):
                    r['blocks'].append('Correlated portfolio stress exceeds remaining capacity')
                r['blocks'].extend(c['blocks'])
                require(not r['blocks'] and c.get('quick') and c['eligible'] and c['margin'] and
                        c['margin']<=(m.get('funds') or 0)*hc['allocation']/100,'Funding or execution gate failed')
                require(all(-1<=(clock()-timestamp(l['asof'])).total_seconds()<=5 for l in c['legs']),
                        'Expired during margin preview')
                c['quick'].update(pricing='HC_DEPTH',floor=max(c['quick']['floor'],c['dynamic_floor']))
                r['curves']=curves(c,m)
                c['policy']['hc_dynamic']=dict(options=p,settings=hc,regime=state['regime'],
                    symbols=r['symbols'],lots=lots,day=now.date().isoformat(),gap=info['config'])
                book[rows.index(r)]=c
                report['top'].append(rows.index(r))
            except (KeyError,ValueError,TypeError,ArithmeticError) as e:
                r['blocks'].append(str(e) if isinstance(e,ValueError) else 'Margin or quote unavailable')
        if report['top'] or selected:
            break
    at=clock()
    for idx in list(report['top']):
        if any(not -1<=(at-timestamp(t)).total_seconds()<=5 for t in
               [m['future_fly']['at']]+[l['asof'] for l in book[idx]['legs']]):
            rows[idx]['blocks'].append('Prices expired · refresh')
            report['top'].remove(idx)
    if report['top']:
        idx=report['top'][0]
        report.update(selected=idx,action='PAPER ONLY' if rows[idx]['score'] is None else 'TRADE · PAPER')
        return report,book[idx]
    report['reasons'].insert(0,'No eligible listed combination')
    return report,None


def history_key(holding,regime,side,offset,width,dte):
    bucket='DAY' if holding=='INTRADAY' else '21-35' if 21<=dte<=35 else 'SHORT' if dte<21 else 'LONG'
    return '|'.join(map(str,(bucket,regime,side,offset,width)))


class MarginSnapshot:
    """Memoize identical read-only prefixes for one scan, never review or entry."""
    def __init__(self,kite):
        self.kite=kite
        self.results={}

    def basket_order_margins(self,orders):
        key=tuple(tuple(sorted(o.items())) for o in orders)
        if key not in self.results:
            self.results[key]=self.kite.basket_order_margins(orders)
        return self.results[key]

