"""NIFTY3 execution coordinator over the existing durable basket executor.

HTTP submission uses explicit consent, fresh risk checks and durable registration.
Tests inject brokers; this module never creates one. Exit automation is separate.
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
    if record.get('origin')!='NIFTY3':raise PermissionError('Not a NIFTY-Research execution')
    return record


def advance(repo,account,eid,broker,validator,now,*,confirmed=False):
    """One confirmation authorises the saved basket, not arbitrary new legs.

    Validator must freshly verify account, current risk, permissions, margin,
    expiry, session, prices and unchanged frozen intent before each submission.
    Shared compare-and-swap transitions and persisted submission intents prevent
    racing refresh requests from submitting the same short twice.
    """
    row=owned(repo,account,eid)
    if row.get('entry_stopped_at'):
        return row
    if row.get('exit_latched_at'):raise PermissionError('Exit latched; entry cannot continue')
    if row.get('modification',{}).get('status') in {'SUBMITTING','UNKNOWN','AWAITING_CONFIRMATION'}:
        return row  # Reconcile modification before placing any further leg.
    if row['state']=='REVIEW':
        if not confirmed:raise PermissionError('Explicit basket confirmation required')
        reviewed=datetime.fromisoformat(row['reviewed_at'])
        elapsed=(now-reviewed).total_seconds()
        # Only a server-issued NIFTY3 review gets the extended confirmation window.
        deadline=row.get('review_deadline') if row.get('origin')=='NIFTY3' else None
        expired=(now>=datetime.fromisoformat(deadline) or elapsed>=40) if deadline else elapsed>30
        if elapsed<10 or expired:
            raise PermissionError('Wait ten seconds; regenerate expired preview')
        # submit_basket_hedges performs the mandatory ENTRY validation immediately
        # before its atomic claim. Do not repeat that full broker snapshot here.
        row['basket_consent']=dict(at=now.isoformat(),mode=row['mode'])
        row=repo.save(row)
        row=submit_basket_hedges(repo,account,eid,broker,validator,True,now=now)
    if not row.get('basket_consent'):raise PermissionError('Saved basket consent required')
    row=reconcile_basket(repo,account,eid,broker)
    if row.get('entry_stopped_at'):
        return row
    row=resume_unsent_hedges(repo,account,row,broker,validator)
    if row['state'] in {'HEDGE_FILLED','SHORT_PENDING','SHORT_PARTIAL'}:
        row=confirm_basket_shorts(repo,account,eid,broker,validator,True)
        row=reconcile_basket(repo,account,eid,broker)
    return row


def resume_unsent_hedges(repo,account,row,broker,validator):
    """Resume only never-submitted BUYs after persisted broker reconciliation.

    A timeout order must first be found by the existing tag reconciliation.
    Unknown/rejected/cancelled orders never authorize a fresh retry.
    """
    from trade_protected_execution import _basket_order
    if (row['state'] in {'REVIEW','RECONCILIATION_REQUIRED','CLOSED','RECOVERY_READY'}
            or row.get('entry_stopped_at') or row.get('exit_legs') or not row.get('basket_consent')):
        return row
    safe={'NOT_SUBMITTED','OPEN','PENDING','PARTIALLY_FILLED','COMPLETE'}
    if any(l['status'] not in safe for l in row['legs']):return row
    if any(l['status']!='NOT_SUBMITTED' for l in row['legs'] if l['payload']['transaction_type']=='SELL'):
        return row
    for index in range(len(row['legs'])):
        leg=row['legs'][index]
        if leg['payload']['transaction_type']!='BUY' or leg['status']!='NOT_SUBMITTED':continue
        validator(row,'ENTRY')
        leg['status']='SUBMITTING';row['state']='HEDGE_PENDING'
        row=repo.save(row)  # CAS before the broker call prevents duplicate submissions.
        _basket_order(row,row['legs'][index],broker)
        row=repo.save(row)
        if row['legs'][index]['status'] in ('SUBMISSION_UNKNOWN','REJECTED'):break
    return row


def status(record):
    """UI completion is based on verified fills, never returned order IDs."""
    complete=record['state']=='OPEN' and all(
        l['status']=='COMPLETE' and l['filled']==l['payload']['quantity'] for l in record['legs'])
    buys=[l for l in record['legs'] if l['payload']['transaction_type']=='BUY']
    hedged=bool(buys) and all(l['status']=='COMPLETE' and l['filled']==l['payload']['quantity'] for l in buys)
    blocked=record['state']=='RECONCILIATION_REQUIRED' or any(l['status'] in {'REJECTED','CANCELLED','SUBMISSION_UNKNOWN'} for l in record['legs'])
    exiting=bool(record.get('exit_legs')) or record['state']=='CLOSED'
    phase='COMPLETE' if complete else 'REVIEW_REQUIRED' if blocked else 'SELL_EXECUTION' if hedged else 'BUY_HEDGES'
    instruction={'COMPLETE':'All basket legs have confirmed fills.',
        'REVIEW_REQUIRED':'Execution needs review. No automatic retry; retain filled hedges.',
        'SELL_EXECUTION':'All selected hedges filled. Revalidate before submitting unsent SELL legs.',
        'BUY_HEDGES':'Waiting for every BUY hedge to fill. SELL legs remain withheld.'}[phase]
    stopped=bool(record.get('entry_stopped_at'))
    if stopped:
        blocked=True
        instruction='Entry stopped. Verify any pending orders and fills in Kite.'
    return dict(execution_id=record['id'],entry_stopped=stopped,state=record['state'],all_filled=complete,
        phase='EXIT' if exiting else phase,
        progress_message=('Basket closed.' if record['state']=='CLOSED' else 'Use Active basket monitoring for exit fills.') if exiting else instruction,
        hedges_filled=hedged,
        can_continue=not exiting and bool(record.get('basket_consent')) and not blocked and not complete,
        can_resume_hedges=not exiting and bool(record.get('basket_consent')) and not blocked
            and record['state'] not in {'REVIEW','CLOSED','RECOVERY_READY'}
            and any(l['status']=='NOT_SUBMITTED' for l in buys),
        note=next((l['payload']['tradingsymbol']+' · '+l['submission_note'] for l in record['legs']
                   if l.get('submission_note') and l['status'] in ('REJECTED','SUBMISSION_UNKNOWN')),
                  'Kite receipt unknown. No automatic retry.' if record['state']=='RECONCILIATION_REQUIRED' else record.get('note','')),modification=record.get('modification'),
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
    if record.get('modification',{}).get('status') in {'SUBMITTING','UNKNOWN','AWAITING_CONFIRMATION'}:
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
            record['modification']['status']='AWAITING_CONFIRMATION'
        except Exception:
            record['modification']['status']='UNKNOWN'
            record['note']='Modification outcome unknown; reconcile broker order price before retrying.'
            return repo.save(record)
        record=repo.save(record)
        record=reconcile_modification(repo,account,eid,broker)
        if record['modification']['status']!='CONFIRMED':return record
    return record


def reconcile_modification(repo,account,eid,broker):
    """Receipt alone does not prove the new price is effective at the broker."""
    record=owned(repo,account,eid)
    change=record.get('modification') or {}
    if change.get('status') not in {'SUBMITTING','UNKNOWN','AWAITING_CONFIRMATION'}:return record
    orders=[o for o in broker.get_orders() if str(o.get('order_id'))==change['order_id']]
    if len(orders)!=1:return record
    order=orders[0];leg=next(l for l in record['legs'] if l.get('order_id')==change['order_id'])
    if any(order.get(k)!=leg['payload'][k] for k in ('tradingsymbol','exchange','product','transaction_type','quantity')):
        raise PermissionError('Modified order ownership differs')
    if order.get('status') in {'COMPLETE','CANCELLED','REJECTED'}:
        change['status']='TERMINAL_RECONCILE_FILLS'
    elif order.get('status')=='OPEN' and float(order.get('price') or 0)==change['price']:
        change['status']='CONFIRMED'
        leg['payload']['price']=change['price']
    else:return record
    record.setdefault('modification_history',[]).append(dict(change))
    return repo.save(record)


def refresh_status(repo,account,eid,broker):
    owned(repo,account,eid)
    reconcile_modification(repo,account,eid,broker)
    return status(reconcile_basket(repo,account,eid,broker))
