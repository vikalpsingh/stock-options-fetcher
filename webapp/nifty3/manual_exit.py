"""Manual NIFTY 3.0 exits using the shared, versioned NIFTY fill ledger."""
import hashlib
import logging
from secrets import token_hex

from app_time import is_quote_fresh
from kite_broker_adapter import KiteBrokerAdapter
from nifty_options_engine.service import approve_exit, sync_execution_fills
from pair_exit_review import exit_stage, save_exit_review, validate_exit_review
from trade_protected_execution import (
    ProtectedExecutionRepository, basket_remaining, reconcile_basket, submit_basket_exit,
)
from .execution import owned

log = logging.getLogger(__name__)
READY = {'OPEN', 'SHORT_CLOSED_HEDGE_OPEN', 'EXIT_RECOVERY_READY', 'RECOVERY_READY'}


def describe(record):
    legs = []
    for entry in record['legs']:
        payload = entry['payload']
        symbol = payload['tradingsymbol']
        legs.append(dict(symbol=symbol, side='BUY' if payload['transaction_type']=='SELL' else 'SELL',
                         remaining=basket_remaining(record, entry), entry=entry['average']))
    orders = [dict(symbol=l['payload']['tradingsymbol'], status=l['status'], filled=l['filled'],
                   quantity=l['payload']['quantity'], order_id=l['order_id']) for l in record.get('exit_legs', [])]
    return dict(execution_id=record['id'], state=record['state'], stage=exit_stage(record),
                legs=legs, orders=orders, maximum_loss=record['preview'].get('max_loss'),
                entry_orders=[dict(symbol=l['payload']['tradingsymbol'],side=l['payload']['transaction_type'],
                                   status=l['status'],filled=l['filled'],quantity=l['payload']['quantity'],note=l.get('submission_note')) for l in record['legs']],
                entry_stopped=bool(record.get('entry_stopped_at')),
                can_release=bool(record.get('entry_stopped_at')) and record['state']=='RECONCILIATION_REQUIRED'
                    and not record.get('exit_legs') and all(not l['order_id'] and not l['filled'] and
                        l['status'] in ('NOT_SUBMITTED','SUBMISSION_UNKNOWN','SUBMITTING') for l in record['legs']),
                ready=record['state'] in READY)


def close(repo, account, action, body, kite_factory, master_loader, context_loader):
    eid = body.get('execution_id')
    if not eid or (action!='close-status' and not repo.state(account)['execution_enabled']):
        raise PermissionError('Select an existing LIVE basket and activate LIVE on this profile.')
    store = ProtectedExecutionRepository(repo.path)
    row = owned(store, account, eid)
    if (row['mode']!='LIVE' or row.get('kind')!='BASKET' or not row.get('strategy_id')
            or repo.submission(account, row.get('nifty3_preview_id')) != (True, eid)):
        raise PermissionError('Registered NIFTY-Research LIVE basket required.')
    if action=='close' and (body.get('confirmation') is not True or not body.get('review_id')):
        raise PermissionError('Review the exit and confirm the displayed LIMIT orders.')
    kite = kite_factory()
    user = str((kite.profile() or {}).get('user_id') or '')
    fingerprint = row['preview'].get('session_fingerprint')
    if not user or hashlib.sha256(user.encode()).hexdigest()!=fingerprint:
        raise PermissionError('Kite account differs from the entry account.')
    broker = KiteBrokerAdapter(kite, paper_trading=False, account_id=account, reservation_path=repo.path)

    def reconcile():
        current = reconcile_basket(store, account, eid, broker)
        sync_execution_fills(repo.path, current)
        return current

    def check(current):
        if not repo.state(account)['execution_enabled']:
            raise PermissionError('LIVE mode was disabled before review.')
        if current['state'] not in READY:
            raise PermissionError('Reconcile outstanding orders before reviewing the next exit stage.')
        selection = dict(current['preview']['selection'])
        # Derive quote keys from durable entry payloads, never editable form inputs.
        for key in ('short_pe','hedge_pe','short_ce','hedge_ce'):
            selection.pop(key, None)
        for leg in current['legs']:
            payload = leg['payload']
            symbol = payload['tradingsymbol']
            if (payload.get('order_type')!='LIMIT' or payload.get('exchange')!='NFO'
                    or payload.get('product')!='NRML' or symbol[-2:] not in ('PE','CE')):
                raise PermissionError('Unsupported NIFTY exit contract.')
            prefix = 'hedge_' if payload['transaction_type']=='BUY' else 'short_'
            selection[prefix+symbol[-2:].lower()] = symbol
        if selection.get('mode')!='LIVE':
            raise PermissionError('Invalid execution mode.')
        ctx = context_loader(selection, master_loader())
        if not ctx.get('live_ack_enabled') or ctx.get('session_fingerprint')!=fingerprint:
            raise PermissionError('Verify Kite LIVE permission, TEST mode and broker account.')
        prices = approve_exit(current, ctx, close_hedges=exit_stage(current)=='HEDGES')
        if not prices or any(not is_quote_fresh(ctx['quotes'].get('NFO:'+s), 15, ctx['now']) for s in prices):
            raise PermissionError('Refresh executable exit depth before reviewing.')
        return prices

    row = reconcile()
    if action=='close-status':
        result=describe(row)
        if result['can_release']:
            from datetime import datetime, timezone
            from .entry_stop import release_wait
            result['release_wait']=release_wait(row,datetime.now(timezone.utc))
        return result
    prices = check(row)
    if action=='close-review':
        row['nifty3_exit_review_id'] = token_hex(16)
        row = save_exit_review(store, row, prices)
        return dict(describe(row), prices=prices, review_id=row['nifty3_exit_review_id'])

    def validate(current, stage):
        if current.get('nifty3_exit_review_id')!=body['review_id']:
            raise PermissionError('Exit review changed. Review again.')
        validate_exit_review(current, prices)
        if stage!='EXIT_'+exit_stage(current):
            raise PermissionError('Exit stage changed. Reconcile first.')
        # Persist consumption with the first CAS in submit_basket_exit, before broker IO.
        current.pop('nifty3_exit_review_id', None)
        current.setdefault('exit_latched_at', current['close_review']['at'])

    hedges = row['state']=='SHORT_CLOSED_HEDGE_OPEN'
    validate(dict(row), 'EXIT_'+exit_stage(row))
    log.info('NIFTY3 manual exit execution=%s stage=%s', eid, exit_stage(row))
    try:
        submit_basket_exit(store, account, eid, broker, validate, prices,
                           acknowledged=True, close_hedges=hedges)
        result = reconcile()
    except Exception as exc:
        log.warning('NIFTY3 exit needs reconciliation execution=%s error_type=%s', eid, type(exc).__name__)
        raise PermissionError('Exit interrupted. Refresh status and verify Kite before any further action.') from exc
    log.info('NIFTY3 exit execution=%s state=%s', eid, result['state'])
    return describe(result)
