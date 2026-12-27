"""BANKNIFTY condor entry paths. Risk is measured at each confirmed fill."""
import logging
from math import isfinite
from .market import require


def optimize(legs, costs, *, breakdown=False):
    """Compare all six linear orders with each long preceding its matching short.

    Reserve the entire cost at every prefix. With a single pending LIMIT the
    loss at any partial fill is bounded by the two endpoint losses (maximum
    of affine losses over expiry prices). Never assume a future short credit.
    """
    require(len(legs)==4 and len({l['expiry'] for l in legs})==1
            and len({l['tradingsymbol'] for l in legs})==4
            and len({l['quantity'] for l in legs})==1, 'Invalid sequence contracts')
    qty=legs[0]['quantity']
    require(qty>0 and isfinite(costs) and costs>=0 and
            all(isfinite(l['price']) and l['price']>0 for l in legs),'Invalid sequence prices')
    by_key={(l['option_type'],l['transaction_type']):l for l in legs}
    require(set(by_key)=={(k,a) for k in ('PE','CE') for a in ('BUY','SELL')},'Two protected spreads required')
    buys, sells, widths = [], [], []
    for kind, sign in [('PE',-1),('CE',1)]:
        hedge,short=by_key[kind,'BUY'],by_key[kind,'SELL']
        width=sign*(hedge['strike']-short['strike'])
        require(width>0,'Invalid hedge direction')
        buys.append(hedge)
        sells.append(short)
        widths.append(width*qty)
    require(sells[0]['strike']<sells[1]['strike'],'Overlapping shorts')
    # The PE and CE intrinsic liabilities are mutually exclusive. An extra
    # unpaired long can expire worthless on the completed spread's loss side.
    premiums=[l['price']*qty for l in buys]
    credits=[l['price']*qty for l in sells]
    both=sum(premiums)+costs
    final=max(0,both-sum(credits)+max(widths))
    paths=[]
    for i in (0,1):
        j=1-i
        first=premiums[i]+costs
        spread=first-credits[i]+widths[i]
        third=both-credits[i]+widths[i]
        paths.append(([buys[i],sells[i],buys[j],sells[j]],[first,spread,third,final]))
        for a,b in ((i,j),(j,i)):
            paths.append(([buys[a],buys[b],sells[i],sells[j]],[premiums[a]+costs,both,third,final]))
    order,losses=min(paths,key=lambda p:(max(p[1]),sum(p[1]),p[1]))
    result=dict(symbols=[l['tradingsymbol'] for l in order],losses=losses,peak=max(losses))
    if breakdown:
        result['paths']=[dict(order=[l['transaction_type']+' '+l['option_type'] for l in seq],
                              losses=risks,peak=max(risks)) for seq,risks in paths]
    return result


def serial(c):
    return c.get('policy',{}).get('serial') is True


def check_plan(c):
    """Only a server-generated, reviewed BANKNIFTY plan may use serial entry."""
    from trade_protected_execution import _validate_basket
    _validate_basket(c)
    require(serial(c) and c['underlying']=='BANKNIFTY' and
            (c['policy'].get('positional') is True or (c.get('hcredit') or {}).get('smart') is True)
            and c['eligible'] and not c['blocks'], 'Eligible BANKNIFTY condor required')
    plan=optimize(c['legs'],c['costs'])
    require(plan['symbols']==c['sequence']['symbols'] and plan['peak']<=c['stage_cap']
            and all(p['price']==l['price'] for p,l in zip(c['order_payloads'],c['legs'])),
            'Sequence or risk changed. Review again.')
    return plan['symbols']


def send_next(repo, row, broker, validate):
    """Submit at most one reviewed LIMIT. Keep the canonical ledger order for exits."""
    from trade_protected_execution import _check_mode, _basket_order
    _check_mode(row,broker)
    require(row.get('serial_consent') and not row.get('exit_reason') and not row.get('exit_legs')
            and row['state'] in ('VALIDATED','HEDGE_PENDING','HEDGE_PARTIAL','HEDGE_FILLED',
                                 'SHORT_PARTIAL','SHORT_PENDING'), 'Serial entry unavailable')
    c=row['preview']
    order=check_plan(c)
    require([l['payload'] for l in row['legs']]==c['order_payloads'],'Entry payload changed')
    indices={l['payload']['tradingsymbol']:i for i,l in enumerate(row['legs'])}
    for step,symbol in enumerate(order):
        index=indices[symbol]
        leg=row['legs'][index]
        if leg['status']=='COMPLETE':
            require(leg['filled']==leg['payload']['quantity'] and leg.get('trades'),
                    'Reconcile incomplete fills before continuing.')
            continue
        if leg['status']!='NOT_SUBMITTED':
            return row
        require(all(row['legs'][indices[s]]['status']=='NOT_SUBMITTED' for s in order[step:])
                and not leg['filled'] and not leg['order_id'],'Reconcile unexpected sequence state.')
        buy=leg['payload']['transaction_type']=='BUY'
        # optimize() proves a matching long precedes each SELL. Every earlier leg
        # above must be complete; LIVE also reconciles actual NRML holdings here.
        try:
            validate(row,'ENTRY' if buy else 'SELL')
        except Exception as exc:
            # A failed fresh check withdraws consent for all untouched orders.
            # The ledger version prevents this from overwriting a concurrent fill.
            logging.getLogger(__name__).warning('BANKNIFTY serial stopped step=%d type=%s',
                                                step+1,type(exc).__name__)
            row.update(serial_consent=False,serial_stopped=True,
                       state='RECOVERY_READY' if step else 'CLOSED')
            repo.save(row)
            raise
        leg['status']='SUBMITTING'
        row['state']='HEDGE_PENDING' if buy else 'SHORT_PENDING'
        row=repo.save(row)  # versioned intent before broker access
        logging.getLogger(__name__).info('BANKNIFTY serial mode=%s step=%d side=%s',
                                         row['mode'],step+1,leg['payload']['transaction_type'])
        _basket_order(row,row['legs'][index],broker)
        return repo.save(row)
    return row
