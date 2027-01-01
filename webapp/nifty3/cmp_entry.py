"""NIFTY3 condor entry only. Reprice unsent orders, never broker-working orders."""
import logging
import math
from copy import deepcopy
from app_time import is_quote_fresh
from nifty_options_engine.ticket import depth_limit
from .capital import assess

log = logging.getLogger(__name__)


def terms(config, legs, loss, exposure, remaining, target):
    if (config['execution_mode'] != 'LIVE' or config['strategy'] != 'IRON_CONDOR'
            or len(legs) != 4 or loss is None or remaining is None
            or not all(leg.get('limit') for leg in legs)):
        return None
    # Adverse movement is bounded per contract AND by the approved basket loss.
    band = .01
    allowance = sum(l['limit'] * l['quantity'] * band for l in legs)
    ceiling = min(loss + allowance, remaining, config['max_loss_per_lot'] * config['lots'],
                  exposure - max(target, config['min_net_credit']))
    if ceiling < loss:
        return None
    return dict(exposure=exposure, max_loss=math.floor(ceiling * 100) / 100, band=band,
                reference={l['symbol']: l['limit'] for l in legs})


def price_unsent(record, context, stage, kite, age_limit, *, clock=None):
    """Mutate only the candidate record. The executor persists it after all checks."""
    terms = record['cmp_terms']
    legs = record['legs']
    ticket = record['preview']
    if (record.get('origin') != 'NIFTY3' or record['mode'] != 'LIVE' or len(legs) != 4
            or len(ticket['order_payloads']) != 4 or len(ticket['legs']) != 4
            or stage not in ('ENTRY', 'SELL') or kite is None):
        raise PermissionError('Verified LIVE condor required for CMP entry')
    buys = [l for l in legs if l['payload']['transaction_type']=='BUY']
    if len(buys)!=2 or (stage=='SELL' and not all(
            l['status']=='COMPLETE' and l['filled']==l['payload']['quantity'] for l in buys)):
        raise PermissionError('Both protective BUY fills required before SELL')
    proposed = deepcopy(ticket['order_payloads'])
    credit = 0
    changed = []
    for idx, (leg, payload, contract) in enumerate(zip(legs, proposed, ticket['legs'])):
        symbol = payload['tradingsymbol']
        side, qty = payload['transaction_type'], payload['quantity']
        if (leg['payload'] != payload or contract['tradingsymbol'] != symbol
                or payload['order_type'] != 'LIMIT' or side not in ('BUY','SELL')):
            raise PermissionError('CMP contract or order mismatch')
        if leg['status']=='NOT_SUBMITTED':
            if leg.get('order_id') or leg['filled']:
                raise PermissionError('Reconcile prior submission before CMP entry')
            quote = context['quotes'].get('NFO:'+symbol) or {}
            depth = depth_limit(quote, side, qty)
            price = depth['limit']
            tick = float(contract['tick_size'])
            if (not is_quote_fresh(quote, age_limit, context['now']) or depth['shortfall']
                    or not price or not tick > 0 or abs(price/tick-round(price/tick))>1e-6):
                raise PermissionError(symbol+' requires fresh executable depth at a valid tick')
            adverse = (price/terms['reference'][symbol]-1) * (1 if side=='BUY' else -1)
            if adverse > terms['band'] + 1e-9:
                raise PermissionError(symbol+' moved beyond the approved CMP price band')
            payload['price'] = price
            changed.append(idx)
        value = leg['average'] * leg['filled'] + payload['price'] * (qty-leg['filled'])
        credit += value if side=='SELL' else -value
    if not changed:
        return
    config = record['nifty3_config']
    width = terms['exposure']
    net = credit-ticket['estimated_fees']
    if (not math.isfinite(net) or net < max(config['min_net_credit'],record['cmp_target'])
            or width-net > terms['max_loss'] + 1e-7 or credit < width*(.08 if record.get('strategy_override') else .25)):
        raise PermissionError('CMP would exceed the approved loss or reduce credit below the minimum')
    margin = kite.basket_order_margins(proposed)
    amounts = [float((margin.get(k) or {}).get('total') or 0) for k in ('initial','final')]
    if not all(math.isfinite(x) and x>0 for x in amounts):
        raise PermissionError('CMP basket margin unavailable')
    check = assess(max(amounts),terms['max_loss'],context.get('broker_available_margin'),context.get('broker_available_funds'))
    if not check['allowed']:
        raise PermissionError('; '.join(check['reasons']))
    if clock:
        at = clock()
        for leg in legs:
            p = leg['payload']
            if leg['filled'] < p['quantity'] and not is_quote_fresh(
                    context['quotes'].get('NFO:'+p['tradingsymbol']) or {}, age_limit, at):
                raise PermissionError('CMP quote expired during margin validation')
    for idx in changed:
        legs[idx]['payload']['price'] = proposed[idx]['price']
        ticket['order_payloads'][idx]['price'] = proposed[idx]['price']
    log.info('NIFTY3 CMP stage=%s unsent=%d projected_net=%.2f', stage,len(changed),net)
