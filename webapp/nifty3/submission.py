"""Explicit, idempotent LIVE entry; reuses NIFTY ledger and hedge-first executor."""
from datetime import datetime,timedelta
import logging
import math
from .execution import advance,status,owned
from .capital import assess
from .selection_policy import apply_override
from .domain import preview,execution_risk_config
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
        from time import monotonic
        loaded_at=monotonic()
        saved=repo.state(account)['config']
        if saved['execution_mode']!='LIVE' or not saved['entries_enabled']:
            raise PermissionError('Enable LIVE entries for this NIFTY3 profile')
        if not c.get('live_ack_enabled') or not c.get('session_fingerprint') or c['session_fingerprint']!=record['preview'].get('session_fingerprint'):
            raise PermissionError('Kite LIVE permission/account identity changed or TEST mode is active')
        if not get_nse_market_session(c['now']).get('new_entries_allowed'):
            raise PermissionError('Exchange session does not allow new entries')
        effective=execution_risk_config(risk_config,record.get('nifty3_config') or saved)
        age_limit=effective['nifty3_entry_age']
        for leg in record['legs']:
            if leg['filled'] < leg['payload']['quantity']:
                quote=c['quotes'].get('NFO:'+leg['payload']['tradingsymbol'],{})
                if not is_quote_fresh(quote,age_limit,c['now']):
                    raise PermissionError(f'Fresh option quotes within {age_limit} seconds required')
        check=assess(c.get('margin'),record['preview']['max_loss'],c.get('broker_available_margin'),c.get('broker_available_funds'))
        if not check['allowed']:raise PermissionError('; '.join(check['reasons']))
        # NIFTY3 LIVE permission is separately acknowledged. All remaining shared
        # risk settings, monthly controls and hedge checks are unchanged.
        policy=record.get('nifty3_config') or saved
        if record['preview']['max_loss']/int(record['preview']['selection']['lots'])>float(policy.get('max_loss_per_lot',10000)):
            raise PermissionError('Reviewed loss exceeds configured per-lot limit')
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
        if record.get('cmp_terms') and stage in ('ENTRY','SELL'):
            from .cmp_entry import price_unsent
            from .spot import receipt_time
            def clock():
                return c['now']+timedelta(seconds=monotonic()-loaded_at)
            # Read the book after slower strategy checks. Missing rows must
            # invalidate the earlier quotes, never fall back to the old limits.
            symbols=['NFO:'+leg['payload']['tradingsymbol'] for leg in record['legs']]
            latest=kite.quote(symbols)
            received=receipt_time(latest,symbols,clock)
            quotes={**c['quotes'],**{key:latest.get(key) or {} for key in symbols}}
            priced={**c,'now':received,'quotes':quotes}
            price_unsent(record,priced,stage,kite,age_limit,clock=clock)
            at=clock()
            session=get_nse_market_session(at)
            if not session.get('new_entries_allowed'):
                raise PermissionError('Entry session closed during CMP validation')
            c={**priced,'now':at,'market_session':session}
        approve_entry(record,c,{**effective,'live_enabled':True})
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
    if saved.get('place_after_countdown'):
        reviewed_at=datetime.fromisoformat(saved['countdown_started_at'])
        if body.get('cmp_entry') is not True or not 10 <= (now-reviewed_at).total_seconds() < 40:
            raise PermissionError('Complete the ten-second CMP countdown before submission')
        from .review import check_reserved
        check_reserved(repo,account,saved)
    else:
        if not saved.get('submit_until') or not saved.get('prices_refreshed_at') or not datetime.fromisoformat(saved['prices_refreshed_at']) <= now < min(datetime.fromisoformat(saved['submit_until']), datetime.fromisoformat(saved['prices_refreshed_at'])+timedelta(seconds=30)):
            raise PermissionError('Submission window expired. Refresh, Countdown, then Submit within 30 seconds.')
        reviewed_at=datetime.fromisoformat(saved['prices_refreshed_at'])-timedelta(seconds=10)
    if saved.get('entry_stopped_at'):
        raise PermissionError('Entry stopped. Generate a fresh review.')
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
        # Regime and OTM checks still apply to the reviewed strikes. A new
        # recommendation is not a change to the contracts the user approved.
    fresh=preview(saved,context,{**risk_config,'live_enabled':True})
    if saved.get('dynamic_selection'):
        fresh['readiness']=saved['readiness'];apply_policy(fresh)
    apply_override(fresh,override)
    if not fresh['risk_eligible']:raise PermissionError('Fresh basket checks blocked: '+'; '.join(fresh['reasons']))
    old={l['symbol']:l for l in saved['legs']}
    if len(old)!=len(saved['legs']) or len(old) not in (2,4):
        raise PermissionError('Invalid reviewed basket')
    for leg in fresh['legs']:
        previous=old.get(leg['symbol'],{}).get('limit')
        if not all(isinstance(price,(int,float)) and math.isfinite(price) and price>0
                   for price in (previous,leg.get('limit'))):
            raise PermissionError('Valid reviewed limits and executable prices required')
    ticket=build_ticket(saved['selection'],context,{**risk_config,'live_enabled':True})
    if not ticket['eligible']:raise PermissionError('Shared risk checks blocked LIVE entry')
    # Submit only reviewed price-protected LIMITs; LTP is not guaranteed executable.
    reviewed={(l['symbol'],l['side'],l['quantity']) for l in saved['legs']}
    payloads=ticket['order_payloads']
    if len(payloads)!=len(old) or reviewed!={(p['tradingsymbol'],p['transaction_type'],p['quantity']) for p in payloads}:
        raise PermissionError('Reviewed contract, side or quantity changed')
    cmp_terms=saved.get('cmp_terms') if body.get('cmp_entry') is True else None
    if body.get('cmp_entry') is True and (not cmp_terms or saved['config']['strategy']!='IRON_CONDOR'
            or len(old)!=4 or body.get('cmp_max_loss')!=cmp_terms['max_loss']):
        raise PermissionError('Review and confirm the CMP loss ceiling')
    log.info('NIFTY3 LIMIT review accepted legs=%d cmp=%s',len(old),bool(cmp_terms))
    for p in payloads:
        p['price']=old[p['tradingsymbol']]['limit'];p['order_type']='LIMIT'
    ticket['max_loss']=cmp_terms['max_loss'] if cmp_terms else saved['maximum_loss']
    if not repo.claim_submission(account,key):
        raise PermissionError('This preview is already being submitted; reconcile it')
    # Claim is never automatically released after failure: ambiguous registration
    # must not create a second basket. No API call precedes durable linkage.
    row=persist_review(repo.path,account,ticket)
    row.update(origin='NIFTY3',nifty3_config=saved['config'],strategy_override=dict(ack=True,at=now.isoformat(),reasons=saved.get('overridden_strategy_reasons',[])) if override else None,reviewed_at=reviewed_at.isoformat(),nifty3_preview_id=key,
               cmp_terms=cmp_terms,cmp_target=saved.get('target'),fixed_entry_limits=True,review_deadline=saved['submit_until'],manual_exit_ack=True,nifty3_basket=saved if saved.get('dynamic_selection') else None,research_metadata={
                   'strategy_version':'LEGACY','holding_mode':saved['config'].get('holding_mode','UNKNOWN'),
                   'market_regime':(saved.get('readiness') or {}).get('market_regime','UNKNOWN'),
                   'entry_hour':context['now'].strftime('%H:00'),
                   'expiry_dte':saved.get('dte'), 'hedge_width':saved['config'].get('hedge_width'),
                   'configuration_snapshot':saved['config'],
                   'note':'Entry-time snapshot; historical records are not retroactively classified.'})
    row=executions.save(row);repo.link_submission(account,key,row['id'])
    if repo.get_preview(account,key,now,allow_expired=True).get('entry_stopped_at'):
        from .entry_stop import stop
        stop(repo,account,dict(execution_id=row['id']),now)
        return status(executions.get(account,row['id']))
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
        if row['state']=='REVIEW' and all(l['status']=='NOT_SUBMITTED' for l in row['legs']):
            # The first broker call can only follow the atomic REVIEW claim.
            # Invalidate the unclaimed review instead of polling it indefinitely.
            reason='Entry blocked before submission. Refresh the basket.'
            if isinstance(exc,PermissionError) and str(exc).startswith(('CMP ', 'Fresh checks blocked entry:', 'A contract is already reserved','Reconcile the active index','Reviewed loss','Actual hedge cost')):
                reason=str(exc)
            row.update(state='CLOSED',closed_at=now.isoformat(),note=reason)
            return status(executions.save(row))
        result=status(row);result['note']='Entry interrupted; reconcile saved execution. No automatic retry.'
        return result
    log.info('NIFTY3 entry execution=%s state=%s',row['id'],row['state'])
    return status(row)
