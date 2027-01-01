"""Account-scoped NIFTY3 stop and read-only reconciliation of uncertain entries."""
import hashlib
import json
import logging
from datetime import datetime, timedelta
from trade_protected_execution import ProtectedExecutionRepository
from .execution import owned

log = logging.getLogger(__name__)


def stop(repo, account, body, now):
    """Serialize with submission registration. Invalidate stale workers by version."""
    eid = body.get('execution_id')
    key = body.get('preview_id')
    with repo.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if not eid:
            preview = db.execute('SELECT payload FROM nifty3_previews WHERE account=? AND id=?',
                                 (account, key)).fetchone()
            if not preview:
                raise PermissionError('Unknown review for this profile')
            link = db.execute('SELECT execution_id FROM nifty3_submissions WHERE account=? AND preview_id=?',
                              (account, key)).fetchone()
            eid = link and link[0]
            if not eid:
                # place() checks this marker after linking, before the first BUY.
                data = json.loads(preview[0])
                data['entry_stopped_at'] = now.isoformat()
                db.execute('UPDATE nifty3_previews SET payload=? WHERE account=? AND id=?',
                           (json.dumps(data), account, key))
                return dict(stopped=True, note='Entry stopped before submission. Generate a new review.')
        row = db.execute('SELECT data FROM trade_protected_execution WHERE account_id=? AND id=?',
                         (account, eid)).fetchone()
        record = json.loads(row[0]) if row else {}
        if record.get('origin')!='NIFTY3' or record.get('mode')!='LIVE':
            raise PermissionError('Select a LIVE NIFTY-Research basket for this profile')
        if not record.get('entry_stopped_at'):
            if record['state'] in ('OPEN','CLOSED') or record.get('exit_legs'):
                raise PermissionError('No entry to stop. Refresh basket status.')
            _mark_stopped(db,account,eid,record,now)
    log.info('NIFTY3 entry stopped execution=%s', eid)
    return dict(execution_id=eid, stopped=True,
                note='Entry stopped. No further legs will be sent. Check Kite for pending orders and fills.')


def release_wait(row, now):
    from math import ceil
    deadline=datetime.fromisoformat(row['entry_stopped_at'])+timedelta(minutes=2)
    return max(0,ceil((deadline-now).total_seconds()))


def release_empty(repo, account, body, now, kite_factory):
    """Explicitly retire an empty attempt. Never retry or infer a cancelled fill."""
    store = ProtectedExecutionRepository(repo.path)
    row = owned(store, account, body.get('execution_id'))
    if (not row.get('entry_stopped_at') or row['state']!='RECONCILIATION_REQUIRED'
            or row.get('exit_legs') or row['mode']!='LIVE' or not row.get('strategy_id')
            or repo.submission(account,row.get('nifty3_preview_id'))!=(True,row['id'])
            or any(l['order_id'] or l['filled'] or l.get('trades') or
                   l['status'] not in ('NOT_SUBMITTED','SUBMISSION_UNKNOWN','SUBMITTING') for l in row['legs'])):
        raise PermissionError('Only stopped, unfilled attempts without broker receipts can be released')
    wait=release_wait(row,now)
    if wait:
        raise PermissionError(f'Wait two minutes after stopping for delayed broker reports. {wait}s remaining.')
    kite = kite_factory()
    user = (kite.profile() or {}).get('user_id')
    if not user or hashlib.sha256(user.encode()).hexdigest()!=row['preview'].get('session_fingerprint'):
        raise PermissionError('Kite account differs from the entry account')
    symbols = {l['payload']['tradingsymbol'] for l in row['legs']}
    tags = {l['tag'] for l in row['legs']}
    positions = kite.positions()
    reports = [kite.orders(), kite.trades(), positions.get('net'), positions.get('day')]
    for rows in reports:
        if not isinstance(rows,list) or any(not isinstance(r,dict) or not r.get('tradingsymbol') for r in rows):
            raise PermissionError('Complete Kite orders, trades and positions are required')
        for r in rows:
            if r.get('tag') in tags or r['tradingsymbol'] in symbols:
                raise PermissionError('Matching Kite activity found. Reconcile orders and fills before release.')
    row.update(state='CLOSED', closed_at=now.isoformat(), empty_verified_at=now.isoformat(),
               note='Stopped attempt released after operator verification and empty Kite checks.')
    store.save(row)
    log.info('NIFTY3 stopped empty attempt released execution=%s',row['id'])
    return dict(released=True, note='Empty attempt released. Generate a new basket for a fresh review.')


def _mark_stopped(db,account,eid,record,now):
    record['entry_stopped_at'] = now.isoformat()
    record['version'] += 1
    if all(l['status']=='NOT_SUBMITTED' and not l['order_id'] and not l['filled'] for l in record['legs']):
        record.update(state='CLOSED', closed_at=now.isoformat())
    db.execute('UPDATE trade_protected_execution SET data=?,version=? WHERE account_id=? AND id=?',
               (json.dumps(record), record['version'], account, eid))


def stop_all(repo, account, now):
    """Stop only this profile's unfinished NIFTY3 entries. No broker calls."""
    ProtectedExecutionRepository(repo.path)
    stopped = cleared = 0
    with repo.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        # Include countdowns and requests waiting to link their execution ID.
        db.execute("""UPDATE nifty3_previews SET payload=json_set(payload,'$.entry_stopped_at',?)
                      WHERE account=? AND json_extract(payload,'$.entry_stopped_at') IS NULL
                      AND (expires_at>? OR id IN (SELECT preview_id FROM nifty3_submissions
                           WHERE account=? AND execution_id IS NULL))""",
                   (now.isoformat(),account,now.isoformat(),account))
        rows = db.execute("""SELECT id,data FROM trade_protected_execution WHERE account_id=?
                             AND json_extract(data,'$.origin')='NIFTY3'
                             AND json_extract(data,'$.mode')='LIVE'
                             AND json_extract(data,'$.state') NOT IN ('OPEN','CLOSED')
                             AND json_extract(data,'$.entry_stopped_at') IS NULL""",(account,)).fetchall()
        for eid,raw in rows:
            record=json.loads(raw)
            if record.get('exit_legs') or record.get('exit_latched_at') or not record.get('legs'):
                continue
            _mark_stopped(db,account,eid,record,now)
            stopped+=1
            cleared+=int(record['state']=='CLOSED')
    log.info('NIFTY3 stop all stopped=%d empty=%d',stopped,cleared)
    return dict(stopped=stopped, cleared=cleared, active=repo.submissions(account))


def submission_failure(exc):
    """Only definitive non-acceptance can release a reservation without a receipt."""
    from kite_broker_adapter import KitePreflightError
    if isinstance(exc, KitePreflightError):
        if str(exc).startswith('MONTHLY_RISK_BLOCKED'):
            return True, 'Monthly risk guard blocked submission before Kite.'
        return True, 'Local preflight failed before submission. Check Kite session, positions and risk ledger.'
    cause = exc.__cause__ or exc
    # Only typed SDK client errors qualify. Do not classify timeouts, 5xx
    # responses, unparseable replies or free-form error strings as rejection.
    code = getattr(cause, 'code', None)
    kind = type(cause).__name__
    if type(cause).__module__ == 'kiteconnect.exceptions' and code in (400,401,403,422):
        reasons = {
            'InputException':'Check the contract, quantity, tick size and price.',
            'OrderException':'Check order parameters and broker risk restrictions.',
            'TokenException':'Reconnect this profile in Kite Setup.',
            'PermissionException':'Check API trading permissions and permitted order IP.',
        }
        if kind in reasons:
            return True, f'Kite rejected the request (HTTP {code}, {kind}). '+reasons[kind]
    return False, 'Kite receipt unknown. Reconcile by order tag before retrying.'
