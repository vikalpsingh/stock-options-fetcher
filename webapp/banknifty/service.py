"""Account-bound BANKNIFTY controller. PAPER by default. LIVE requires server authorization."""
import json
from contextlib import closing, contextmanager
from monthly_risk_control import month_key
from nifty_options_engine.market_session import get_nse_market_session
from .engine import directional_side, ranking_key, target_amount
from nifty_options_engine.ledger import NiftyStrategyRepository
from nifty_options_engine.directional_trend import timestamp
from .engine import evaluate, margin_check, portfolio, rank, require, stresses, stress_candidate
from .market import market
from .strategy import bank_auto_width, configured, preferences, validate
from .index_spec import BANK, PLUS
from .kite_logs import traced
from .summary import add_pop, distribution, indicative_margin
from .journal import Journal, history, monitor, start


class RiskLedger(NiftyStrategyRepository):
    @contextmanager
    def connect(self):
        with closing(super().connect()) as db, db:
            yield db


def prepare_research(m):
    # Historical marks are distinct from executable quotes and never form orders.
    m['research']=True
    m['quality']='HISTORICAL'
    day=m['session']['last_trading_date']
    def matches(raw):
        try:
            return bool(day and raw and timestamp(raw).date().isoformat()==day)
        except (ValueError,TypeError):
            return False
    require(matches(m['spot_time']),'Last-session '+m.get('underlying','BANKNIFTY')+' spot unavailable.')
    for r in m['chain'].values():
        if r.get('bid') and r.get('ask') and matches(r['asof']):
            r['source']='Last depth'
            # Preserve bid for shorts and ask for hedges at evaluation time.
            r['mark']=(r['bid']+r['ask'])/2
        elif r.get('last_price') and matches(r.get('last_trade')):
            r.update(mark=r['last_price'],source='LTP',asof=r['last_trade'])
    bars=m['frames'].get('5minute',{})
    if matches(bars.get('asof')):
        from .market import classify
        m['regime']=classify(m['frames'],timestamp(bars['asof']))


def policy_from(body):
    raw=body.get('policy',{})
    require(isinstance(raw,dict),'Invalid policy')
    return {k:raw[k] for k in ('holding','auto','basis','value','capital','stop','lots','manual_trend','risk','revision','configured','positional','serial','income_id') if k in raw}


def entry_quote_current(candidate,leg,now,seconds,stamp='asof'):
    if leg.get('deep_checked_at'):
        from .hcredit import deep_buy_allowed
        if deep_buy_allowed(leg,candidate['policy'].get('hcredit'),leg['transaction_type']=='BUY'):
            return 0<=(now-timestamp(leg['deep_checked_at'])).total_seconds()<=5
    return -1<=(now-timestamp(leg[stamp])).total_seconds()<=seconds


def check_fresh(candidate,now):
    if any(not entry_quote_current(candidate,l,now,15) for l in candidate['legs']):
        if 'Refresh expired quotes' not in candidate['blocks']:
            candidate['blocks'].append('Refresh expired quotes')
        candidate.update(eligible=False,pop=None,pop_source=None)
    return candidate


@traced
def dispatch(path,account,action,body,kite,master,config,cache,clock,advisor=None,*,permit=None,owned=None,desk=BANK,hcredit=False,hc_tick=False,nhc=False):
    if nhc:
        from . import nifty_hcredit as nh
        from .index_spec import NHC
        require(desk==PLUS and not hcredit and (not owned or owned.get('origin')==NHC.origin),'Invalid NIFTY-HCredit context')
        nh.validate_request(action,body,internal=bool(owned))
        body={k:body[k] for k in ('mode','id','settings','selection','ack','hc_authorize','interval','months','limits','action_confirm','proposal','selected','exits_only') if k in body}
        if action=='test':
            from .dry_broker import KiteReads
            kite=KiteReads(kite)
            require(hasattr(kite,'profile') and kite.profile().get('user_id'),'Kite session unavailable.')
            action='preview'
        if 'hc_authorize' in body and (body['mode']=='PAPER' or body['hc_authorize'].get('enabled') is False):
            from .hcredit_monitor import authorize
            from .live import LiveJournal
            store=(Journal if body['mode']=='PAPER' else LiveJournal)(path,account,NHC)
            authorize(store,body['hc_authorize'],clock(),body['mode'])
            return dict(updated=True)
    if hcredit:
        require(desk==BANK and action in ('scan','preview','review','enter','countdown','cancel-countdown',
                'monitor','close','history','modify','cancel-entry','mtm','test','chart-history'),'Invalid HCredit action.')
        if action=='test':
            require(body.get('mode')=='TEST','Choose TEST.')
            from .hcredit import simulate
            return simulate(path,account,body,kite,master,config,cache,clock)
        if action in ('scan','preview','review') and not owned:
            body={k:body[k] for k in ('mode','expiry','symbols','settings','gap_settings','smart_grid','dynamic','selection','edge_archive','expectancy','expectancy_archive','expectancy_ai','ivx_reference','ivx_event') if k in body}
        if action in ('enter','countdown','cancel-countdown','close','modify','cancel-entry') or (action=='mtm' and body.get('id')):
            from .live import LiveJournal
            db=LiveJournal(path,account) if body.get('mode')=='LIVE' else Journal(path,account)
            row=db.get(db.owner,body['id'])
            require(row and row['preview'].get('hcredit') and not body.get('wing'),'Select an owned HCredit basket.')

            if action in ('mtm','close'):
                require(body.get('expiry')==row['preview']['expiry'],'Basket expiry changed. Refresh positions.')

        if action=='monitor':
            from .live import LiveJournal
            store=LiveJournal(path,account) if body.get('mode')=='LIVE' else Journal(path,account)
            if body.get('hc_status') is True:
                from .journal import mark
                snapshots=[]
                for item in store.active():
                    if item['preview'].get('hcredit'):
                        view=mark(item,{},clock())
                        view['protection'].update(degraded=True,warning='Broker monitoring unavailable. Verify Kite.')
                        if view['protection']['status']=='SERVER MONITOR ACTIVE':
                            view['protection']['status']='DEGRADED'
                        snapshots.append(view)
                return dict(active=snapshots)
            if 'hc_authorize' in body:
                from .hcredit_monitor import authorize
                request=body['hc_authorize']
                require(body.get('mode') in ('PAPER','LIVE') and isinstance(request,dict),'Choose PAPER or LIVE.')
                if body['mode']=='PAPER' or request.get('enabled') is False:
                    return dict(protection=authorize(store,request,clock(),body['mode']))
            if 'hc_auto' in body:
                raise ValueError('Reload HCredit and explicitly authorize server monitoring.')
            if not any(r['preview'].get('hcredit') for r in store.active()):
                from app_time import get_quote_age_seconds
                q=kite.quote([BANK.spot]).get(BANK.spot,{})
                age=get_quote_age_seconds(q,clock()) if q else None
                return dict(active=[],spot=q.get('last_price') if age is not None and -1<=age<=15 else None)
    if action=='income-settings' and desk==BANK:
        from .income import preferences as income_preferences
        require('test_run_id' not in body,'Invalid settings request.')
        return income_preferences(Journal(path,account,desk),body.get('save'))
    if action=='dry-run':
        from .dry_run import execute
        require(desk==BANK and body.get('mode')=='TEST','BANKNIFTY test mode required.')
        return execute(path,account,body,kite,master,config,cache,clock)
    require('test_run_id' not in body and not str(body.get('id','')).startswith('TEST-'),
            'Test runs cannot access trading actions.')
    if desk==BANK and action=='connectivity':
        from .quick import connectivity
        return connectivity(kite,master,body,clock)
    if action=='test-mtm':
        from .market import test_basket_marks
        return test_basket_marks(kite,master,body.get('symbols'),desk,clock)
    if action=='market-risk' and desk==BANK:
        from .market_risk import snapshot
        return snapshot(path,account,body,kite,master,config,cache,clock)
    if action=='holdings' and desk==PLUS and not nhc:
        from .status import holdings
        return holdings(kite,master,clock,nifty=True)
    if action=='holdings' and desk==BANK:
        # Independent of expiry selection, entry permission and option scan availability.
        from .status import holdings
        from .status import exposure
        from .live import LiveJournal
        result=holdings(kite,master,clock)
        try:
            result['exposure']=exposure(result['rows'],LiveJournal(path,account).active())
        except Exception:
            result['exposure']=[]
        return result
    if desk==BANK and action in ('review','enter'):
        from .alerts import entry_controls
        require(not entry_controls(path,account)['manual_paused'],'Manual BANKNIFTY entries are paused.')
    if action=='long-frames' and desk==PLUS:
        from .nifty_plus import long_frames
        token=kite.quote([desk.spot])[desk.spot]['instrument_token']
        return dict(frames=long_frames(kite,token,clock,cache))
    if action=='chart-history':
        from .chart import history as chart_history
        token=kite.quote([desk.spot])[desk.spot]['instrument_token']
        return chart_history(kite,token,clock(),body.get('months'),body.get('interval'),cache,{})
    if action=='movement':
        from .movement import calculate
        return calculate(Journal(path,account,desk),body,kite,master,clock)
    mode=body.get('mode','PAPER')
    require(mode=='PAPER' or mode=='LIVE' and permit is not None,'LIVE is locked.')
    research=(action in ('scan','preview') and owned is None and
              get_nse_market_session(clock())['status']=='MARKET_CLOSED')
    live=mode=='LIVE' and not research
    if (desk==BANK or nhc) and action in ('countdown','cancel-countdown'):
        from .live import LiveJournal
        store=(LiveJournal if live else Journal)(path,account,NHC if nhc else desk)
        row=store.owned(body['id']) if live else store.get(store.owner,body['id'])
        require(row['mode']==mode and row['state']=='REVIEW' and row['preview'].get('quick')
                and not row.get('basket_consent') and not row.get('withdrawn'),'Expired basket review.')
        if action=='cancel-countdown':
            row['withdrawn']=True
        else:
            require(not row.get('countdown') and body.get('ack') is True and
                    (not row['preview'].get('live_test_day') or body.get('test_ack') is True),'Confirm the displayed basket.')
            if live:
                require(permit(True)==row.get('binding'),'Kite identity changed.')
            row['countdown']=clock().isoformat()
        store.save(row)
        return dict(state='CANCELLED' if row.get('withdrawn') else 'COUNTDOWN')
    if live:
        from .live import Coordinator,verify_positions
        def reprice(row):
            c=row['preview']
            request=dict(mode='LIVE',symbols=c['symbols'],expiry=c['expiry'],policy=c['policy'])
            listing=master or cache('kite:instruments:NFO',lambda:kite.instruments('NFO'),300)
            return dispatch(path,account,'preview',request,kite,listing,config,cache,clock,
                            permit=permit,owned=row,desk=desk,hcredit=not nhc and bool(c.get('hcredit')),nhc=nhc)['selected']
        coord=Coordinator(path,account,kite,clock,permit,reprice,NHC if nhc else desk)
        if nhc and action in ('review','enter'):
            permit.background()
        if (hcredit or nhc) and action=='monitor' and 'hc_authorize' in body:
            from .hcredit_monitor import authorize
            return dict(protection=authorize(coord.repo,body['hc_authorize'],clock(),'LIVE',coord))
        if desk==BANK and action in ('pair-review','pair-submit','pair-status'):
            from .status import manual_pair
            return manual_pair(path,account,action,body,kite,master,clock,coord)
        if action=='history':
            return history(coord.repo,clock())
        if (desk==BANK or nhc) and action=='cancel-entry':
            from .wing import cancel_entries
            from .reprice import PENDING
            from trade_protected_execution import reconcile_basket
            row=coord.repo.owned(body['id'])
            require(body.get('ack') is True and row.get('binding')==coord.identity and row.get('approval_v6')
                    and row['state'] in PENDING and not row.get('amendment') and not row.get('exit_reason'),
                    'Review pending entry and confirm cancellation.')
            row=coord.repo.save(dict(row,entry_stop='Entry stopped by user · verify pending orders and remaining fills'))
            row=reconcile_basket(coord.repo,coord.repo.owner,row['id'],coord.broker)
            if row['state'] in PENDING:
                row=cancel_entries(coord,row,entry_only=True)
            return dict(state=row['state'])
        if action=='modify':
            from .reprice import modify
            return modify(coord,body['id'],body)
        if action=='enter':
            row=coord.submit(body['id'],body.get('ack'),body.get('auto_ack'),body.get('serial_ack'),body.get('test_ack'))
            from .journal import orders as order_status
            return dict(id=row['id'],state=row['state'],
                        status=dict(state=row['state'],orders=order_status(row),serial=bool(row.get('serial_consent'))))
        if action=='mtm':
            return dict(active=[coord.view(row) for row in coord.repo.active()
                                if not hcredit or row['preview'].get('hcredit') and
                                (not body.get('id') or row['id']==body['id'])])
        if action in ('monitor','close'):
            rows=coord.repo.active()
            if hcredit:
                rows=[r for r in rows if r['preview'].get('hcredit')]
            if action=='monitor' and body.get('exits_only'):
                from .hcredit_monitor import recovery_exit
                rows=[r for r in rows if recovery_exit(r)]
            if action=='close':
                require(body.get('ack') is True and body.get('wing') in (None,'PE','CE') and
                        any(r['id']==body['id'] for r in rows),'Confirm whole LIVE basket close.')
            output=[]
            for row in rows:
                try:
                    if action=='close' and body['id']!=row['id']:
                        output.append(coord.view(row))
                        continue
                    current=coord.advance(row['id'],action=='close',body.get('wing') if action=='close' else None,body.get('background_exit') is True,
                                          serial_id=body.get('serial_id') if action=='monitor' else None,
                                          hc_depth=hcredit and action=='close' and body.get('depth') is True,
                                          hc_close=body if (hcredit or nhc) and action=='close' else None,
                                          hc_tick=hc_tick)
                    output.append(coord.view(current))
                except Exception as exc:
                    import logging
                    from .journal import mark
                    logging.getLogger(__name__).warning('BANKNIFTY_RECOVERY basket=%s type=%s',row['id'],type(exc).__name__)
                    current=coord.repo.owned(row['id'])
                    item=mark(current,{},clock())
                    if item.get('protection',{}).get('enabled'):
                        state=item['protection']
                        state.update(degraded=True,warning='Check worker, broker order status and executable depth.')
                        if state['status']=='SERVER MONITOR ACTIVE':
                            state['status']='DEGRADED'
                    item['serial']=current['preview']['policy'].get('serial') is True
                    if hcredit and str(exc)=='Closing limits moved. Review updated prices.':
                        raise
                    item['reason']='Verify Kite orders and positions before continuing. No blind retries.'
                    output.append(item)
            return dict(active=output)
        require(action in ('preview','review','scan','advisor'),'Invalid LIVE action')
        if action=='review':
            permit(True)
    repo=Journal(path,account,NHC if nhc else desk)
    if action=='history':
        return history(repo,clock())
    if action=='mtm':
        from .journal import mark
        from .market import quotes
        rows=repo.active()
        if hcredit:
            rows=[r for r in rows if r['preview'].get('hcredit') and
                  (not body.get('id') or r['id']==body['id'])]
        book=quotes(kite,[desk.spot]+['NFO:'+l['payload']['tradingsymbol'] for r in rows for l in r['legs']])
        return dict(active=[mark(row,book,clock()) for row in rows])
    if action in ('monitor','close'):
        if action=='close':
            require(body.get('ack') is True and body.get('id'),'Confirm close of the entire PAPER basket.')
        return dict(active=monitor(repo,kite,clock,body.get('id') if action=='close' else None,body.get('wing'),
                                   hc_tick=hc_tick))
    require(action in ('scan','preview','review','enter','advisor'),'Unknown BANKNIFTY action')
    expiry=body.get('expiry')
    symbols=body.get('symbols')
    policy=policy_from(body)
    if action=='enter':
        require(body.get('ack') is True,'Approve the displayed PAPER basket.')
        original=repo.get(repo.owner,body['id'])['preview']
        expiry,symbols,policy=original['expiry'],original['symbols'],original['policy']
    if nhc:
        params=owned['preview']['policy']['nhc'] if owned else policy['nhc'] if action=='enter' else nh.settings(body.get('settings',{}))
        profile=nh.risk_settings(repo)
        if owned or action=='enter':
            original_policy=owned['preview']['policy'] if owned else policy
            require(original_policy.get('nhc_revision',0)==profile['revision'],
                    'Risk settings changed after review. Reconcile any fills and review again.')
            require(original_policy.get('plus_revision',profile['plus_revision'])==profile['plus_revision'],
                    'NIFTY+ limits changed after review. Reconcile any fills and review again.')
        elif profile['values']:
            require(all(body.get('settings',{}).get(k,v)==v for k,v in profile['values'].items()),
                    'Unsaved or changed risk settings. Save or reload before scanning.')
        if owned and params.get('method')=='Condor':
            # Continue reconciliation of a legacy basket using its original legs.
            params=dict(params,method='AUTO')
        params=nh.settings({**params,**profile['values']})
        choices,expiry=nh.expiries(master,clock().date(),params)
        # NHC stores its own preferences but cannot relax the account's saved NIFTY risk limits.
        plus_settings=preferences(Journal(path,account,PLUS))
        require(plus_settings['revision']==profile['plus_revision'],'NIFTY+ settings changed. Refresh baskets.')
        limits=plus_settings['settings'].get('risk',{})
        source='NIFTY+ account' if limits else 'NIFTY defaults'
        if profile['revision'] and not limits:
            # No separate NIFTY+ policy was saved. Only persisted NHC consent can
            # replace the 10k fallback. A wing or stage may lose more than the
            # final basket, subject to its own limit and the shared 25k ceiling.
            source='Saved NIFTY-HCredit'
            cap=min(25000,max(params[k] for k in ('loss','stage','pe','ce')))
            limits=dict(per_lot=cap,pe=min(25000,params['pe']*params['lots']),
                        ce=min(25000,params['ce']*params['lots']),basket=25000)
        policy=dict(nhc=params,plus_revision=profile['plus_revision'],nhc_revision=profile['revision'],nhc_source=source,risk=limits,lots=params['lots'],holding='POSITIONAL',auto=False,
                    basis='PCT_MAX_NET',value=params['target'])
    saved=preferences(repo)
    dynamic=None
    if hcredit and action in ('review','enter') and not owned:
        dynamic=policy.get('hc_dynamic') if action=='enter' else body.get('selection')
        if dynamic is not None:
            require(not live and body.get('mode')=='PAPER' and isinstance(dynamic,dict)
                    and dynamic.get('day')==clock().date().isoformat(),'Dynamic review requires today’s PAPER scan.')
    hc=None
    if hcredit or policy.get('hcredit'):
        from .hcredit import settings,expiries,SAFE_CONDOR
        stored=owned['preview'] if owned else original if action=='enter' else None
        hc=settings(dynamic['settings'] if dynamic is not None and stored else
                    stored['hcredit'] if stored else body.get('settings',{}))
        if stored and hc['method']==SAFE_CONDOR and stored.get('strategy_type','').startswith('Equilibrium Iron Condor'):
            # Never reinterpret a pre-upgrade approval as a percentage basket.
            require(owned and owned['state']!='REVIEW','Strategy replaced. Refresh and review SAFE strikes.')
            hc=dict(hc,_legacy=True)
        options=expiries(master,clock().date(),hc)
        if not expiry and action=='scan' and isinstance(body.get('dynamic'),dict) and body['dynamic'].get('holding')=='POSITIONAL':
            options.sort(key=lambda e:not 21<=e['days']<=35)
        expiry=expiry or options[0]['expiry']
        require(any(e['expiry']==expiry for e in options),'Select a subsequent listed monthly expiry.')
        policy=stored['policy'] if stored else dict(hcredit=hc,lots=hc['lots'],holding='POSITIONAL',
            basis='PCT_MAX_NET',value=hc['target'],auto=False,revision=saved['revision'],
            risk=saved['settings'].get('risk',{}))
        if dynamic is not None:
            policy=dict(policy,serial=False)
        if hc['smart']:
            from .strategy_action_recommendation_service import settings as risk_settings
            policy=dict(policy,serial=True,gap_settings=risk_settings(
                policy.get('gap_settings') if stored else body.get('gap_settings')))
    if saved['revision'] and not owned and policy.get('revision')!=saved['revision']:
        raise ValueError('Strategy settings changed. Reload BANKNIFTY and review again.')
    if owned and owned['state']=='REVIEW':
        require(policy.get('revision',0)==saved['revision'],'Configuration changed. Review again.')
    risk=validate(policy.get('risk',saved['settings'].get('risk',{})),desk)
    if saved['revision'] and not owned and action in ('review','enter'):
        prior=validate(saved['settings']['risk'],desk)
        if 'optimizer' in risk and 'optimizer' not in prior:
            prior=validate(dict(prior,optimizer='BALANCED'),desk)
        require(risk==prior,'Save revised strategy settings before order review.')
    if 'risk' in policy or saved['revision'] and not owned or policy.get('positional'):
        policy['risk']=risk
    income_search=desk==BANK and action=='scan' and body.get('best_fit') is True
    if income_search:
        from .income import preferences as income_preferences
        income_settings=income_preferences(repo)['settings']
        require(policy.get('positional') is True and not policy.get('serial'),'Best-Fit uses hedge-first entry.')
        body=dict(body,history_settings=dict(years=income_settings['years'],sessions=income_settings['horizon'],percentile=90))
    if 'income_id' in policy:
        require(desk==BANK and policy.get('positional') is True and not policy.get('serial')
                and isinstance(policy['income_id'],str) and action in ('preview','review','enter'),'Invalid research reference.')
    positional=policy.get('positional') is True
    if policy.get('serial') is True:
        require(desk==BANK and (positional or hc and hc['smart']),'Optimized entry requires a BANKNIFTY positional condor')
    premium_search=positional and bank_auto_width(desk,risk)
    if positional:
        from .condor import sessions, annotate, score, BANDS
        require(risk.get('optimizer') and (desk==PLUS or policy.get('holding')=='POSITIONAL'),'Select condor preferences')
        policy['configured']=True
    else:
        policy.pop('positional',None)
    from . import snapshots
    if body.get('restore') and action in ('preview','scan') and expiry and master:
        from .market import universe
        dates=universe(master,clock().date(),desk=desk)[0]
        if expiry not in dates:
            return dict(expired=expiry,dates=dates)
    desk_view=desk==BANK and action=='scan' and body.get('desk_view') is True
    if desk_view:
        from .market_risk import participation, desk_signal
        bank_weights=participation(kite,get_nse_market_session(clock()),clock,cache)
    history_data=None
    if positional and action=='scan':
        from .market import universe
        from .movement import calculate
        if desk==BANK and not expiry and master:
            today=clock().date()
            dates,default,*_=universe(master,today,desk=desk)
            expiry=next((e for e in sorted(dates) if (sessions(today,e,True) or 0)>20),default)
        try:
            history_data=calculate(repo,dict(body.get('history_settings',{}),expiry=expiry),kite,master,clock)
        except Exception:
            history_data=None
    try:
        options_market={}
        if hc and (action=='scan' or dynamic):
            options_market['week_chart']=True
        if hc and hc.get('cmp') and not research and (action=='scan' or hc['method']==SAFE_CONDOR):
            options_market['refresh_safe']=True
            if live and hc.get('deep_buy') and hc['method']==SAFE_CONDOR and not hc.get('smart'):
                options_market['deep_buy']=True
        m,positions,orders,book=market(kite,master,expiry,cache,clock,desk,config.get('nifty_weights'),
                                       include_long=action=='scan',**options_market)
        if research:
            require(m['session']['status']=='MARKET_CLOSED','Session changed. Refresh the basket.')
            prepare_research(m)
            require(any(r.get('mark') for r in m['chain'].values()),'No last-session prices.')
    except Exception:
        if not research:
            raise
        now=clock()
        m=snapshots.restore(repo,get_nse_market_session(now),now.date(),expiry)
        positions,orders,book=[],[],{}
        prepare_research(m)
    now=clock()
    from .chart import trading_analysis, highlight
    if action in ('scan','preview'):
        if not nhc:
            m['intelligence']=trading_analysis(m,now)
    snapshot=dict(m) if action=='scan' and not m.get('cached') and (research or m['quality']=='LIVE') else None
    saved_margins=m.pop('basket_estimates',{})
    def save_scan(rows):
        if snapshot:
            snapshot['basket_estimates']={c['id']:c['margin'] for c in rows if c['margin']}
            snapshots.store(repo,snapshot,m['session']['last_trading_date'] if research else now.date().isoformat())
    def research_margin(c):
        if m.get('cached'):
            c['margin']=saved_margins.get(c['id'])
            if c['margin']:
                c['saved_margin']=m['asof']
        else:
            c['margin']=indicative_margin(kite,c)
        c['target']=target_amount(policy,c['credit'],c['margin'],c['costs'])
    active=repo.active()
    if nhc and not research:
        from nifty3.capital import finite
        m.update(quick=True,max_drop=0,partial_cap=25000,entry_seconds=75,hedge_seconds=60)
    if desk==BANK and not research and (hc or policy.get('serial') is not True) and (
            hc or income_search or (owned and owned['preview'].get('quick')) or
            (not owned and (action in ('review','enter') or action=='preview' and body.get('quick') is True))):
        import os
        from nifty3.capital import finite
        deterioration=finite(os.getenv('BN_MAX_CREDIT_DROP_INR','0'))
        from .hcredit_limits import HC_EXECUTION_MAX
        # Explicit server restrictions continue to apply on every desk.
        partial=finite(os.getenv('BN_PARTIAL_RISK_INR',str(HC_EXECUTION_MAX) if hc else '25000'))
        require(deterioration is not None and deterioration>=0 and partial and partial>0,'Invalid BANKNIFTY execution limits')
        m.update(quick=True,max_drop=deterioration,partial_cap=partial,entry_seconds=max(1,min(90,int(os.getenv('BN_ENTRY_SECONDS','75')))),
                 hedge_seconds=max(1,min(90,int(os.getenv('BN_HEDGE_SECONDS','60')))))
    if live:
        if owned:
            if owned.get('amending'):
                from .reprice import other_orders
                orders=other_orders(owned,orders)
            verify_positions(owned,positions,orders)
            # Only the reconciled server ledger can supply a completed fill.
            m['confirmed_prices']={
                leg['payload']['tradingsymbol']:leg['average'] for leg in owned['legs']
                if leg['status']=='COMPLETE' and leg['filled']==leg['payload']['quantity']
                and leg.get('trades') and leg['average']>0}
            symbols_owned={leg['payload']['tradingsymbol'] for leg in owned['legs']}
            positions=[p for p in positions if p['tradingsymbol'] not in symbols_owned]
        active=[r for r in coord.repo.active() if not owned or r['id']!=owned['id']]
    ledger=RiskLedger(path)
    ledger.ensure_schema()
    test_day=permit.test_day(desk) if live else None
    if nhc and test_day:
        raise ValueError('Disable NIFTY+ LIVE TEST before NIFTY-HCredit LIVE entry.')
    separate=bool(desk==BANK and test_day and permit.separate_positions()
                  and (not owned or owned['preview'].get('separate_positions') is True))
    m['separate_positions']=separate
    m.update(portfolio(master,positions,orders,book,now,account,ledger.position_allocations(account,'LIVE'),
                       config,0 if live and desk==PLUS else sum(r['preview']['loss'] for r in active),desk.symbol,
                       separate=separate))
    if desk==PLUS and action in ('scan','preview') and not owned and not m.get('cached') and not m.get('account_missing'):
        from .status import exposure
        from .live import LiveJournal
        try:
            m['reconciliation']=exposure(m['positions'],LiveJournal(path,account,PLUS).active())
        except Exception:
            m['reconciliation']=None
    if hc:
        from .hcredit import attach_future
        attach_future(m,master,book,clock(),hourly=hc['hourly'])
        m['hcredit']=True
        if stored:
            # Existing approvals must never gain new headroom after an upgrade.
            m['hc_approved_caps']={'stage':stored['stage_cap'],**{
                side.lower():wing['limit'] for side,wing in stored['budget']['sides'].items()}}
        if hc['smart'] and not live:
            m['entry_seconds']=hc['timeout']
    if not nhc and not hc and action in ('scan','preview','review') and not owned:
        from .weekend import snapshot as weekend_snapshot
        try:
            requested=set(symbols) if action=='review' and isinstance(symbols,list) else set(m['chain'])
            requested.update(p['symbol'] for p in m['positions'])
            requested.update(l['payload']['tradingsymbol'] for r in active for l in r['legs'])
            m['weekend']=weekend_snapshot(m,master,book,now,requested)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning('Weekend analytics unavailable: %s',type(exc).__name__)
            m['weekend']=None
    if m.get('account_missing'):
        m.update(risk=None,remaining=None)
        m['blocks'].append('Account exposure unavailable')
    m['live_count']=len(active) if live else sum(
        r.get('origin')==desk.origin and r['mode']=='LIVE' and r['state'] not in ('REVIEW','CLOSED')
        for r in repo.recent_baskets(account))
    m.update(live_entry=live,fees=max(1,config['estimated_execution_costs_inr']),spread_limit=config['max_bid_ask_spread_pct'],
             margin=None,funds=None,monthly='UNVERIFIED',account=account)
    m['stress']=stresses(m,master,positions,book,now) if not active and m['quality']=='LIVE' else None
    if active:
        m['blocks'].append('Manage the existing basket before opening another')
    if not config['enabled']:
        m['blocks'].append('Index entries disabled')
    monthly=None
    with repo.connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='monthly_risk_ledger'").fetchone():
            monthly=db.execute('SELECT * FROM monthly_risk_ledger WHERE account_id=? AND month_key=?',
                               (account,month_key(now.date()))).fetchone()
            if monthly:
                m['monthly']=monthly['risk_state']
                if hc:
                    m['hc_monthly_left']=monthly['remaining_loss_budget']
                if monthly['hard_locked'] or monthly['remaining_loss_budget']<=0:
                    m['blocks'].append('Monthly risk lock')
                if m['remaining'] is not None:
                    m['remaining']=min(m['remaining'],monthly['remaining_loss_budget'])
    if live and m['monthly'] not in ('GREEN','AMBER'):
        m['blocks'].append('Current monthly risk approval required')
    try:
        funds={} if m.get('cached') else kite.margins()['equity']
        if funds.get('enabled') is True:
            m.update(margin=funds['net'],funds=funds['available']['live_balance'])
            if m.get('quick'):
                m['collateral']=finite(funds['available'].get('collateral'))
                m['debits']=finite((funds.get('utilised') or {}).get('debits'))
                cash=finite(funds['available'].get('cash'))
                if cash is not None and finite(m['funds']) is not None:
                    m['cash']=min(cash,m['funds'])
    except Exception:
        m['blocks'].append('Kite funds unavailable')
    m['watch_suggestion']=directional_side(m['regime']) if research or m['quality']=='LIVE' else None
    model=distribution(m)
    if positional:
        m['condor_sessions']=sessions(clock().date(),m['expiry'],desk==BANK)
        if history_data and history_data['end']==m['session']['last_trading_date'] and history_data['expiry']==m['expiry']:
            m['condor_history']=history_data
    if owned:
        test_day=None
    if test_day and coord.repo.test_used(test_day):
        m['blocks'].append(desk.title+' LIVE TEST already attempted today. Reconcile in '+('P&L' if desk==BANK else 'Positions')+'.')
    if hc:
        from . import hcredit_ivx
        ivx=hcredit_ivx.assess(repo,m,clock(),hc['lots'],body.get('ivx_reference'))
        flag=body.get('ivx_event') if action=='scan' and not owned else None
        event=hcredit_ivx.event_veto(repo,clock().date().isoformat(),flag)
        if event or (isinstance(body.get('dynamic'),dict) and body['dynamic'].get('event')=='MAJOR'):
            m['blocks'].append('Major RBI or macro event flagged')
        if m['regime']=='VOLATILITY_EXPANSION':
            m['blocks'].append('Volatility expansion · fresh entry blocked')
        block=hcredit_ivx.veto(ivx,automated=bool(live and policy.get('auto')))
        if block and not research:
            m['blocks'].append(block)
    margin_source=kite
    if hc and action=='scan' and body.get('dynamic') is not None:
        from .hcredit_dynamic import MarginSnapshot
        margin_source=MarginSnapshot(kite)
    def price(c):
        if separate:
            c.update(separate_positions=True,separate_reserve=m['separate_reserve'])
        if test_day:
            from .live import test_shape, TEST_LIMIT
            c['live_test_day']=test_day
            if not test_shape(c):
                c['blocks'].append(TEST_LIMIT)
        if desk==BANK and not positional and c['side']=='BOTH':
            from .condor import entry_window, sessions
            if 'condor_sessions' not in m:
                m['condor_sessions']=sessions(now.date(),m['expiry'],True)
            c['entry_sessions']=m['condor_sessions']
            if hc:
                if not c['entry_sessions']:
                    c['blocks'].append('Trading calendar unverified through expiry')
                if c['stage_loss']>c['stage_cap']:
                    c['blocks'].append('Intermediate exposure exceeds the basket risk limit')
            else:
                entry_window(c,c['entry_sessions'])
            if research:
                target=target_amount(policy,c['credit'],None,c['costs'])
                if target is not None and (target<=0 or target>c['profit']):
                    c['blocks'].append('TARGET NOT FEASIBLE · income above maximum profit')
        if positional:
            require(c['side']=='BOTH' and len(c['legs'])==4,'Select both protected spreads')
            if 'condor' not in c:
                annotate(c,m)

        if policy.get('configured'):
            delta_mode=risk.get('selection')=='DELTA'
            if delta_mode:
                from .strategy import delta_ok
                bounds=risk
                if positional and desk==PLUS:
                    from .condor import delta_band
                    low,high=delta_band(risk,risk['optimizer'])
                    bounds=dict(risk,delta_min=low,delta_max=high)
                if any(not delta_ok(bounds,l) for l in c['legs'] if l['transaction_type']=='SELL'):
                    c['blocks'].append('Short delta no longer in range. Review again.')
            for kind,wing in c['budget']['sides'].items():
                gap=risk.get(kind.lower()+'_gap') or risk['gap']
                otm=risk.get(kind.lower()+'_otm') or risk['otm']
                fixed=not (positional and (premium_search or desk==PLUS and risk.get('width_mode')=='AUTO')
                           and not risk.get(kind.lower()+'_gap'))
                if premium_search and wing['width'] not in desk.gaps:
                    c['blocks'].append('Invalid BANKNIFTY hedge width.')
                check_otm=not delta_mode and risk.get('selection')!='PERCENTILE'
                if (fixed and wing['width']!=gap) or (check_otm and wing['otm']+1e-8<otm):
                    c['blocks'].append('Configured gap or minimum OTM no longer matches. Preview strikes again.')
        add_pop(c,model if all(l.get('iv') and l.get('age') is not None and -1<=l['age']<=15 for l in c['legs']) else None)
        c['regime']=m['regime']
        if research:
            c.update(eligible=False,risk_lots=None,target=target_amount(policy,c['credit'],None,c['costs']))
            if desk==PLUS and (not c['target'] or not 0<c['target']<=c['profit']) and not any('TARGET NOT FEASIBLE' in b for b in c['blocks']):
                c['blocks'].append('TARGET NOT FEASIBLE · check maximum net profit after costs')
            return c
        c['stress']=stress_candidate(m,c)
        checked=check_fresh(margin_check(margin_source,m,c),clock())
        if m.get('quick'):
            try:
                at=clock()
                # BNF standard CMP uses only executable depth. A dormant last
                # trade can predate a valid book. Depth, spread, spot and account
                # checks still apply. Fixed LTP and other desks retain trade age.
                plan=c['policy'].get('hcredit') or {}
                depth_cmp=desk==BANK and hc and plan.get('cmp') and not plan.get('smart')
                stamp='asof' if depth_cmp else 'last_trade'
                require(-1<=(at-timestamp(m['spot_time'])).total_seconds()<=15 and
                        all(entry_quote_current(c,l,at,15,stamp) for l in c['legs']),
                        'Expired quote')
            except (ValueError,KeyError,TypeError):
                checked['blocks'].append('Stale BANKNIFTY spot or option depth. Refresh prices.' if depth_cmp
                                         else 'Stale spot or option LTP. Refresh prices.')
                checked['quick']['checks'].update(otm='UNAVAILABLE',profit='UNAVAILABLE')
                checked['eligible']=False
        if (clock()-timestamp(m['asof'])).total_seconds()>15:
            checked['blocks'].append('Market snapshot expired')
            checked.update(eligible=False,pop=None,pop_source=None)
        return checked
    def lot_options(c):
        if m.get('quick') or not body.get('check_lots') or owned or research or action not in ('preview','scan'):
            return
        allowed=[]
        for count in range(1,5):
            try:
                sample=c if count==c['lots'] else evaluate(m,c['symbols'],dict(policy,lots=count))
                if positional and sample is not c:
                    annotate(sample,m)
                if sample['blocks']:
                    continue
                if sample is not c:
                    margin_check(kite,m,sample)
                if sample['eligible']:
                    allowed.append(count)
            except ValueError:
                continue
        check_fresh(c,clock())
        c['allowed_lots']=allowed if (clock()-timestamp(m['asof'])).total_seconds()<=15 else []
    if nhc:
        # Remaining capacity is derived. A desk preference can only reduce
        # the shared account ceiling, never add back reservations or losses.
        ceiling=min(profile['portfolio'],m['cap'])
        m['nhc_capacity']=dict(desk=profile['portfolio'],account=m['cap'],used=m['risk'],
                              monthly=monthly['remaining_loss_budget'] if monthly else None)
        if m['remaining'] is not None and m['risk'] is not None:
            m['remaining']=min(m['remaining'],max(0,ceiling-m['risk']))
        else:
            m['remaining']=None
        listed=[l for l in master if l.get('name')=='NIFTY' and l.get('instrument_type')=='FUT'
                and l.get('exchange')=='NFO' and str(l.get('expiry'))[:10]==m['expiry']]
        if len(listed)==1:
            m['expiry_future']=book.get('NFO:'+listed[0]['tradingsymbol'],{}).get('last_price')
        from .strategy_action_recommendation_service import assess
        info=assess(m,None,params,{'years':1},kite,book,cache,clock(),[],spot_key=PLUS.spot) if action=='scan' else {}
        answer=nh.process(repo,action,body,m,choices,policy,price,research_margin,clock,info,owned,coord if live else None)
        if action=='scan' and active:
            from .strategy_action_recommendation_service import active_assessment
            move=m['spot']*answer['p90']/100 if answer['p90'] else None
            answer['open_risk']={row['id']:active_assessment(row,book,m,clock(),move,2) for row in active}
        return answer
    if hc:
        from .hcredit import discover,PremiumBalanceStrikeEngine,qualify
        if action=='scan':
            if body.get('expectancy') is not None:
                from .hcredit_expectancy import compare, ai_review
                from .strategy_action_recommendation_service import assess
                try:
                    info=assess(m,None,hc,body.get('gap_settings'),kite,book,cache,clock(),active)
                except (ValueError,TypeError,KeyError,ArithmeticError):
                    info=None
                comparison,_=compare(repo,m,info,hc,policy,price,body['expectancy'],body.get('dynamic',{}),
                                     clock,mode,body.get('expectancy_archive'))
                if body.get('expectancy_ai') is True:
                    comparison['commentary']=ai_review(comparison,advisor,clock)
                return dict(expectancy=comparison)
            report=discover(m,hc,policy,price,book,master,options,margin_source)
            report['ivx']=ivx
            try:
                from .strategy_action_recommendation_service import assess
                report['intelligence']=assess(m,report,hc,body.get('gap_settings'),kite,book,cache,clock(),active)
            except Exception as exc:
                # Advisory data must never disable the normal desk or position exits.
                import logging
                logging.getLogger(__name__).warning('HCREDIT_RESEARCH_UNAVAILABLE type=%s',type(exc).__name__)
                report['intelligence']=None
            if hc['smart']:
                from .hcredit_optimizer import check_market
                choice=report['candidates'][hc['method']]
                if choice.get('eligible'):
                    choice['blocks'].extend(check_market(choice,m,report['intelligence']))
                    choice['eligible']=not choice['blocks']
            for candidate in report['candidates']:
                hcredit_ivx.approval(ivx,candidate)
            if body.get('smart_grid') is not None:
                from .hcredit_optimizer import grid
                report['optimizer']=grid(m,hc,policy,price,report['intelligence'],body['smart_grid'],clock)
            if body.get('dynamic') is not None:
                from .hcredit_dynamic import evaluate_desk
                from .hcredit_history import archive_cache
                try:
                    archive=body.get('edge_archive')
                    require(archive is None or mode=='PAPER','Load archive in PAPER only')
                    evidence=archive_cache(repo,archive,clock(),hc)
                    report['dynamic'],_=evaluate_desk(m,report['intelligence'],hc,policy,price,
                        body['dynamic'],clock,evidence['scores'])
                    report['dynamic']['history']=evidence['summary']
                    if archive is not None:
                        report['dynamic']['validation']=evidence['scores']
                except Exception as exc:
                    import logging
                    logging.getLogger(__name__).warning('HC_DYNAMIC_UNAVAILABLE type=%s',type(exc).__name__)
                    report['dynamic']=dict(regime='UNCERTAIN',action='NO_TRADE',rows=[],top=[],selected=None,
                        reasons=[str(exc) if isinstance(exc,ValueError) else 'Incomplete market or archive evidence'])
            return report
        if dynamic is not None:
            from .hcredit_dynamic import evaluate_desk
            from .hcredit_history import archive_cache
            from .strategy_action_recommendation_service import assess
            require(dynamic.get('symbols')==symbols and dynamic.get('lots') in range(1,hc['lots']+1),
                    'Refresh the recommended basket.')
            info=assess(m,None,hc,dynamic['gap'],kite,book,cache,clock(),[])
            if 'expectancy' in dynamic:
                from .hcredit_expectancy import compare
                require(isinstance(dynamic['expectancy'],dict) and dynamic['expectancy'].get('lots',1)==dynamic['lots'],'Recheck comparison lots.')
                result,c=compare(repo,m,info,hc,policy,price,dynamic['expectancy'],dynamic['options'],
                                 clock,mode,selected=dynamic)
            else:
                result,c=evaluate_desk(m,info,hc,policy,price,dynamic['options'],clock,
                                       archive_cache(repo,None,clock(),hc)['scores'],dynamic)
            require(c and c['eligible'],'Dynamic selection blocked. Refresh strategy and review.')
            if action=='review':
                return dict(selected=c,review=repo.review(c))
            row=start(repo,body['id'],c,clock(),body.get('serial_ack'))
            return dict(id=row['id'],state=row['state'])
        require(symbols==PremiumBalanceStrikeEngine(m,hc).legs(hc),'Strike discovery changed. Refresh and review.')
    if income_search:
        from .income import compare
        report=compare(repo,m,policy,income_settings,price,m.get('condor_history'),clock)
        return dict(market=m,income=report)
    if action in ('preview','review','enter'):
        if action=='preview' and body.get('derive'):
            policy['configured']=True
            side=body.get('side')
            groups,notes=configured(m,policy,side)
            if not groups[side]:
                return dict(market=m,selected=None,decision='NO_TRADE',issue='NO TRADE · '+(' · '.join(notes) or 'No listed combination.'))
            c=price(groups[side][0])
        elif action=='preview' and 'watch_version' in body:
            from .movement import watch_basket
            c=price(watch_basket(repo,body['watch_version'],m,policy,body.get('watch_side','BOTH')))
        else:
            require(isinstance(symbols,list),'Select contracts first.')
            c=price(evaluate(m,symbols,policy))
        if hc:
            qualify(c,m,hc)
            if hc['smart'] and c['eligible']:
                from .hcredit_optimizer import check_market
                from .strategy_action_recommendation_service import assess
                info=assess(m,None,hc,policy['gap_settings'],kite,book,cache,clock(),[])
                c['blocks'].extend(check_market(c,m,info))
                c['eligible']=not c['blocks']
            if action=='review':
                from .hcredit import curves
                c['curves']=curves(c,m)
            if live and not research:
                # HCredit asks for current limits. Do not submit a snapshot that aged
                # during staged funding calls, even within the desk's 15-second TTL.
                at=clock()
                if c.get('future_fly') and not -1<=(at-timestamp(c['future_fly']['at'])).total_seconds()<=5:
                    c['eligible']=False
                    c['blocks'].append('Refresh same-expiry futures quote before entry.')
                if any(not entry_quote_current(c,l,at,5) for l in c['legs']):
                    c['eligible']=False
                    c['blocks'].append('Depth older than five seconds. Refresh before entry.')
        if research:
            research_margin(c)
        if hc:
            hcredit_ivx.approval(ivx,c)
        if 'income_id' in policy:
            from .income import attach
            attach(repo,c,m)
        if action=='enter':
            row=start(repo,body['id'],c,clock(),body.get('serial_ack'))
            return dict(id=row['id'],state=row['state'])
        lot_options(c)
        review=(coord.review(c) if live else repo.review(c)) if action=='review' and c['eligible'] else None
        if hc:
            return dict(selected=c,review=review,ivx=ivx)
        return dict(selected=c,review=review,market=m)
    policy.pop('manual_trend',None)
    selection=body.get('side') if body.get('find') is True else None
    spreads_only=body.get('spreads_only') is True and bool(selection)
    if positional:
        selection='BOTH'
        spreads_only=False
    if selection:
        policy['configured']=True
        candidates,m['selection_notes']=configured(m,policy,'BOTH' if spreads_only or body.get('compare') is True else selection,
                                                  search=True,spreads_only=spreads_only,stream_premium=premium_search)
    else:
        candidates=rank(m,policy)
    if action=='scan' and desk==BANK and positional and body.get('premium_comparisons') is True:
        from .condor import premium_comparisons
        m['premium_comparisons']=premium_comparisons(m,policy)
    def preference(c):
        return (round(c['profit'], 2), c['rank'], -c['stage_loss']) if premium_search else (c['rank'],)

    for side,group in candidates.items():
        checked=[]
        compare_bank = desk==BANK and not research and not positional and side=='BOTH' and bool(selection)
        for c in group:
            price(c)
            if compare_bank:
                checked.append(c)
                if c['eligible'] or not c.get('margin') or 'Market snapshot expired' in c['blocks']:
                    break
            if positional:
                if research:
                    research_margin(c)
                c['rank']=score(c,risk['optimizer'])
                c['profiles']={name:round(score(c,name),3) for name in BANDS}
                if desk==PLUS:
                    from .condor import components
                    c['components']=components(c,risk['optimizer'])
                    c['score']=round(c['rank'],2)
            if premium_search:
                checked.append(c)
                # Highest net first. Stop at the first verified match, or when
                # the snapshot or broker margin service can no longer be used.
                if research or c['eligible'] or not c['margin'] or 'Market snapshot expired' in c['blocks']:
                    break
        if compare_bank:
            group=candidates[side]=checked
        if premium_search:
            group=candidates[side]=checked[-3:]
        if research and spreads_only:
            group.sort(key=lambda c:ranking_key(m,c))
        else:
            group.sort(key=lambda c:(c['eligible'], preference(c)),reverse=True)
    all_candidates=[c for group in candidates.values() for c in group]
    relevant=candidates[selection] if selection and not body.get('initial') and not spreads_only else all_candidates
    if positional:
        if desk==PLUS and m['regime'] in ('STRONG_BULL','STRONG_BEAR'):
            direction=directional_side(m['regime'])
            spread_policy=dict(policy,positional=False)
            pairs,_=configured(m,spread_policy,direction,search=True)
            if pairs[direction]:
                alternative=pairs[direction][0]
                m['directional_comparison']=dict(side=direction,profit=alternative['profit'],loss=alternative['loss'],
                    symbols=alternative['symbols'],blocks=alternative['blocks'])
            m['selection_notes'].append('Compare '+('bull put spread' if m['regime']=='STRONG_BULL' else 'bear call spread')+' in the classic scanner')
        if not m.get('condor_history'):
            m['selection_notes'].append('Historical alignment unavailable')
        if m['condor_sessions'] is not None:
            m['selection_notes'].append(str(m['condor_sessions'])+' trading sessions to expiry')
        if m['condor_sessions'] is None:
            m['selection_notes'].append('Unverified session calendar · research only')
        if research and not premium_search:
            candidates['BOTH'].sort(key=lambda c:ranking_key(m,c))
    if desk==PLUS and action=='scan':
        from .edge import assess
        weights=m.get('weights') or {}
        breadth=dict(up=weights.get('positive'),down=weights.get('negative')) if weights.get('count')==50 else {}
        advisory=dict(m,desk_signal=dict(decision=m.get('intelligence'),breadth=breadth))
        for c in all_candidates:
            c['edge']=assess(c,advisory,config)
    if desk_view:
        pick=max((c for c in relevant if c['eligible']),key=preference,default=None)
        try:
            m['desk_signal']=desk_signal(m,bank_weights,clock(),config,pick)
        except Exception:
            m['desk_signal']=None
        from .edge import assess
        for c in all_candidates:
            try:
                c['edge']=assess(c,m,config)
            except (ArithmeticError,KeyError,ValueError,TypeError):
                c['edge']=None
    if research:
        eligible=[c for c in relevant if (not positional or (m['condor_sessions'] or 0)>(0 if desk==PLUS else 20))
                  and (not positional or desk!=PLUS or (c['aligned'] and c['profit']>=risk['min_credit']))
                  and not c['budget']['blocks'] and not any('TARGET NOT FEASIBLE' in b for b in c['blocks'])
                  and (0<c['target']<=c['profit'] if positional and desk==PLUS and c['target'] is not None else not c['target'] or c['target']<=c['profit']) and c['stage_loss']<=c['stage_cap'] and 20<=m['dte']<=45]
        best=(max(eligible,key=preference,default=None) if premium_search else
              min(eligible,key=lambda c:ranking_key(m,c),default=None))
        comparison=best or max(relevant,key=lambda c:c['rank'],default=None)
        # Estimate each displayed spread independently, including weekend snapshots.
        displayed=[group[0] for group in candidates.values() if group]
        if comparison and comparison not in displayed:
            displayed.append(comparison)
        if not positional:
            for row in displayed:
                research_margin(row)
        if displayed:
            save_scan(all_candidates)
        return dict(market=m,ranked=candidates,decision='RESEARCH · '+best['strategy_type'] if best else ('NO TRADE · research only' if positional else 'NO RESEARCH PICK'),
                    best=best['id'] if best else None)
    if all_candidates:
        save_scan(all_candidates)
    for candidate in all_candidates:
        check_fresh(candidate,clock())
    best=max((c for c in relevant if c['eligible']),key=preference,default=None)
    display=best or max(relevant,key=lambda c:c['rank'],default=None)
    if display:
        lot_options(display)
        if not display['eligible']:
            best=None
    decision=best['strategy_type'] if best else 'NO_TRADE'
    facts={k:m[k] for k in ('asof','regime','quality','spot','breadth','expiry','iv','daily','move','risk','remaining','blocks','positions','monthly')}
    facts.update(underlying=desk.symbol,decision=decision,version='NP-1' if desk==PLUS else 'BN-1',event_calendar='UNVERIFIED',
                 indicators={k:v['values'] for k,v in m['frames'].items()},
                 candidates=[{k:c[k] for k in ('id','strategy_type','profit','loss','score','blocks','eligible','margin','target')} for c in all_candidates])
    (coord.repo if live else repo).audit('SCAN',facts)
    if action=='advisor':
        from .research import advise
        answer=advise(facts,advisor,clock)
        repo.audit('ADVISORY',answer)
        return answer
    return dict(market=m,ranked=candidates,decision=decision,best=best['id'] if best else None,
                highlight=highlight(m,candidates,clock()))

