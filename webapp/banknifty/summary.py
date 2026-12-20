"""Indicative basket metrics. Never grant execution permission."""
from math import log, sqrt, isfinite
from statistics import NormalDist




def distribution(m):
    years=m['dte']/365
    if years<=0:
        return None
    forward=(m.get('forward') or {}).get('price')
    iv=m.get('iv')
    if (m.get('quality')=='LIVE' and not m.get('research') and iv and forward
            and isfinite(iv) and iv>0 and isfinite(forward) and forward>0):
        return forward,iv/100*sqrt(years),m.get('underlying','BANKNIFTY')+' ATM IV'
    return None


def add_pop(c,model):
    c.update(pop=None,pop_source=None)
    if not model:
        return
    forward,sd,source=model
    if not (forward>0 and sd>0):
        return
    # The expiry payoff is positive at spot. Asymmetric spreads can
    # remain profitable beyond a hedge, with no root on that side.
    def cdf(k):
        return NormalDist().cdf((log(k/forward)+sd*sd/2)/sd)
    low=max((x for x in c['roots'] if 0<x<c['spot']),default=None)
    high=min((x for x in c['roots'] if x>c['spot']),default=None)
    c.update(pop=100*((cdf(high) if high else 1)-(cdf(low) if low else 0)),pop_source=source)


def indicative_margin(kite,c):
    # Read-only basket calculator. No order intents, tickets or execution payloads.
    legs=[dict(exchange='NFO',tradingsymbol=l['tradingsymbol'],quantity=l['quantity'],
               transaction_type=l['transaction_type'],order_type='LIMIT',product='NRML',
               variety='regular',price=l['price']) for l in sorted(c['legs'],key=lambda l:l['transaction_type'])]
    try:
        result=kite.basket_order_margins(legs)
        amounts=[float(result[k]['total']) for k in ('initial','final')]
        if all(isfinite(v) and v>0 for v in amounts):
            return max(amounts)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).info('BANKNIFTY margin estimate unavailable %s',type(exc).__name__)
    return None
