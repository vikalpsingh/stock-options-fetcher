"""Server-timed countdown followed by a 30-second review window."""
from datetime import datetime,timedelta
from time import monotonic
from copy import deepcopy
from .domain import preview
from .selection_policy import apply_policy


def reserved_basket(repo,account,basket):
    from trade_protected_execution import ProtectedExecutionRepository
    symbols={l['symbol'] for l in basket['legs']}
    for row in ProtectedExecutionRepository(repo.path).recent_baskets(account):
        if (row.get('origin')!='NIFTY3' or row['mode']!='LIVE' or row['state'] in ('REVIEW','CLOSED')):
            continue
        overlap=symbols.intersection(l['payload']['tradingsymbol'] for l in row['legs'])
        if overlap:
            return dict(id=row['id'],message='Basket '+row['id'][:8]+' ('+row['state']+') reserves '+', '.join(sorted(overlap))+
                        '. Open Active basket monitoring and verify that basket before entry.')


class ReservationConflict(PermissionError):
    def __init__(self, conflict):
        self.conflict=conflict
        super().__init__(conflict['message'])


def check_reserved(repo,account,basket):
    conflict=reserved_basket(repo,account,basket)
    if conflict:
        raise ReservationConflict(conflict)


def dispatch_review(repo,account,action,body,now,master_loader,context_loader,risk_config,kite_factory=None):
    # Expired indicative data may start a review, never authorize submission.
    # Fresh prices/risk are mandatory after the server countdown.
    p=repo.get_preview(account,str(body.get('preview_id') or ''),now,allow_expired=action=='review-start')
    if repo.submission(account,p['preview_id'])[0]:
        raise PermissionError('Basket already submitted; reconcile existing execution')
    if action=='review-start':
        if p.get('submit_until'):
            raise PermissionError('Refresh to create a new review before restarting countdown')
        direct=body.get('place_after_countdown') is True
        if direct:
            if (not p.get('cmp_terms') or p['config']['execution_mode']!='LIVE'
                    or p['config']['strategy']!='IRON_CONDOR' or body.get('cmp_max_loss')!=p['cmp_terms']['max_loss']):
                raise PermissionError('Confirm the displayed LIVE condor price policy')
            check_reserved(repo,account,p)
        p['place_after_countdown']=direct
        p['countdown_started_at']=now.isoformat()
        p['expires_at']=(now+timedelta(seconds=40 if direct else 30)).isoformat()
        if direct:
            p['submit_until']=p['expires_at']
        repo.update_preview(account,p)
        return {'started':True,'expires_at':p['expires_at']}
    start=datetime.fromisoformat(p.get('countdown_started_at') or now.isoformat())
    if not 10 <= (now-start).total_seconds() < 30:
        raise PermissionError('Refresh, then complete the ten-second countdown')
    if p.get('submit_until'):
        raise PermissionError('Price refresh already completed; Refresh to restart review')
    clock=monotonic()
    context=context_loader(p['selection'],master_loader())
    from nifty_options_engine.market_session import get_nse_market_session
    context={**context,'market_session':get_nse_market_session(context['now'])}
    fresh=preview(deepcopy(p),context,{**risk_config,'live_enabled':True})
    if p.get('dynamic_selection'):
        from .readiness import calculate
        if kite_factory is None:raise PermissionError('Fresh strategy validation unavailable')
        fresh['readiness']=calculate(kite_factory(),context,fresh,context['now'],repo,account)
        apply_policy(fresh)
    if p['config'].get('execution_mode')=='LIVE':
        if not context.get('live_ack_enabled') or not context.get('session_fingerprint'):
            fresh.setdefault('reasons',[]).append('Kite LIVE permission/account verification required')
            fresh['risk_eligible']=False
    ready=now+timedelta(seconds=monotonic()-clock)
    deadline=(ready+timedelta(seconds=30)).isoformat()
    fresh.update(preview_id=p['preview_id'],created_at=p['created_at'],
                 countdown_started_at=p['countdown_started_at'],prices_refreshed_at=ready.isoformat(),
                 submit_until=deadline,expires_at=deadline)
    repo.update_preview(account,fresh)
    return fresh
