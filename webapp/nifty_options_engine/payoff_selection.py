"""Display-only scenarios. No broker, ledger or execution operations."""
from datetime import date
from math import ceil, floor, sqrt
from app_time import is_quote_fresh, to_ist
from .reconciliation import finite_number as num, reconcile_nifty_hedge_allocations

FIELDS = ('tradingsymbol','quantity','strike','option_type','product','expiry',
          'average_price','realised','pnl','lot_size')


def snapshot(legs, context):
    quotes=context['quotes']
    keys=['NSE:NIFTY 50','NSE:INDIA VIX']+['NFO:'+r['tradingsymbol'] for r in legs]
    return dict(legs=[{k:r[k] for k in FIELDS if k in r} for r in legs],
                spot=num(context.get('spot')),vix=num(context.get('vix')),
                spot_timestamp=context.get('spot_timestamp'),
                quotes={k:{f:(quotes.get(k) or {}).get(f) for f in ('timestamp','last_price')} for k in keys})


def selected_view(payload, account, now, config):
    from .payoff_panel import _view
    raw=payload['legs']
    if not isinstance(raw,list) or not 1<=len(raw)<=200:
        raise ValueError('Invalid leg count')
    rows=[]
    for r in raw:
        row={k:r[k] for k in FIELDS if k in r}
        row.update(account_id=account,lot_size=num(row.get('lot_size')))
        if not row['tradingsymbol'].isalnum() or row['option_type'] not in ('PE','CE'):
            raise ValueError('Invalid contract')
        rows.append(row)
    expiry=date.fromisoformat(rows[0]['expiry']).isoformat()
    if any(r['expiry']!=expiry for r in rows):
        raise ValueError('Mixed expiry')
    legs=reconcile_nifty_hedge_allocations(rows,[])['positions']
    if len(legs)!=len(rows) or not all(r['valid'] for r in legs):
        raise ValueError('Invalid or duplicate positions')
    context=dict(payload, now=now, vix=num(payload.get('vix')))
    return _view(account,expiry,legs,context,config,num(payload.get('spot')),payload['quotes'])


def balance(legs, data, context, spot, *, proposal=None):
    """Strike symmetry is a scenario, not a delta hedge or an order signal."""
    if data['uncovered']:
        return 'Priority: review protection for the uncovered quantity below before adding shorts. Check any hedges outside this selection.'
    if 'points' not in data:
        return 'Wait for complete entry premiums before assessing balance.'
    now=context['now']
    quotes=context['quotes']
    vix=num(context.get('vix'))
    days=(date.fromisoformat(legs[0]['expiry'])-to_ist(now).date()).days
    if not spot or spot<=0 or not vix or vix<=0 or days<=0 or not all(
        is_quote_fresh(q,120,now) for q in [quotes.get('NSE:NIFTY 50') or {'timestamp':context.get('spot_timestamp')},
                                            quotes.get('NSE:INDIA VIX') or {}]):
        return 'Refresh NIFTY CMP and India VIX for a current balance estimate. A future expiry is required.'
    move=spot*vix/100*sqrt(days/365)
    intro=f'India VIX {vix:.2f} · {days} days · estimated move ±{move:,.0f} pts. '
    shorts={t:[r for r in legs if r['quantity']<0 and r['option_type']==t] for t in ('PE','CE')}
    if data['excess'] or any(len(v)>1 for v in shorts.values()) or len({r.get('product') for r in legs})!=1:
        return intro+'Review excess longs and individual spread allocations first. No unique matching wing.'
    if not any(shorts.values()):
        return intro+'No short spread to balance.'
    if not all(shorts.values()):
        side='CE' if shorts['PE'] else 'PE'
        existing=next(r for r in legs if r['quantity']<0)
        if len(legs)!=2 or (spot-existing['strike'])*(1 if side=='CE' else -1)<=0:
            return intro+'Review the existing spread before adding a wing.'
        dist=abs(spot-existing['strike'])
        width=abs(legs[0]['strike']-legs[1]['strike'])
        if dist<move:
            return intro+'Existing short is inside the volatility range. Review reducing or moving it outward before adding a wing.'
        k=ceil((spot+dist)/100)*100 if side=='CE' else floor((spot-dist)/100)*100
        hedge=k+(width if side=='CE' else -width)
        if min(k,hedge)<=0:
            return intro+'No positive mirrored strike available.'
        if proposal is not None:
            proposal.update(side=side, short=k, hedge=hedge, quantity=abs(existing['quantity']),
                            expiry=existing['expiry'], source=sorted(r['tradingsymbol'] for r in legs))
        return intro+f'Mirror scenario only: BUY {hedge:,.0f} {side} hedge before SELL {k:,.0f} {side}, {abs(existing["quantity"]):g} units each, same expiry. Check unselected positions, listings, liquidity and risk first.'
    put,call=shorts['PE'][0]['strike'],shorts['CE'][0]['strike']
    mid=(put+call)/2
    intro+=f'Short midpoint {mid:,.0f} · CMP offset {spot-mid:+,.0f} pts. '
    if data['strategy'] not in ('BALANCED IRON CONDOR','ASYMMETRIC IRON CONDOR'):
        return intro+'Review individual wings before adjusting.'
    radius=max(move,spot-put,call-spot)
    targets={'PE':floor((spot-radius)/100)*100,'CE':ceil((spot+radius)/100)*100}
    if min(targets.values())<=0:
        return intro+'Review exposure manually.'
    if min(spot-put,call-spot)>=move and abs(spot-mid)<=50:
        return intro+'Short strikes are near centre. Check wing widths and quantities before changing exposure.'
    side='PE' if spot-put<call-spot else 'CE'
    return intro+f'Review reducing the {side} spread first. Outward protected spread scenario: PE {targets["PE"]:,.0f} / CE {targets["CE"]:,.0f} short strikes. Retain protection through any adjustment.'
