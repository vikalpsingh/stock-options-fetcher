"""Unvalidated index research display. No score grants execution permission."""
from math import isfinite

WEIGHTS = {'Trend':20, 'Historical safety':20, 'IV and premium':15, 'Reward and EV':15,
           'Breadth':10, 'Liquidity':10, 'Events and gaps':10}


def assess(candidate, market, config):
    prefix='nifty_plus' if market.get('underlying')=='NIFTY' else 'bank'
    weights=config.get(prefix+'_edge_weights',WEIGHTS)
    thresholds=config.get(prefix+'_edge_thresholds',[60,70,80])
    if (not isinstance(weights,dict) or weights.keys()!=WEIGHTS.keys()
            or not all(type(x) is int and x>0 for x in weights.values()) or sum(weights.values())!=100
            or not isinstance(thresholds,(list,tuple)) or len(thresholds)!=3
            or not all(type(x) is int for x in thresholds)
            or not 0<thresholds[0]<thresholds[1]<thresholds[2]<=100):
        return None
    c=candidate
    signal=market.get('desk_signal') or {}
    breadth=signal.get('breadth') or {}
    history=(c.get('condor') or {}).get('history')
    close=(market.get('frames',{}).get('day') or {}).get('bars',[])
    # Missing evidence gets zero points and zero coverage. Half the reward
    # weight is reserved for validated out-of-sample EV, currently unavailable.
    factors={}
    if signal.get('decision') and market.get('regime') not in (None,'UNCERTAIN','UNSTABLE'):
        factors['Trend']=float(bool(c.get('aligned')))
    if history:
        factors['Historical safety']=(1-history['touch']/100)*int(history['aligned'])
    if market.get('iv') and len(close)>=21 and c.get('credit',0)>0:
        from statistics import stdev
        from math import log, sqrt
        prices=[b['close'] for b in close[-21:]]
        realized=100*sqrt(252)*stdev(log(b/a) for a,b in zip(prices,prices[1:]))
        factors['IV and premium']=.5*(market['iv']>=realized)+.5*c['profit']/c['credit']
    if c.get('ratio') is not None:
        factors['Reward and EV']=.5*c['ratio']
    if breadth.get('up') is not None and breadth.get('down') is not None:
        delta=(breadth['up']-breadth['down'])/100
        factors['Breadth']={'BOTH':1-abs(delta),'PE':(1+delta)/2,'CE':(1-delta)/2}[c['side']]
    if market.get('quality')=='LIVE' and all(l.get('bid') and l.get('ask') for l in c['legs']):
        factors['Liquidity']=float(bool(c.get('liquid')))
    points={k:round(w*min(.5 if k=='Reward and EV' else 1,max(0,factors[k])),2)
            if k in factors and isfinite(factors[k]) else None for k,w in weights.items()}
    total=round(sum(x or 0 for x in points.values()),2)
    coverage=sum(weights[k]*(.5 if k=='Reward and EV' else 1) for k,v in points.items() if v is not None)
    label=['NO TRADE','Weak','Review','Strong'][sum(total>=cut for cut in thresholds)]
    if c.get('blocks') or not c.get('eligible') or c['stage_loss']>c['stage_cap']:
        label='NO TRADE'
    return dict(points=points,total=total,coverage=coverage,label=label,weights=weights)

