"""User-initiated four-leg entry, reusing protected execution and fill ledger.

The browser may continue an explicitly confirmed workflow, never select a new
trade. Exit automation is NOT implied by registration or entry consent.
"""
from datetime import datetime, timezone
import json

from .intraday import IntradayRepository, configuration, validate_intraday_ticket, entry_timing
from .market_session import get_nse_market_session
from .ticket import build_ticket
from .service import persist_review, approve_entry, sync_execution_fills
from trade_protected_execution import (ProtectedExecutionRepository, submit_basket_hedges,
    reconcile_basket, confirm_basket_shorts)
from trade_environment import require_test_safe_execution


def selection(form):
    get = lambda key, default='': str((form.get(key) or [default])[0])
    return dict(include_pe=True, include_ce=True, auto_best=False, mode=get('mode', 'PAPER'),
        lots=get('lots','1'), expiry=get('expiry'),
        **{key:get(key) for key in ('short_pe','hedge_pe','short_ce','hedge_ce')})


def preview(selected, context, risk_config, policy):
    ticket = build_ticket(selected, context, risk_config, for_execution=False)
    policy = configuration({**policy, 'execution_mode':selected['mode']})
    validate_intraday_ticket(ticket, policy, context['now'],
        context.get('market_session') or get_nse_market_session(context['now']),
        context['spot'], risk_config['maximum_lots_per_new_trade'])
    if not ticket.get('broker_margin') or not ticket.get('available_funds') or ticket['broker_margin'] > ticket['available_funds']:
        raise PermissionError('Intraday basket requires verified sufficient margin')
    target = policy['profit_target_inr'] * (int(selected['lots']) if policy['target_scaling_mode']=='PER_LOT' else 1)
    if ticket['net_max_profit'] < target:
        raise PermissionError('Intraday profit target exceeds maximum net premium profit')
    return ticket, policy


def create_review(db, account, form, risk_config, policy, loader):
    chosen = selection(form)
    context = loader(chosen)
    ticket, policy = preview(chosen, context, risk_config, policy)
    record = persist_review(db, account, ticket)
    repo = IntradayRepository(db)
    repo.ensure_schema()
    repo.register(account, record['strategy_id'], record['id'], policy,
                  int(chosen['lots']), context['now'], risk_config['maximum_lots_per_new_trade'])
    record['intraday_manual'] = True
    return ProtectedExecutionRepository(db).save(record)


def _mandate(db, account, record):
    repo = IntradayRepository(db)
    with repo.connect() as conn:
        row = conn.execute('''SELECT i.* FROM nifty_intraday_setups i
            JOIN nifty_strategies s USING(strategy_id)
            WHERE s.account_id=? AND s.mode=? AND i.execution_id=? AND i.strategy_id=?''',
            (account,record['mode'],record['id'],record['strategy_id'])).fetchone()
    if not row or not record.get('intraday_manual'):
        raise PermissionError('Owned intraday registration required')
    if row['exit_reason']:
        raise PermissionError('An exit is already required; no additional short entry')
    return repo, json.loads(row['mandate'])


def _claim_start(repo, account, record, mandate):
    """Serialize daily count and one-active-setup claims before broker submission."""
    with repo.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        rows = conn.execute('''SELECT i.* FROM nifty_intraday_setups i
            JOIN nifty_strategies s USING(strategy_id) WHERE s.account_id=? AND s.mode=?''',
            (account,record['mode'])).fetchall()
        started = [r for r in rows if r['status'] != 'VALIDATED']
        if any(r['status'] != 'CLOSED' for r in started):
            raise PermissionError('An intraday entry or position already owns the active setup slot')
        today = [r for r in started if json.loads(r['mandate'])['trade_date']==mandate['trade_date']]
        if len(today) >= mandate['config']['max_trades_per_day']:
            raise PermissionError('Intraday daily entry limit reached')
        # Until closed-setup realised-charge attribution is wired, do not guess
        # consecutive loss or aggregate daily-loss clearance for a second entry.
        if today:
            raise PermissionError('Review daily realised loss clearance before another intraday entry')
        count = conn.execute("UPDATE nifty_intraday_setups SET status='ENTRY_IN_PROGRESS' WHERE execution_id=? AND status='VALIDATED' AND exit_reason IS NULL",
                             (record['id'],)).rowcount
        if count != 1:
            raise PermissionError('Entry already claimed; reconcile, never retry submission')


def advance(db, account, eid, risk_config, loader, broker_factory, *, ack=False,
            live_ack='', start=False, test_mode=False, now=None):
    repo = ProtectedExecutionRepository(db)
    record = repo.get(account,eid)
    intraday, mandate = _mandate(db,account,record)
    require_test_safe_execution(record['mode'],test_mode)
    if not ack:
        raise PermissionError('Accept maximum loss, all four orders and manual exit responsibility')
    if record['mode']=='LIVE' and live_ack!='PLACE LIVE ORDERS':
        raise PermissionError('Type PLACE LIVE ORDERS to confirm the four-leg submission')
    current = now or datetime.now(timezone.utc)
    if record['state']=='REVIEW':
        if not start:
            raise PermissionError('Confirm the saved basket first')
        age = (current-datetime.fromisoformat(record['reviewed_at'])).total_seconds()
        if age < max(10,risk_config['countdown_seconds']) or age > 120:
            raise PermissionError('Wait 10 seconds; reviews expire after 2 minutes')

    def validate(row, stage):
        sync_execution_fills(db,row)
        context = loader(row['preview']['selection'])
        if entry_timing(mandate['config'],context['now'],context.get('market_session') or get_nse_market_session(context['now']))!='TIMING_ALLOWED':
            raise PermissionError('Entry window ended; reconcile and manage remaining hedges')
        if row['mode']=='LIVE' and (not context.get('live_ack_enabled') or not context.get('session_fingerprint')
                or context['session_fingerprint']!=row['preview'].get('session_fingerprint')):
            raise PermissionError('LIVE permission or broker account changed')
        _mandate(db,account,row)  # An intervening time/risk exit blocks continuation.
        validate_intraday_ticket(row['preview'],mandate['config'],context['now'],
            context.get('market_session') or get_nse_market_session(context['now']),
            context['spot'],risk_config['maximum_lots_per_new_trade'])
        if not context.get('margin') or not context.get('funds') or context['margin']>context['funds']:
            raise PermissionError('Fresh intraday margin clearance unavailable')
        # Fresh risk calculation excludes this setup's already-filled hedges.
        return approve_entry(row,context,risk_config)

    broker = broker_factory(record['mode'])
    if record['state']=='REVIEW':
        validate(record,'ENTRY')
        _claim_start(intraday,account,record,mandate)
        record = submit_basket_hedges(repo,account,eid,broker,validate,True,now=current)
    record = reconcile_basket(repo,account,eid,broker)
    sync_execution_fills(db,record)
    if record['state'] in {'HEDGE_FILLED','SHORT_PENDING','SHORT_PARTIAL'}:
        # A single explicit basket confirmation covers these exact saved SELL
        # legs. Fresh server risk approval still runs before EACH submission.
        record = confirm_basket_shorts(repo,account,eid,broker,validate,True)
        record = reconcile_basket(repo,account,eid,broker)
        sync_execution_fills(db,record)
    with intraday.connect() as conn:
        state = 'ACTIVE' if record['state']=='OPEN' else 'PARTIAL_ENTRY'
        conn.execute('''UPDATE nifty_intraday_setups SET status=?
            WHERE execution_id=? AND exit_reason IS NULL''', (state,eid))
    return record


def progress(record):
    terminal = record['state'] in {'OPEN','CLOSED','RECOVERY_READY','RECONCILIATION_REQUIRED'} or any(
        leg['status'] in {'REJECTED','CANCELLED','SUBMISSION_UNKNOWN'} for leg in record['legs'])
    return dict(execution_id=record['id'],state=record['state'],done=terminal,
        message='All four entry legs confirmed filled.' if record['state']=='OPEN' else
            'Reconcile and manage recovery; orders will not be retried.' if terminal else
            'Waiting for confirmed fills. LIMIT orders can remain unfilled.',
        legs=[dict(symbol=leg['payload']['tradingsymbol'],side=leg['payload']['transaction_type'],
            quantity=leg['payload']['quantity'],filled=leg['filled'],average=leg['average'],
            status=leg['status'],order_id=leg['order_id']) for leg in record['legs']])
