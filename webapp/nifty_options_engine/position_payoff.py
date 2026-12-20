"""Display-only expiry payoff on the nonnegative settlement domain."""
from collections import defaultdict
from math import inf
from .reconciliation import finite_number as num


def groups(rows):
    result = defaultdict(list)
    for r in rows:
        if r.get('quantity') != 0:
            result[r.get('account_id', ''), r.get('expiry', '')].append(r)
    return result


def contribution(r, x):
    intrinsic = (x-r['strike']) * (1 if r['option_type']=='CE' else -1)
    return r['quantity'] * (max(0, intrinsic)-r['average_price'])


def classify(rows, short, missing):
    if missing:
        return 'UNHEDGED SHORT' if missing == short else 'PARTIALLY HEDGED'
    wings = {}
    for kind in ('PE','CE'):
        pair = sorted((r for r in rows if r['option_type']==kind), key=lambda r:r['quantity'])
        if not pair:
            continue
        if len(pair)!=2 or pair[0]['quantity']>=0 or pair[1]['quantity']<=0:
            break
        sell,buy = pair
        width = (buy['strike']-sell['strike'])*(1 if kind=='CE' else -1)
        if width<=0 or sell.get('product')!=buy.get('product'):
            break
        wings[kind] = (sell['strike'], width, -sell['quantity'], buy['quantity'])
    else:
        if len(wings)==1 and next(iter(wings.values()))[2]==next(iter(wings.values()))[3]:
            return 'BULL PUT SPREAD' if 'PE' in wings else 'BEAR CALL SPREAD'
        if len(wings)==2 and wings['PE'][0]<wings['CE'][0]:
            p,c = wings['PE'],wings['CE']
            if p[1:]==c[1:] and p[2]==p[3] and len({r.get('product') for r in rows})==1:
                return 'BALANCED IRON CONDOR'
            return 'ASYMMETRIC IRON CONDOR'
    return 'CUSTOM MULTI-LEG POSITION'


def analyze(rows, spot):
    shorts = [r for r in rows if r['quantity']<0]
    short = sum(-r['quantity'] for r in shorts)
    missing = sum(r['unmatched_short_qty'] for r in shorts)
    excess = sum(r['free_long_qty'] for r in rows if r['quantity']>0)
    result = dict(strategy=classify(rows,short,missing), uncovered=missing, excess=excess,
                  coverage=100*(short-missing)/short if short else None,
                  suggested=sum(r.get('suggested_hedge_qty',0) for r in shorts),
                  distances=[(r['option_type'],r['strike'],(spot-r['strike'])*(1 if r['option_type']=='PE' else -1))
                             for r in shorts] if spot else [])
    if any((num(r.get('average_price')) or 0)<=0 or
           ('realised' in r and num(r['realised']) is None) for r in rows):
        return result
    realised = sum(float(r.get('realised',0)) for r in rows)
    credit = -sum(r['quantity']*r['average_price'] for r in rows)
    def value(x):
        return realised+sum(contribution(r,x) for r in rows)
    strikes = sorted({0, *(r['strike'] for r in rows)})
    knots = [(k,value(k)) for k in strikes]
    slope = sum(r['quantity'] for r in rows if r['option_type']=='CE')
    peak = inf if slope>0 else max(y for x,y in knots)
    floor = -inf if slope<0 else min(y for x,y in knots)
    roots, flats = [], []
    for i,(x,y) in enumerate(knots):
        end,z = knots[i+1] if i+1<len(knots) else (inf,y+slope)
        if abs(y)<1e-7:
            roots.append(x)
        if abs(z-y)<1e-7:
            if flats and flats[-1][1]==x:
                flats[-1]=(flats[-1][0],end,y)
            else:
                flats.append((x,end,y))
        elif y*z<0 and end!=inf:
            roots.append(x-y*(end-x)/(z-y))
        elif end==inf and slope*y<0:
            roots.append(x-y/slope)
    zones = [(a,b) for a,b,y in flats if abs(y-peak)<1e-7]
    zones.extend((x,x) for x,y in knots if abs(y-peak)<1e-7 and not any(a<=x<=b for a,b in zones))
    anchors = strikes[1:]+roots+([spot] if spot else [])
    pad = max(100,(max(anchors)-min(anchors))*.1)
    lo,hi = max(0,min(anchors)-pad),max(anchors)+pad
    points = [(x,0.0 if x in roots else value(x)) for x in sorted({lo,hi,*strikes[1:],*roots})]
    return dict(result,credit=credit,realised=realised,peak=peak,loss=max(0,-floor),
                roots=roots,flats=flats,zones=sorted(zones),points=points)
