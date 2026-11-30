"""Explicit, idempotent LIVE entry; reuses NIFTY ledger and hedge-first executor."""
from datetime import datetime,timedelta
import logging
from .execution import advance,status,owned
from .capital import assess
from .selection_policy import apply_override
from .domain import preview,generate,execution_risk_config
from nifty_options_engine.ticket import build_ticket
from nifty_options_engine.service import persist_review,sync_execution_fills,approve_entry
from nifty_options_engine.market_session import get_nse_market_session
from trade_protected_execution import ProtectedExecutionRepository
from kite_broker_adapter import KiteBrokerAdapter
from app_time import is_quote_fresh

log=logging.getLogger(__name__)


def validator_for(repo,account,master,context_loader,risk_config,now,kite=None):
    def validate(record,stage):
        sync_execution_fills(repo.path,record)
        c=context_loader(record['preview']['selection'],master)
        saved=repo.state(account)['config']
        if saved['execution_mode']!='LIVE' or not saved['entries_enabled']:
            raise PermissionError('Enable LIVE entries for this NIFTY3 profile')
        if not c.get('live_ack_enabled') or not c.get('session_fingerprint') or c['session_fingerprint']!=record['preview'].get('session_fingerprint'):
            raise PermissionError('Kite LIVE permission/account identity changed or TEST mode is active')
        if not get_nse_market_session(c['now']).get('new_entries_allowed'):
            raise PermissionError('Exchange session does not allow new entries')
        if not '10:00'<=c['now'].strftime('%H:%M')<'11:30':
            raise PermissionError('Entry continuation is allowed only 10:00–11:30 IST')
        for leg in record['legs']:
            if leg['filled'] < leg['payload']['quantity']:
                quote=c['quotes'].get('NFO:'+leg['payload']['tradingsymbol'],{})
                if not is_quote_fresh(quote,15,c['now']):
                    raise PermissionError('Fresh option quotes within 15 seconds required')
        check=assess(c.get('margin'),record['preview']['max_loss'],c.get('broker_available_margin'),c.get('broker_available_funds'))
        if not check['allowed']:raise PermissionError('; '.join(check['reasons']))
        # NIFTY3 LIVE permission is separately acknowledged. All remaining shared
        # risk settings, monthly controls and hedge checks are unchanged.
        policy=record.get('nifty3_config') or saved
        if record['preview']['max_loss']/int(record['preview']['selection']['lots'])>float(policy.get('max_loss_per_lot',10000)):
            raise PermissionError('Reviewed loss exceeds configured per-lot limit')
        effective=execution_risk_config(risk_config,(record.get('nifty3_config') or saved))
        approve_entry(record,c,{**effective,'live_enabled':True})
        if record.get('nifty3_basket'):
            if kite is None:raise PermissionError('Live regime refresh unavailable')
            from copy import deepcopy
            from .readiness import calculate
            from .selection_policy import apply_policy
            snapshot=deepcopy(record['nifty3_basket'])
            c['market_session']=get_nse_market_session(c['now'])
            snapshot['readiness']=calculate(kite,c,snapshot,c['now'],repo,account)
            if snapshot['config'].get('strike_selection')=='VOLATILITY_ADAPTIVE':
                from .adaptive_execution import validate_candidate
                validate_candidate(snapshot,c,snapshot['readiness'])
            apply_policy(snapshot)
            apply_override(snapshot, bool(record.get("strategy_override")))
            if not snapshot['risk_eligible']:raise PermissionError('Fresh strategy policy: '+'; '.join(snapshot['reasons']))
    return validate


def place(repo,account,body,now,kite_factory,master_loader,context_loader,risk_config):
    if body.get('confirmation') is not True or body.get('live_ack') is not True or body.get('manual_exit_ack') is not True:
        raise PermissionError('Confirm LIVE orders and manual exit responsibility')
    override=body.get('strategy_override') is True
    if override and body.get('override_ack') is not True:
        raise PermissionError('Tick the strategy override acknowledgement')
    key=str(body.get('preview_id') or '')
    exists,eid=repo.submission(account,key)
    executions=ProtectedExecutionRepository(repo.path)
    if exists:
        if not eid:raise PermissionError('Submission registration pending; reconcile before retrying')
        return status(owned(executions,account,eid))
    saved=repo.get_preview(account,key,now)
    if not saved.get('submit_until') or not saved.get('prices_refreshed_at') or not datetime.fromisoformat(saved['prices_refreshed_at']) <= now < datetime.fromisoformat(saved['submit_until']):
        raise PermissionError('Submission window expired. Refresh, Countdown, then Submit within 10 seconds.')
    cfg=repo.state(account)['config']
    if cfg['execution_mode']!='LIVE' or not cfg['entries_enabled'] or saved['config']['execution_mode']!='LIVE':
        raise PermissionError('Save LIVE mode and generate a fresh LIVE preview')
    apply_override(saved,override)
    if not saved['risk_eligible']:raise PermissionError('Mandatory preview checks: '+'; '.join(saved.get('reasons',[]) or ['Resolve preview risk blocks before submission']))
    risk_config=execution_risk_config(risk_config,saved['config'])
    master=master_loader();context=context_loader(saved['selection'],master)
    if not context.get('live_ack_enabled') or not context.get('session_fingerprint'):
        raise PermissionError('Kite LIVE permission is disabled or local TEST is active')
    context={**context,'market_session':get_nse_market_session(context['now'])}
    if saved.get('dynamic_selection'):
        from .readiness import calculate
        from .selection_policy import apply_policy
        saved['readiness']=calculate(kite_factory(),context,saved,context['now'],repo,account)
        if saved['config'].get('strike_selection')=='VOLATILITY_ADAPTIVE':
            from .adaptive_execution import validate_candidate
            validate_candidate(saved,context,saved['readiness'])
        else:
            current=generate(saved['config'],master,context['spot'],context['now'],saved['readiness']['confirmed_regime'])
            if current['selection']!=saved['selection']:
                raise PermissionError('Spot/trend selection changed. Generate and review a new basket.')
    fresh=preview(saved,context,{**risk_config,'live_enabled':True})
    if saved.get('dynamic_selection'):
        fresh['readiness']=saved['readiness'];apply_policy(fresh)
    apply_override(fresh,override)
    if not fresh['risk_eligible']:raise PermissionError('Fresh basket checks blocked: '+'; '.join(fresh['reasons']))
    old={l['symbol']:l for l in saved['legs']}
    for leg in fresh['legs']:
        previous=old[leg['symbol']]['limit']
        if previous is None or leg['limit'] is None or (leg['limit']>previous if leg['side']=='BUY' else leg['limit']<previous):
            raise PermissionError('Executable price worsened; refresh and review again')
    ticket=build_ticket(saved['selection'],context,{**risk_config,'live_enabled':True})
    if not ticket['eligible']:raise PermissionError('Shared risk checks blocked LIVE entry')
    # Submit only reviewed price-protected LIMITs; LTP is not guaranteed executable.
    for p in ticket['order_payloads']:
        p['price']=old[p['tradingsymbol']]['limit'];p['order_type']='LIMIT'
    ticket['max_loss']=saved['maximum_loss']
    if not repo.claim_submission(account,key):
        raise PermissionError('This preview is already being submitted; reconcile it')
    # Claim is never automatically released after failure: ambiguous registration
    # must not create a second basket. No API call precedes durable linkage.
    row=persist_review(repo.path,account,ticket)
    row.update(origin='NIFTY3',nifty3_config=saved['config'],strategy_override=dict(ack=True,at=now.isoformat(),reasons=saved.get('overridden_strategy_reasons',[])) if override else None,reviewed_at=(datetime.fromisoformat(saved['prices_refreshed_at'])-timedelta(seconds=10)).isoformat(),nifty3_preview_id=key,
               manual_exit_ack=True,nifty3_basket=saved if saved.get('dynamic_selection') else None,research_metadata={
                   'strategy_version':'LEGACY','holding_mode':saved['config'].get('holding_mode','UNKNOWN'),
                   'market_regime':(saved.get('readiness') or {}).get('market_regime','UNKNOWN'),
                   'entry_hour':context['now'].strftime('%H:00'),
                   'expiry_dte':saved.get('dte'), 'hedge_width':saved['config'].get('hedge_width'),
                   'configuration_snapshot':saved['config'],
                   'note':'Entry-time snapshot; historical records are not retroactively classified.'})
    row=executions.save(row);repo.link_submission(account,key,row['id'])
    broker=KiteBrokerAdapter(kite_factory(),paper_trading=False,account_id=account)
    validate=validator_for(repo,account,master,context_loader,risk_config,now,kite_factory())
    try:
        row=advance(executions,account,row['id'],broker,validate,now,confirmed=True)
        sync_execution_fills(repo.path,row)
    except Exception as exc:
        # Return the durable ID even after a submission/validation failure so the
        # same dialog can reconcile. Never re-register or repeat the API call.
        row=executions.get(account,row['id'])
        log.warning('NIFTY3 entry requires reconciliation execution=%s error_type=%s',row['id'],type(exc).__name__)
        result=status(row);result['note']='Entry interrupted; reconcile saved execution. No automatic retry.'
        return result
    log.info('NIFTY3 entry execution=%s state=%s',row['id'],row['state'])
    return status(row)
