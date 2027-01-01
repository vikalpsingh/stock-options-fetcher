"""Indicative payoff on open inventory. Never supply hedge ownership to execution."""
from datetime import date
from math import isfinite

from nifty_options_engine.payoff_chart import chart
from nifty_options_engine.position_payoff import analyze, contribution
from nifty_options_engine.reconciliation import reconcile_nifty_hedge_allocations
from nifty_options_engine.ui import day_change_badge


def add_payoffs(result, *, nifty=False):
    rows=result['rows']
    spot=result.get('spot')
    panels=result['payoffs']={}
    for r in rows:
        r['day']=day_change_badge(dict(last_price=r['ltp'],ohlc=dict(close=r.get('previous'))),compact=True)
    for expiry in sorted({r['expiry'] for r in rows if r['expiry']}):
        group=[r for r in rows if r['expiry']==expiry]
        if any(not r['expiry'] for r in rows) or any(
                r['kind'] not in ('PE','CE') or not r['strike'] or not r['product'] for r in group):
            continue
        legs=[dict(tradingsymbol=r['symbol'],product=r['product'],quantity=r['qty'],
                   strike=r['strike'],option_type=r['kind'],expiry=expiry,
                   average_price=r['average'],realised=r['realised']) for r in group]
        matched=reconcile_nifty_hedge_allocations(legs,[])['positions']
        if len(matched)!=len(group) or not all(l['valid'] for l in matched):
            continue
        index={(l['tradingsymbol'],l['product']):l for l in matched}
        for r in group:
            l=index[r['symbol'],r['product']]
            r.update(hedge=l['hedge_status'],unmatched=l['unmatched_short_qty'],free=l['free_long_qty'],
                     dte=(date.fromisoformat(expiry)-date.fromisoformat(result['asof'][:10])).days)
        data=analyze(matched,spot)
        if not data.get('points'):
            continue
        panel={k:data[k] for k in ('strategy','coverage','uncovered','excess','credit','roots')}
        for key in ('peak','loss'):
            panel[key]=data[key] if isfinite(data[key]) else 'Unbounded'
        level=None
        if isfinite(data['peak']):
            if data['peak']>0:
                level=data['peak']
        else:
            flat=max((f for f in data['flats'] if f[2]>0 and isfinite(f[1])),
                     key=lambda f:f[2],default=None)
            if flat:
                panel['plateau']=flat
                level=flat[2]
        panel['svg']=chart(data,matched,spot,profit_level=level,wide=nifty)
        if nifty:
            panel['mtm']=sum(r['mtm'] for r in group) if all(r['mtm'] is not None for r in group) else None
            panel['count']=len(group)
        else:
            panel['svg']=panel['svg'].replace('NIFTY expiry settlement','BANKNIFTY expiry settlement')
        if spot:
            panel['scenarios']=[dict(move=move,settlement=spot*(1+move/100),
                pnl=data['realised']+sum(contribution(l,spot*(1+move/100)) for l in matched))
                for move in (-5,-3,-1,0,1,3,5)]
        panels[expiry]=panel
