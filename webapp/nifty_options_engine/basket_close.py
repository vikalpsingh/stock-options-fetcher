"""Shared basket-close coordinator; callers supply authorization and exit checks.

Not a scheduler activation switch. The existing read-only monitor remains read-only.
An abandoned worker claim requires reconciliation, never a time-based blind retry.
"""
from datetime import datetime, timezone
from uuid import uuid4

from pair_exit_review import save_exit_review, validate_exit_review
from trade_protected_execution import reconcile_basket, submit_basket_exit


REASONS = {'MANUAL', 'PROFIT_TARGET', 'STOP_LOSS', 'MANDATORY_TIME_EXIT', 'RISK_EXIT'}


def close_basket(repo, account, execution_id, broker, validator, *, reason='MANUAL',
                 authorized=False, sync_fills=None):
    """Advance one approved close stage using fresh executable prices.

    Authorization must come from explicit whole-basket consent or a persisted
    server-side mandate, never an untrusted form flag. All shorts must finish
    before hedges are released (conservative full-fill policy). Pending and
    rejected/ambiguous exits are reconciled without automatic replacement.
    """
    record = repo.get(account, execution_id)
    if record.get('kind') != 'BASKET' or not record.get('strategy_id'):
        raise PermissionError('A registered NIFTY basket is required.')
    if record.get('origin') == 'NIFTY3':
        raise PermissionError('This coordinator is for NIFTY-Positions baskets.')
    if record.get('mode') != 'LIVE':
        # Shared legacy PAPER reconciliation assumes fills at LIMIT. Do not
        # silently use that assumption for automatic basket liquidation.
        raise PermissionError('Fill-confirmed PAPER close adapter is not activated.')
    if reason not in REASONS:
        raise ValueError('Unknown basket exit reason.')
    if not authorized:
        raise PermissionError('Whole-basket close authorization is required.')
    if record.get('basket_close_worker'):
        raise PermissionError('Close worker already claimed; reconcile before recovery.')
    if record['state'] == 'CLOSED':
        return record
    token = uuid4().hex
    record['basket_close_worker'] = token
    record = repo.save(record)  # Existing version CAS serializes competing callers.
    try:
        record = reconcile_basket(repo, account, execution_id, broker)
        if sync_fills:
            sync_fills(record)
        if record['state'] == 'CLOSED':
            return record
        if record['state'] not in {'OPEN', 'HEDGE_FILLED', 'SHORT_CLOSED_HEDGE_OPEN'}:
            return record  # Pending, partial, unknown or failed: never blind retry.
        hedges = record['state'] == 'SHORT_CLOSED_HEDGE_OPEN'
        prices = validator(record, 'EXIT_HEDGES' if hedges else 'EXIT_SHORTS')
        if not record.get('basket_close_intent'):
            if reason == 'MANUAL':
                validate_exit_review(record, prices)
            record['basket_close_intent'] = {
                'reason': reason, 'latched_at': datetime.now(timezone.utc).isoformat(),
                'scope': 'FULL_BASKET',
            }
            record = repo.save(record)
        # Whole-basket consent covers sequential stages. Each stage still gets
        # new ownership/depth/session checks, independent of new-entry gates.
        record = save_exit_review(repo, record, prices)
        record = submit_basket_exit(repo, account, execution_id, broker, validator,
                                    prices, acknowledged=True, close_hedges=hedges)
        if sync_fills:
            sync_fills(record)
        return record
    finally:
        current = repo.get(account, execution_id)
        if current.get('basket_close_worker') == token:
            current.pop('basket_close_worker')
            current = repo.save(current)
            record.clear()
            record.update(current)
