"""Deterministic Black-76 analytics. Rates are explicit, never inferred from VIX."""
from math import exp, log, sqrt, pi, erf, isfinite


def price(forward, strike, years, rate, sigma, kind):
    if kind not in {'CE','PE'} or not all(isfinite(x) for x in (forward,strike,years,rate,sigma)):
        raise ValueError('Invalid model inputs')
    if forward <= 0 or strike <= 0 or years < 0 or sigma <= 0:
        raise ValueError('Invalid model domain')
    if years == 0:
        return max(0, (forward-strike) * (1 if kind=='CE' else -1))
    n=lambda x:(1+erf(x/sqrt(2)))/2
    d1=(log(forward/strike)+sigma*sigma*years/2)/(sigma*sqrt(years));d2=d1-sigma*sqrt(years)
    return exp(-rate*years)*(forward*n(d1)-strike*n(d2) if kind=='CE' else strike*n(-d2)-forward*n(-d1))


def solve(forward,strike,years,rate,premium,kind):
    if not isfinite(premium) or years<=0:
        raise ValueError('Invalid premium or expiry time')
    lower=exp(-rate*years)*max(0,(forward-strike)*(1 if kind=='CE' else -1))
    upper=exp(-rate*years)*(forward if kind=='CE' else strike)
    if not lower < premium < upper:
        raise ValueError('Premium outside Black-76 no-arbitrage bounds')
    # Black-76 premium is monotonic in volatility. A bracketed bisection
    # avoids a compiled SciPy dependency in the web deployment, retaining
    # the same supported volatility interval and absolute IV tolerance.
    lo, hi = 1e-6, 5.0
    low_price = price(forward,strike,years,rate,lo,kind)
    high_price = price(forward,strike,years,rate,hi,kind)
    if not low_price <= premium <= high_price:
        raise ValueError('IV solver has no root in supported volatility range')
    if premium == low_price:return lo
    if premium == high_price:return hi
    for _ in range(64):
        mid = (lo + hi) / 2
        if hi - lo <= 1e-12:return mid
        if price(forward,strike,years,rate,mid,kind) < premium:lo = mid
        else:hi = mid
    raise ValueError('IV solver did not converge')


def analytics(forward,strike,years,rate,bid,ask,kind):
    sigma=solve(forward,strike,years,rate,(bid+ask)/2,kind)
    d1=(log(forward/strike)+sigma*sigma*years/2)/(sigma*sqrt(years))
    density=exp(-d1*d1/2)/sqrt(2*pi);discount=exp(-rate*years)
    model_price=price(forward,strike,years,rate,sigma,kind)
    def edge(value):
        try:return 100*solve(forward,strike,years,rate,value,kind)
        except ValueError:return None
    return dict(iv_pct=100*sigma,bid_iv_pct=edge(bid),ask_iv_pct=edge(ask),
        forward_delta=discount*((1+erf(d1/sqrt(2)))/2-(1 if kind=='PE' else 0)),
        gamma=discount*density/(forward*sigma*sqrt(years)),
        theta_per_day=(rate*model_price-discount*forward*density*sigma/(2*sqrt(years)))/365,
        vega_per_pp=discount*forward*density*sqrt(years)/100,mid=(bid+ask)/2,bid=bid,ask=ask,
        model='BLACK_76',theta_convention='Calendar day; fixed forward and IV')


def combine(legs, forward, years, rate, costs=0):
    """Quantities are units, not lots. Missing one leg invalidates the total."""
    if not legs or len({l['expiry'] for l in legs})!=1:
        raise ValueError('A single-expiry basket is required')
    keys=('forward_delta','gamma','theta_per_day','vega_per_pp')
    result={k:0. for k in keys}
    for leg in legs:
        q=leg.get('remaining_quantity',leg['quantity'])
        if isinstance(q,bool) or not isfinite(q) or q<0 or int(q)!=q:
            raise ValueError('Invalid actual unit quantity')
        if leg['side'] not in {'BUY','SELL'}:raise ValueError('Invalid side')
        sign=1 if leg['side']=='BUY' else -1
        for k in keys:result[k]+=sign*q*leg['analytics'][k]
    quantities=[l.get('remaining_quantity',l['quantity']) for l in legs]
    result['normalized_delta']=result['forward_delta']/quantities[0] if quantities[0]>0 and len(set(quantities))==1 else None
    scenarios=[]
    for move,shock,days in ([(m,0,0) for m in (-1000,-500,-250,-100,100,250,500,1000)]
                           +[(0,s,0) for s in (-.01,.01,.02,.05)]+[(0,0,d) for d in (1/24,1,5)]):
        pnl=-costs
        for leg in legs:
            a=leg['analytics'];q=leg.get('remaining_quantity',leg['quantity'])
            value=price(forward+move,leg['strike'],max(0,years-days/365),rate,max(.000001,a['iv_pct']/100+shock),leg['option_type'])
            pnl+=(1 if leg['side']=='BUY' else -1)*q*(value-a['mid'])
        scenarios.append(dict(forward_move=move,iv_shock_pp=shock*100,days=days,pnl=pnl))
    result.update(scenarios=scenarios,worst_loss=max(0,-min(s['pnl'] for s in scenarios)),
        directional_loss=max(0,-min(s['pnl'] for s in scenarios if s['forward_move'])),
        iv_loss=max(0,-min(s['pnl'] for s in scenarios if s['iv_shock_pp'])))
    return result
