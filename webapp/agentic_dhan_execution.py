"""PAPER-only handoff into the existing TRADE protected execution ledger.

No scheduler or HTTP activation yet. Callbacks must be server-side TRADE review /
risk functions, never submitted browser eligibility or margin values.
"""
from copy import deepcopy
import json
from app_time import to_ist
from agentic_dhan import amount, choose_pair
from trade_protected_execution import start_execution, reconcile_execution, confirm_short


def reviewed_candidates(scan_rows, review, now):
    """Rebuild each eligible scan row through TRADE Step 4 before ranking."""
    result=[]
    for row in scan_rows:
        if row.get('eligible') is not True:
            continue
        preview, checks = review(deepcopy(row))
        if not checks or any(c.get('status') not in {'PASS','WARNING','INFO'} for c in checks):
            continue
        if preview.get('eligible') is not True or preview.get('liquidity') != 'PASS':
            continue
        try:
            capital=amount(preview['final_margin'])
            fees=amount(preview['estimated_fees'])
            profit=amount(preview['max_profit'])-fees
            loss=amount(preview['max_loss'])+fees
            if capital<=0 or fees<0 or loss<=0:
                continue
        except (ValueError,KeyError):
            continue
        # Validation of freshness, metadata and all risk gates belongs to the
        # fresh server review; do not promote a persisted scan to an approval.
        result.append(dict(candidate_id=preview['short_symbol']+'|'+preview['hedge_symbol'],
            eligible=True,protected=preview.get('strategy_type') in {'BULL_PUT_SPREAD','BEAR_CALL_SPREAD'},
            fresh=True,capital_verified=True,verified_capital=str(capital),net_max_profit=str(profit),
            reviewed_at=to_ist(now).isoformat(),max_loss=str(loss),preview=deepcopy(preview)))
    return result


def _paper(broker):
    if getattr(broker,'paper_trading',False) is not True or getattr(broker,'dry_run',False):
        raise PermissionError('AgenticDhan entry integration is PAPER-only.')


def begin_paper_entry(agents, executions, account, scan_rows, review, validator,
                      broker, now, session_open, acknowledged=False):
    _paper(broker)
    now=to_ist(now)
    if not acknowledged:
        raise PermissionError('Explicit agent mandate acknowledgement required.')
    if not session_open or not (10,0) <= (now.hour,now.minute) < (15,15):
        raise PermissionError('New agent entries require an open session between 10:00 and 15:15 IST.')
    config=agents.config(account)
    if config.get('profile_enabled') is not True:
        raise PermissionError('Enable AgenticDhan for this profile in Kite Setup first.')
    candidate=choose_pair(reviewed_candidates(scan_rows,review,now),config['capital_limit'],config.get('day_one_target_pct',1))
    if not candidate:
        return dict(state='NO_ELIGIBLE_PAIR')
    preview=deepcopy(candidate['preview'])
    preview['hedged_order_acknowledged']=True
    preview['allocated_margin']=float(amount(candidate['verified_capital']))
    # Fresh validation must throw on any block. Persist ownership before submission.
    validator(preview)
    key,intent,created=agents.reserve_entry(account,now.date().isoformat(),dict(
        status='ENTRY_PENDING',preview=preview,capital=candidate['verified_capital'],created_at=now.isoformat()))
    if not created:
        return recover_paper_entry(agents,executions,account,key,broker)
    record=start_execution(executions,account,key,preview,'PAPER',broker,validator)
    agents.register(account,'PAPER',record['id'],intent['capital'],intent['created_at'])
    return record


def recover_paper_entry(agents, executions, account, key, broker):
    """Never resubmit an ambiguous BUY, including a crash before ledger insertion."""
    _paper(broker)
    intent=agents.intent(account,key)
    with executions.connect() as db:
        row=db.execute('SELECT data FROM trade_protected_execution WHERE account_id=? AND request_key=?',
                       (account,key)).fetchone()
    if not row:
        return dict(state='RECONCILIATION_REQUIRED',reason='Reserved agent entry has no execution record; no automatic retry.')
    record=json.loads(row['data'])
    if record['mode']!='PAPER':
        raise PermissionError('Execution mode mismatch.')
    agents.register(account,'PAPER',record['id'],intent['capital'],intent['created_at'])
    return reconcile_execution(executions,account,record['id'],broker)


def continue_paper_entry(agents, executions, account, key, broker, validator, acknowledged=False):
    record=recover_paper_entry(agents,executions,account,key,broker)
    if record['state']=='HEDGE_FILLED':
        return confirm_short(executions,account,record['id'],broker,validator,acknowledged=acknowledged)
    return record
