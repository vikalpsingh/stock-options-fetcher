"""Preview and explicitly approved LIVE entry; no automated exit activation."""
from .domain import configuration,expiries,generate,preview
from app_time import is_quote_fresh
from nifty_options_engine.market_session import get_nse_market_session


def dispatch(repo,account,action,body,now,kite_factory,master_loader,context_loader,risk_config):
    from time import monotonic
    from datetime import timedelta
    started=monotonic()
    repo.initialize(account)
    if action=='state':return repo.state(account)
    if action=='performance':
        from .performance import account_report
        return account_report(repo.path,account,repo.state(account)['config']['execution_mode'])
    if action in {'config','generate','preview','place','close','close-review','close-status','disable','stop-and-clean','execution-stop','release-empty','execution-status','execution-continue','test-rejection','review-start','review-prices'}:
        repo.authorize(account,body.get('csrf'))
    if action=='stop-and-clean':
        from .entry_stop import stop_all
        if body.get('confirmation') is not True:
            raise PermissionError('Confirm stopping all entries for this profile')
        return stop_all(repo,account,now)
    if action in {'execution-stop','release-empty'}:
        from .entry_stop import stop,release_empty
        if body.get('confirmation') is not True:
            raise PermissionError('Confirm the basket action')
        return stop(repo,account,body,now) if action=='execution-stop' else release_empty(repo,account,body,now,kite_factory)
    if action in {'review-start','review-prices'}:
        from .review import dispatch_review, ReservationConflict
        try:
            return dispatch_review(repo,account,action,body,now,master_loader,context_loader,risk_config,kite_factory)
        except ReservationConflict as exc:
            return dict(started=False,conflict=exc.conflict)
    if action=='execution-continue':
        from trade_protected_execution import ProtectedExecutionRepository
        from .execution import owned,advance,status
        from .capital import assess
        from kite_broker_adapter import KiteBrokerAdapter
        from nifty_options_engine.service import approve_entry,sync_execution_fills
        executions=ProtectedExecutionRepository(repo.path)
        record=owned(executions,account,str(body.get('execution_id') or ''))
        if body.get('confirmation') is not True or not record.get('basket_consent'):
            raise PermissionError('Existing confirmed basket consent required')
        if record['mode']!='LIVE' or not record.get('strategy_id'):
            raise PermissionError('A registered LIVE execution is required')
        if record.get('exit_legs') or record['state']=='CLOSED':
            raise PermissionError('Exit already started. Use basket exit status.')
        master=master_loader()
        from .submission import validator_for
        validate=validator_for(repo,account,master,context_loader,risk_config,now,kite_factory())
        broker=KiteBrokerAdapter(kite_factory(),paper_trading=False,account_id=account)
        row=advance(executions,account,record['id'],broker,validate,now)
        sync_execution_fills(repo.path,row)
        return status(row)
    if action=='test-rejection':
        from datetime import datetime
        import json
        if body.get('confirmation') is not True:raise PermissionError('Explicit simulated test confirmation required')
        if get_nse_market_session(now)['status']!='MARKET_CLOSED':raise PermissionError('This test is for closed sessions only')
        p=repo.get_preview(account,str(body.get('preview_id') or ''),now)
        if (now-datetime.fromisoformat(p['created_at'])).total_seconds()<10:raise PermissionError('Wait the full ten seconds')
        legs=[dict(contract=l['symbol'],side=l['side'],quantity=l['quantity'],filled=0,average=None,
            limit=l.get('limit'),order_id=None,status='NOT_SUBMITTED') for l in p['legs']]
        next(l for l in legs if l['side']=='BUY')['status']='SIMULATED_REJECTION'
        result=dict(state='TEST_REJECTED',all_filled=False,legs=legs,
            note='Simulated first hedge rejection. No Kite API order call. All remaining legs withheld; no exposure created.')
        with repo.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS nifty3_test_runs(account TEXT,preview_id TEXT,result TEXT,PRIMARY KEY(account,preview_id))')
            c.execute('INSERT OR IGNORE INTO nifty3_test_runs VALUES (?,?,?)',(account,p['preview_id'],json.dumps(result)))
            return json.loads(c.execute('SELECT result FROM nifty3_test_runs WHERE account=? AND preview_id=?',(account,p['preview_id'])).fetchone()[0])
    if action=='execution-status':
        from trade_protected_execution import ProtectedExecutionRepository
        from .execution import owned,refresh_status
        from kite_broker_adapter import KiteBrokerAdapter
        executions=ProtectedExecutionRepository(repo.path)
        record=owned(executions,account,str(body.get('execution_id') or ''))
        if record['mode']!='LIVE':
            raise PermissionError('PAPER fill simulator is not integrated')
        if record['state']=='REVIEW':
            from .execution import status
            from .review import reserved_basket
            result=status(record)
            conflict=reserved_basket(repo,account,dict(legs=[dict(symbol=l['contract']) for l in result['legs']]))
            result.update(can_continue=False,can_resume_hedges=False,conflict=conflict,
                          note='No order submitted. '+(conflict['message'] if conflict else
                               'Stop this review and generate a new basket.'))
            return result
        # This endpoint only reads orders/trades; it cannot continue entry or modify.
        broker=KiteBrokerAdapter(kite_factory(),paper_trading=False,account_id=account)
        result=refresh_status(executions,account,record['id'],broker)
        from nifty_options_engine.service import sync_execution_fills
        sync_execution_fills(repo.path,executions.get(account,record['id']))
        return result
    if action=='config':
        if body['config'].get('execution_mode')=='LIVE' and body.get('live_ack') is not True:
            raise PermissionError('Tick Enable LIVE orders to save LIVE mode')
        return dict(config=repo.save_config(account,body['config']))
    if action=='place':
        from .submission import place
        return place(repo,account,body,now,kite_factory,master_loader,context_loader,risk_config)
    if action=='disable':
        return dict(config=repo.save_config(account,{**repo.state(account)['config'],'entries_enabled':False}))
    if action in {'close','close-review','close-status'}:
        from .manual_exit import close
        return close(repo,account,action,body,kite_factory,master_loader,context_loader)
    if action=='expiries':return dict(expiries=expiries(master_loader(),now,repo.state(account)['config']['min_dte']))
    if action not in {'generate','preview'}:raise ValueError('Unknown NIFTY-Research operation')
    config=configuration(body.get('config') or repo.state(account)['config'],now)
    kite=kite_factory();master=master_loader()
    from .spot import fetch_spot
    fetched_at=now+timedelta(seconds=monotonic()-started)
    session=get_nse_market_session(fetched_at)
    quote,spot_now=fetch_spot(kite,fetched_at,session)
    basket=generate(config,master,quote.get('last_price'),spot_now)
    context=context_loader(basket['selection'],master)
    context={**context,'market_session':session}
    # Re-generate against the context spot: never approve an outdated shorter OTM distance.
    fresh=generate(config,master,context['spot'],context['now'])
    if fresh['selection']!=basket['selection']:raise ValueError('Spot moved enough to change strikes; regenerate basket')
    from .readiness import calculate
    risk={**risk_config,'live_enabled':True} if config['execution_mode']=='LIVE' and repo.state(account)['execution_enabled'] else risk_config
    original=preview(fresh,context,risk)
    original_readiness=calculate(kite,context,original,now,repo,account)
    regime=original_readiness['confirmed_regime']
    if config['strike_selection']=='VOLATILITY_ADAPTIVE':
        from .delta_search import search,basket_from_candidate
        from .selection_policy import apply_policy
        research=search(kite,master,original,original_readiness,context['now'])
        accepted=[];rejected=[]
        for candidate in research['candidates']:
            proposed=basket_from_candidate(original,candidate)
            fresh_context={**context_loader(proposed['selection'],master),'market_session':session}
            # Candidate economics use this actual quantity's fresh basket margin,
            # never a scaled one-lot estimate. Existing vetoes remain mandatory.
            checked=preview(proposed,fresh_context,risk)
            checked['readiness']=original_readiness
            apply_policy(checked,original)
            if checked['risk_eligible']:
                accepted.append((checked,fresh_context,candidate))
                if len(accepted)==3:break
            else:rejected.append(dict(width=candidate['width'],reasons=checked['reasons']))
        if accepted:
            result,chosen_context,_=accepted[0]
            result['readiness']=calculate(kite,chosen_context,result,chosen_context['now'],repo,account)
            from .delta_search import BANDS
            final_regime=result['readiness']['confirmed_regime'].get('market_regime')
            verified=result['readiness'].get('analytics',{}).get('legs',[])
            for kind in ('PE','CE'):
                short=next((l for l in verified if l['side']=='SELL' and l['option_type']==kind),None)
                band=BANDS.get(final_regime,{}).get(kind)
                if not short or not band or not band[0]<=abs(short['analytics']['forward_delta'])<=band[1]:
                    result['reasons'].append('NO TRADE: refreshed '+kind+' delta does not satisfy regime band')
            apply_policy(result,original)
        else:
            result=original;result['readiness']=original_readiness
            result['reasons']+=research['reasons'] or ['NO TRADE: dynamic candidates failed fresh margin/risk validation']
            apply_policy(result,original)
        result['delta_search']={k:v for k,v in research.items() if k!='candidates'}
        result['delta_search'].update(selected='FIRST_RISK_VERIFIED' if accepted else None,
            evaluated_shortlist=len(rejected)+len(accepted),rejected=rejected,
            top_candidates=[dict(width=c['width'],net_credit=r['net_credit'],maximum_loss=r['maximum_loss'],
                margin=r['margin'],short_deltas={l['option_type']:l['analytics']['forward_delta'] for l in c['legs'] if l['side']=='SELL'},
                legs=[dict(symbol=l['symbol'],side=l['side'],strike=l['strike']) for l in c['legs']]) for r,_,c in accepted])
        return repo.save_preview(account,result,now+timedelta(seconds=monotonic()-started))
    fresh=generate(config,master,context['spot'],context['now'],regime)
    if fresh['selection']!=basket['selection']:
        context={**context_loader(fresh['selection'],master),'market_session':session}
        checked=generate(config,master,context['spot'],context['now'],regime)
        if checked['selection']!=fresh['selection']:raise ValueError('Spot or trend changed; regenerate basket')
    result=preview(fresh,context,risk)
    result['readiness']=calculate(kite,context,result,now,repo,account) if fresh['selection']!=basket['selection'] else original_readiness
    from .selection_policy import apply_policy
    apply_policy(result,original)
    return repo.save_preview(account,result,now+timedelta(seconds=monotonic()-started))
