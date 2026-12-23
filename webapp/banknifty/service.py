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
    return {k:raw[k] for k in ('holding','auto','basis','value','capital','stop','lots','manual_trend','risk','revision','configured','positional','serial') if k in raw}


def check_fresh(candidate,now):
    if any(not -1<=(now-timestamp(l['asof'])).total_seconds()<=15 for l in candidate['legs']):
        if 'Refresh expired quotes' not in candidate['blocks']:
            candidate['blocks'].append('Refresh expired quotes')
        candidate.update(eligible=False,pop=None,pop_source=None)
    return candidate


@traced
def dispatch(path,account,action,body,kite,master,config,cache,clock,advisor=None,*,permit=None,owned=None,desk=BANK):
    if action=='test-mtm':
        from .market import test_basket_marks
        return test_basket_marks(kite,master,body.get('symbols'),desk,clock)
    if action=='market-risk' and desk==BANK:
        from .market_risk import snapshot
        return snapshot(path,account,body,kite,master,config,cache,clock)
    if action=='holdings' and desk==BANK:
        # Independent of expiry selection, entry permission and option scan availability.
        from .status import holdings
        return holdings(kite,master,clock)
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
    if live:
        from .live import Coordinator,verify_positions
        def reprice(row):
            c=row['preview']
            request=dict(mode='LIVE',symbols=c['symbols'],expiry=c['expiry'],policy=c['policy'])
            listing=master or cache('kite:instruments:NFO',lambda:kite.instruments('NFO'),300)
            return dispatch(path,account,'preview',request,kite,listing,config,cache,clock,
                            permit=permit,owned=row,desk=desk)['selected']
        coord=Coordinator(path,account,kite,clock,permit,reprice,desk)
        if desk==BANK and action in ('pair-review','pair-submit','pair-status'):
            from .status import manual_pair
            return manual_pair(path,account,action,body,kite,master,clock,coord)
        if action=='history':
            return history(coord.repo,clock())
        if action=='modify':
            from .reprice import modify
            return modify(coord,body['id'],body)
        if action=='enter':
            row=coord.submit(body['id'],body.get('ack'),body.get('auto_ack'),body.get('serial_ack'),body.get('test_ack'))
            from .journal import orders as order_status
            return dict(id=row['id'],state=row['state'],
                        status=dict(state=row['state'],orders=order_status(row),serial=bool(row.get('serial_consent'))))
        if action=='mtm':
            return dict(active=[coord.view(row) for row in coord.repo.active()])
        if action in ('monitor','close'):
            rows=coord.repo.active()
            if action=='monitor' and body.get('exits_only'):
                rows=[r for r in rows if r.get('background_exit') and
                      (r.get('exit_reason')=='MANUAL' or r.get('closing_wing'))]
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
                                          serial_id=body.get('serial_id') if action=='monitor' else None)
                    output.append(coord.view(current))
                except Exception as exc:
                    import logging
                    from .journal import mark
                    logging.getLogger(__name__).warning('BANKNIFTY_RECOVERY basket=%s type=%s',row['id'],type(exc).__name__)
                    current=coord.repo.owned(row['id'])
                    item=mark(current,{},clock())
                    item['serial']=current['preview']['policy'].get('serial') is True
                    item['reason']='Verify Kite orders and positions before continuing. No blind retries.'
                    output.append(item)
            return dict(active=output)
        require(action in ('preview','review','scan','advisor'),'Invalid LIVE action')
        if action=='review':
            permit(True)
    repo=Journal(path,account,desk)
    if action=='history':
        return history(repo,clock())
    if action=='mtm':
        from .journal import mark
        from .market import quotes
        rows=repo.active()
        book=quotes(kite,[desk.spot]+['NFO:'+l['payload']['tradingsymbol'] for r in rows for l in r['legs']])
        return dict(active=[mark(row,book,clock()) for row in rows])
    if action in ('monitor','close'):
        if action=='close':
            require(body.get('ack') is True and body.get('id'),'Confirm close of the entire PAPER basket.')
        return dict(active=monitor(repo,kite,clock,body.get('id') if action=='close' else None,body.get('wing')))
    require(action in ('scan','preview','review','enter','advisor'),'Unknown BANKNIFTY action')
    expiry=body.get('expiry')
    symbols=body.get('symbols')
    policy=policy_from(body)
    if action=='enter':
        require(body.get('ack') is True,'Approve the displayed PAPER basket.')
        original=repo.get(repo.owner,body['id'])['preview']
        expiry,symbols,policy=original['expiry'],original['symbols'],original['policy']
    saved=preferences(repo)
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
    positional=policy.get('positional') is True
    if policy.get('serial') is True:
        require(desk==BANK and positional,'Optimized entry requires a BANKNIFTY positional condor')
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
        m,positions,orders,book=market(kite,master,expiry,cache,clock,desk,config.get('nifty_weights'),include_long=action=='scan')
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
    separate=bool(desk==BANK and test_day and permit.separate_positions()
                  and (not owned or owned['preview'].get('separate_positions') is True))
    m['separate_positions']=separate
    m.update(portfolio(master,positions,orders,book,now,account,ledger.position_allocations(account,'LIVE'),
                       config,0 if live and desk==PLUS else sum(r['preview']['loss'] for r in active),desk.symbol,
                       separate=separate))
    if action in ('scan','preview','review') and not owned:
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
    with repo.connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='monthly_risk_ledger'").fetchone():
            monthly=db.execute('SELECT * FROM monthly_risk_ledger WHERE account_id=? AND month_key=?',
                               (account,month_key(now.date()))).fetchone()
            if monthly:
                m['monthly']=monthly['risk_state']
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
            return c
        c['stress']=stress_candidate(m,c)
        checked=check_fresh(margin_check(kite,m,c),clock())
        if (clock()-timestamp(m['asof'])).total_seconds()>15:
            checked['blocks'].append('Market snapshot expired')
            checked.update(eligible=False,pop=None,pop_source=None)
        return checked
    def lot_options(c):
        if not body.get('check_lots') or owned or research or action not in ('preview','scan'):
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
        if research:
            research_margin(c)
        if action=='enter':
            row=start(repo,body['id'],c,clock(),body.get('serial_ack'))
            return dict(id=row['id'],state=row['state'])
        lot_options(c)
        review=(coord.review(c) if live else repo.review(c)) if action=='review' and c['eligible'] else None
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

