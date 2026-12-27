"""Owned basket alerts, bounded closing limits and realized summaries."""
from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING
from collections import defaultdict
from statistics import mean
from .market import require


def fast_price(leg,quote,ticks):
    # Desk-specific maximum of four ticks past top of book, never a market order.
    require(type(ticks) is int and 0<=ticks<=4,'Choose zero to four ticks.')
    buy=leg['transaction_type']=='SELL'
    tick=Decimal(str(leg['tick_size']))
    bid=Decimal(str(quote['depth']['buy'][0]['price']))
    ask=Decimal(str(quote['depth']['sell'][0]['price']))
    require(0<bid<=ask and tick>0,'Invalid exit depth.')
    edge=(ask if buy else bid)/tick
    value=(edge.to_integral_value(rounding=ROUND_FLOOR if buy else ROUND_CEILING)+(ticks if buy else -ticks))*tick
    require(value>0 and (not quote.get('upper_circuit_limit') or value<=Decimal(str(quote['upper_circuit_limit'])))
            and (not quote.get('lower_circuit_limit') or value>=Decimal(str(quote['lower_circuit_limit']))),
            'Exit price outside available price band.')
    return float(value)


def observed(row,book,now,prices,net,profit):
    from trade_protected_execution import basket_remaining
    from nifty_options_engine.directional_trend import timestamp
    c=row['preview']
    legs={l['tradingsymbol']:l for l in c['legs']}
    bounds={str(t):{} for t in range(5)}
    levels={}
    times=[]
    amounts={}
    for l in row['legs']:
        s=l['payload']['tradingsymbol']
        qty=basket_remaining(row,l)
        if not qty or s not in prices:
            continue
        q=book['NFO:'+s]
        try:
            at=timestamp(str(q['timestamp']))
            if not -1<=(now-at).total_seconds()<=15:
                continue
            times.append(at)
            levels[s]=[q['depth'][side][0]['price'] for side in ('buy','sell')]
            amounts[s]=qty*(1 if legs[s]['transaction_type']=='BUY' else -1)
            for t in range(5):
                bounds[str(t)][s]=fast_price(legs[s],q,t)
        except (KeyError,IndexError,TypeError,ValueError,ArithmeticError):
            continue
    fresh=bool(times) and len(amounts)==sum(basket_remaining(row,l)>0 for l in row['legs'])
    trigger=profit*c['hcredit']['target']/100 if profit and profit>0 else None
    return dict(levels=levels,fast=bounds,asof=min(times).isoformat() if fresh else None,
                target_inr=trigger,
                remaining_target=max(0,trigger-net) if fresh and trigger and net is not None else None,
                target_progress=100*net/trigger if fresh and trigger and net is not None else None,
                reached=bool(fresh and row['state']=='OPEN' and not row.get('exit_reason')
                    and trigger and net is not None and net>=trigger),
                exiting=bool(row.get('exit_reason')),execution_stop=row.get('entry_stop'),
                equilibrium=c.get('equilibrium'))


def performance(rows):
    groups=defaultdict(list)
    for r in rows:
        if not r.get('hcredit') or not r.get('closed') or r.get('net') is None:
            continue
        p=r['hcredit']
        for k in (r['closed'][:7],r['closed'][:4],f"{p['width']} pts / {p['target']}%"):
            groups[k].append(r)
    result=[]
    for k,group in sorted(groups.items()):
        group.sort(key=lambda r:r['closed'])
        values=[r['net'] for r in group]
        wins=[v for v in values if v>0]
        losses=[v for v in values if v<0]
        total=peak=dd=0
        for v in values:
            total+=v
            peak=max(total,peak)
            dd=max(dd,peak-total)
        def average(key):
            seq=[r[key] for r in group if r.get(key) is not None]
            return mean(seq) if seq else None
        result.append(dict(period=k,count=len(group),net=total,win=100*len(wins)/len(group),
            winner=mean(wins) if wins else None,loser=mean(losses) if losses else None,
            factor=sum(wins)/-sum(losses) if losses else None,drawdown=dd,minutes=average('holding_minutes'),
            slippage=average('execution_slippage'),rom=average('margin_return_pct'),
            target=100*mean(r['net']>=r['target_inr'] for r in group) if all(r.get('target_inr') for r in group) else None))
    return result



def auto_close_reason(row, value, consent, mode):
    # Only a visible desk's explicit, basket-specific monitor request can initiate an exit.
    config = row['preview'].get('hcredit')
    if (not config or not isinstance(consent, dict) or consent.get('ack') is not True
            or consent.get('mode') != mode or consent.get('id') != row['id']
            or consent.get('expiry') != row['preview']['expiry']
            or consent.get('target') != config['target'] or consent.get('stop') != config['stop']
            or row['state'] != 'OPEN' or row.get('exit_reason') or row.get('exit_legs')
            or row.get('closing_wing') or row.get('amendment') or value['incomplete']
            or not value['covered'] or not value['asof'] or value['net'] is None
            or len(value['hc_limits']) != 4 or len(value['prices']) != 4):
        return None
    if consent.get('loss') is True and value['loss_trigger'] and value['net'] <= -value['loss_trigger']:
        return 'STOP_LOSS'
    if consent.get('profit') is True and value['target_inr'] and value['net'] >= value['target_inr']:
        return 'PROFIT_TARGET'
    return None
