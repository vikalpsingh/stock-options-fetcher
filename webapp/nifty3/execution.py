"""NIFTY3 execution coordinator over the existing durable basket executor.

Not exposed by HTTP until account risk reservation, backend worker and exit
recovery are integrated. Tests inject brokers; this module never creates one.
"""
from copy import deepcopy
from datetime import datetime
import math

from trade_protected_execution import (
    submit_basket_hedges, reconcile_basket, confirm_basket_shorts,
)
from app_time import is_quote_fresh


def owned(repo, account, eid):
    record=repo.get(account,eid)
    if record.get('origin')!='NIFTY3':raise PermissionError('Not a NIFTY 3.0 execution')
    return record


def advance(repo,account,eid,broker,validator,now,*,confirmed=False):
    """One confirmation authorises the saved basket, not arbitrary new legs.

    Validator must freshly verify account, current risk, permissions, margin,
    expiry, session, prices and unchanged frozen intent before each submission.
    Shared compare-and-swap transitions and persisted submission intents prevent
    racing refresh requests from submitting the same short twice.
    """
    row=owned(repo,account,eid)
    if row.get('exit_latched_at'):raise PermissionError('Exit latched; entry cannot continue')
    if row.get('modification',{}).get('status') in {'SUBMITTING','UNKNOWN'}:
        return row  # Reconcile modification before placing any further leg.
    if row['state']=='REVIEW':
        if not confirmed:raise PermissionError('Explicit basket confirmation required')
        reviewed=datetime.fromisoformat(row['reviewed_at'])
        if not 10<=(now-reviewed).total_seconds()<=30:
            raise PermissionError('Wait ten seconds; regenerate expired preview')
        validator(row,'ENTRY')
        row['basket_consent']=dict(at=now.isoformat(),mode=row['mode'])
        row=repo.save(row)
        row=submit_basket_hedges(repo,account,eid,broker,validator,True,now=now)
    if not row.get('basket_consent'):raise PermissionError('Saved basket consent required')
    row=reconcile_basket(repo,account,eid,broker)
    if row['state'] in {'HEDGE_FILLED','SHORT_PENDING','SHORT_PARTIAL'}:
        row=confirm_basket_shorts(repo,account,eid,broker,validator,True)
        row=reconcile_basket(repo,account,eid,broker)
    return row


def status(record):
    """UI completion is based on verified fills, never returned order IDs."""
    complete=record['state']=='OPEN' and all(
        l['status']=='COMPLETE' and l['filled']==l['payload']['quantity'] for l in record['legs'])
    return dict(execution_id=record['id'],state=record['state'],all_filled=complete,
        note=record.get('note',''),modification=record.get('modification'),
        legs=[dict(contract=l['payload']['tradingsymbol'],side=l['payload']['transaction_type'],
            quantity=l['payload']['quantity'],filled=l['filled'],average=l.get('average'),
            limit=l['payload']['price'],order_id=l.get('order_id'),status=l['status']) for l in record['legs']])


def modify_pending(repo,account,eid,broker,changes,validator,now,*,confirmed=False):
    """Modify price only, one owned outstanding order at a time.

    Quantity, side, symbol, type and account are immutable. Persist uncertainty
    BEFORE the API call. Never resubmit a modification after timeout. Rejected
    and filled orders cannot be modified. A partial fill retains original total
    order quantity; broker remaining quantity is not sent as a new order.
    """
    record=owned(repo,account,eid)
    if not confirmed or not isinstance(changes,dict) or not changes:raise PermissionError('Confirm selected price modifications')
    if record['mode']!='LIVE' or broker.paper_trading:raise PermissionError('Verified LIVE adapter required; PAPER repricing simulator not integrated')
    if record.get('exit_latched_at'):raise PermissionError('Entry modification blocked by exit')
    if record.get('modification',{}).get('status') in {'SUBMITTING','UNKNOWN'}:
        raise PermissionError('Resolve uncertain modification before retrying')
    record=reconcile_basket(repo,account,eid,broker)
    if record['state']=='RECONCILIATION_REQUIRED':raise PermissionError('Reconcile broker fills first')
    by_id={l['order_id']:l for l in record['legs'] if l.get('order_id')}
    if set(changes)-set(by_id):raise PermissionError('Modification includes an unowned order')
    quotes=broker.get_quote(['NFO:'+by_id[k]['payload']['tradingsymbol'] for k in changes])
    master={r['tradingsymbol']:r for r in broker.get_instruments('NFO')}
    from nifty_options_engine.ticket import depth_limit
    for oid,value in changes.items():
        leg=by_id[oid];p=leg['payload'];remaining=p['quantity']-leg['filled']
        if remaining<=0 or leg['status'] not in {'OPEN','PENDING','PARTIALLY_FILLED'}:
            raise PermissionError('Only outstanding unfilled orders may be modified')
        price=float(value);tick=float(master.get(p['tradingsymbol'],{}).get('tick_size') or 0)
        if not math.isfinite(price) or price<=0 or tick<=0 or abs(price/tick-round(price/tick))>1e-6:
            raise ValueError('Positive exchange-tick-aligned price required')
        quote=quotes.get('NFO:'+p['tradingsymbol'],{})
        depth=depth_limit(quote,p['transaction_type'],remaining)
        if not is_quote_fresh(quote,15,now) or depth['shortfall'] or not depth['limit']:
            raise PermissionError('Fresh executable depth required for modification')
        if abs(price/depth['limit']-1)>.01:raise PermissionError('Modification exceeds one percent price band')
    # Reprice the entire proposed basket together before the first API mutation.
    proposed=deepcopy(record)
    for leg in proposed['legs']:
        if leg.get('order_id') in changes:leg['payload']['price']=float(changes[leg['order_id']])
    validator(proposed,'MODIFY')
    for oid,value in changes.items():
        # An order may fill while the dialog is open. Re-read before every change.
        record=reconcile_basket(repo,account,eid,broker)
        leg=next(l for l in record['legs'] if l.get('order_id')==oid)
        if record['state']=='RECONCILIATION_REQUIRED':raise PermissionError('Reconciliation required')
        if leg['filled']>=leg['payload']['quantity'] or leg['status'] in {'COMPLETE','CANCELLED','REJECTED'}:continue
        validator(proposed,'MODIFY')
        record['modification']=dict(order_id=oid,price=float(value),status='SUBMITTING',at=now.isoformat())
        record=repo.save(record)
        try:
            broker.modify_order('regular',oid,{'price':float(value)})
            record['modification']['status']='ACKNOWLEDGED'
        except Exception:
            record['modification']['status']='UNKNOWN'
            record['note']='Modification outcome unknown; reconcile broker order price before retrying.'
            return repo.save(record)
        record=repo.save(record)
    return record
