"""NIFTY3-only empirical research and recommendation layer. Never executes orders."""
from datetime import datetime,time
from math import isfinite,sqrt,log
from statistics import mean
from zoneinfo import ZoneInfo

IST=ZoneInfo('Asia/Kolkata')
VERSION='N3_EMPIRICAL_DAILY_V1'
CONFIG=dict(enabled=True,recommendation_only=True,live_execution_enabled=False,
            probability_horizons_days=[1,3,5],min_effective_samples=100,
            min_calibration_samples=30,allow_new_directional_buy=False,scan_interval_minutes=5)

def finite(v):
    x=float(v)
    if not isfinite(x):raise ValueError('Nonfinite observation')
    return x

def regime(r):
    adx,plus,minus,er,atr=[finite(r[k]) for k in ('adx14','plus_di','minus_di','er10','atr_pct')]
    direction='BULL' if plus>minus else 'BEAR' if minus>plus else 'FLAT'
    return (direction if adx>=20 else 'RANGE','STRONG' if adx>=25 else 'MILD','EFFICIENT' if er>=.4 else 'NOISY','HIGH_VOL' if atr>=1.5 else 'LOW_VOL')

def observations(history,now):
    """Only completed daily observations; conflicting duplicate dates fail closed."""
    rows={}
    for raw in history:
        day=datetime.fromisoformat(str(raw['date'])[:10]).date()
        close_time=datetime.combine(day,time(15,30),IST)
        if close_time>now:continue
        if day in rows and rows[day]!=raw:raise ValueError('Conflicting daily observation')
        if finite(raw['close'])<=0:raise ValueError('Invalid close')
        regime(raw);rows[day]=raw
    return [rows[k] for k in sorted(rows)]

def samples(rows,end,h,key):
    result=[];last=-h
    for i in range(end-h):
        if i-last<h or regime(rows[i])!=key:continue
        start=finite(rows[i]['close']);future=rows[i+1:i+h+1]
        ret=finite(future[-1]['close'])/start-1
        highs=[finite(r['high'])/start-1 for r in future if r.get('high') is not None]
        lows=[finite(r['low'])/start-1 for r in future if r.get('low') is not None]
        result.append(dict(index=i,return_pct=ret*100,up_touch=max(highs)*100 if len(highs)==h else None,
                           down_touch=min(lows)*100 if len(lows)==h else None,completed=str(future[-1]['date'])))
        last=i
    return result

def interval(successes,n):
    p=successes/n;z=1.96;den=1+z*z/n;centre=(p+z*z/(2*n))/den
    half=z*sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [100*max(0,centre-half),100*min(1,centre+half)]

def event(values,predicate):
    n=len(values);wins=sum(bool(predicate(v)) for v in values)
    return dict(probability=100*wins/n,confidence_interval=interval(wins,n),effective_samples=n)

def calibration(rows,h,minimum):
    """Expanding, purged chronological replay; no outcome enters its own training set."""
    results=[];last=-h
    for i in range(max(100,int(len(rows)*.6)),len(rows)-h,h):
        if i-last<h:continue
        # end=i: every training target is completed strictly before decision i.
        train=samples(rows,i,h,regime(rows[i]))
        if len(train)<minimum:continue
        p=sum(x['return_pct']>0 for x in train)/len(train)
        y=int(finite(rows[i+h]['close'])>finite(rows[i]['close']))
        prior=[finite(rows[j+h]['close'])>finite(rows[j]['close']) for j in range(0,i-h,h)]
        base=sum(prior)/len(prior) if prior else .5
        results.append(dict(at=str(rows[i]['date']),outcome_at=str(rows[i+h]['date']),probability=p,outcome=y,baseline=base));last=i
    if not results:return dict(status='UNVERIFIED',samples=0,history=[])
    brier=mean((r['probability']-r['outcome'])**2 for r in results)
    baseline=mean((r['baseline']-r['outcome'])**2 for r in results)
    loss=-mean(r['outcome']*log(max(1e-6,r['probability']))+(1-r['outcome'])*log(max(1e-6,1-r['probability'])) for r in results)
    bins=[]
    for bucket in range(5):
        members=[r for r in results if min(4,int(r['probability']*5))==bucket]
        if members:bins.append(dict(n=len(members),predicted=mean(r['probability'] for r in members),observed=mean(r['outcome'] for r in members)))
    valid=len(results)>=CONFIG['min_calibration_samples'] and brier<=baseline and all(abs(b['predicted']-b['observed'])<=.15 for b in bins)
    return dict(status='BASELINE_VALIDATED' if valid else 'UNVERIFIED',samples=len(results),brier=brier,baseline_brier=baseline,log_loss=loss,bins=bins,history=results[-60:])

class NiftyProbabilityEngine:
    def estimate_probabilities(self,history,now,spot,levels=()):
        try:rows=observations(history,now)
        except (KeyError,ValueError,TypeError):rows=[]
        output=[]
        for h in CONFIG['probability_horizons_days']:
            base=dict(horizon=h,status='PROBABILITY_UNVERIFIED',model_version=VERSION,asof=str(rows[-1]['date']) if rows else None,regime='UNKNOWN',effective_samples=0,events={},touch=[],distribution=[],calibration={},reason='Completed historical observations unavailable')
            if rows:
                key=regime(rows[-1]);matched=samples(rows,len(rows),h,key);cal=calibration(rows,h,CONFIG['min_effective_samples'])
                base.update(regime=' / '.join(key),effective_samples=len(matched),calibration=cal,reason='Need 100 non-overlapping regime samples and chronological calibration validation')
                if len(matched)>=CONFIG['min_effective_samples'] and cal['status']=='BASELINE_VALIDATED':
                    returns=[r['return_pct'] for r in matched]
                    events={'higher':event(returns,lambda r:r>0),'lower':event(returns,lambda r:r<0),'unchanged':event(returns,lambda r:r==0)}
                    for threshold in (.5,1,2):
                        events['up_'+str(threshold)]=event(returns,lambda r:r>=threshold)
                        events['down_'+str(threshold)]=event(returns,lambda r:r<=-threshold)
                    touch=[]
                    for level in levels:
                        needed='up_touch' if level['side']=='UP' else 'down_touch'
                        paths=[r[needed] for r in matched if r[needed] is not None]
                        threshold=(finite(level['price'])/finite(spot)-1)*100
                        # No doubling delta and no pretending close-only data measures touch.
                        estimate=None
                        if len(paths)>=CONFIG['min_effective_samples']:
                            estimate=event(paths,(lambda x:x>=threshold) if needed=='up_touch' else (lambda x:x<=threshold))
                        touch.append(dict(label=level['label'],price=level['price'],estimate=estimate,status='EMPIRICAL_PATH_RESEARCH' if estimate else 'PROBABILITY_UNVERIFIED'))
                    ordered=sorted(returns);n=len(ordered)
                    base.update(status='BASELINE_VALIDATED',events=events,touch=touch,reason='Daily regime baseline; not an intraday or option-profit probability',distribution=ordered,range_90=[ordered[int(.05*(n-1))],ordered[int(.95*(n-1))]])
            output.append(base)
        return output

    def evaluate_four_actions(self,horizons,portfolio,market):
        """No trade permissions. Whole-group economics must be verified separately."""
        cards=[];signals=portfolio.get('mandatory_reasons',[])
        verified=portfolio.get('verified') is True
        for kind in ('PE','CE'):
            members=[r for r in portfolio.get('positions',[]) if r.get('option_type')==kind and float(r.get('quantity',0))<0]
            qty=sum(abs(float(r['quantity'])) for r in members)
            naked=sum(float(r.get('unmatched_short_qty',0)) for r in members)
            status='REVIEW' if not verified else 'NOT APPLICABLE' if not qty else 'REVIEW'
            priority='P4';reason='No existing short '+kind if verified and not qty else 'Reconcile strategy ownership and whole-group economics before a discretionary exit.'
            if verified and qty and (signals or naked):status='PRIORITY';priority='P0';reason='; '.join(signals+(['Unmatched short exposure: restore protection or reduce risk'] if naked else []))
            trend=str(market.get('regime',''))
            if qty and (('BULL' in trend and kind=='CE') or ('BEAR' in trend and kind=='PE')) and priority!='P0':reason='Adverse directional regime: review this exposure. A trend signal alone does not authorize closure.'
            cards.append(dict(action='CLOSE '+kind,status=status,priority=priority,quantity=qty if verified else None,purpose='RISK REDUCTION',reason=reason,score=None,remaining_risk=portfolio.get('remaining_risk'),estimated_exit_cost=None,expected_net_benefit=None,execution_permitted=False,group_policy='Review complete registered payoff; no independent iron-condor profit exit or ratio-leg interpretation.'))
            cards.append(dict(action='BUY '+kind,status='PROTECTION' if verified and naked else 'WAIT',priority='P2' if verified and naked else 'P4',quantity=None,purpose='PROTECTIVE_HEDGE' if verified and naked else 'DIRECTIONAL_LONG_OPTION',reason='Verify exact hedge, quantity and resulting group risk.' if naked else 'Directional buying disabled; calibrated direction alone does not establish positive net option EV.',score=None,contract=None,net_ev=None,maximum_debit_risk=None,execution_permitted=False))
        cards.sort(key=lambda r:('CLOSE PE','CLOSE CE','BUY PE','BUY CE').index(r['action']))
        urgent=[r for r in cards if r['priority']=='P0']
        focus=dict(action=' + '.join(r['action'] for r in urgent) if urgent else 'NO ACTION',priority='P0 · CAPITAL PROTECTION REVIEW' if urgent else 'P4 · NO VERIFIED EDGE',reason='Mandatory risk review takes precedence over all model forecasts; use existing approved risk workflow.' if urgent else 'No mandatory exit established and no validated whole-strategy expected benefit. Review cards are not order instructions.',execution_permitted=False)
        if not verified:focus.update(action='RECONCILE POSITIONS',reason='Position ownership/data is unverified. No speculative action; existing emergency controls remain active.')
        return dict(cards=cards,focus=focus)

    def evaluate_market(self,context,readiness):
        from nifty_options_engine.reconciliation import reconcile_nifty_hedge_allocations
        from nifty_options_engine.risk_validator import calculate_nifty_portfolio_risk
        now=context['now'];positions=context.get('broker_positions');allocations=context.get('broker_allocations',[])
        portfolio=dict(verified=False,positions=[],remaining_risk=None,mandatory_reasons=[])
        if positions is not None:
            reconciled=reconcile_nifty_hedge_allocations(positions,allocations,context.get('broker_orders',[]))
            portfolio.update(positions=reconciled['positions'],verified=not reconciled.get('errors'))
            portfolio['ownership_confirmed']=not reconciled.get('confirmation_required',True)
            try:portfolio['remaining_risk']=calculate_nifty_portfolio_risk(positions,strategy_allocations=allocations,pending_orders=context.get('broker_orders',[]))['current_defined_max_loss']
            except (KeyError,TypeError,ValueError):pass
        # Only explicit existing risk alerts; monthly entry lockout is not by itself
        # authorization to liquidate every position.
        for key,label in [('hard_loss_breached','Authorized hard-loss breach'),('expiry_risk_breached','Expiry risk breach'),('execution_uncertain','Execution outcome requires reconciliation')]:
            if context.get('probability_risk_signals',{}).get(key) is True:portfolio['mandatory_reasons'].append(label)
        levels=[dict(label=r['tradingsymbol'],price=r['strike'],side='UP' if r['option_type']=='CE' else 'DOWN') for r in portfolio['positions'] if r.get('strike') and float(r.get('quantity',0))<0]
        horizons=self.estimate_probabilities(context.get('dtv',{}).get('history',[]),now,context.get('spot'),levels)
        market=dict(regime=readiness.get('market_regime','UNKNOWN'))
        actions=self.evaluate_four_actions(horizons,portfolio,market)
        return dict(**actions,horizons=horizons,asof=now.isoformat(),model_version=VERSION,recommendation_only=True,live_execution_enabled=False,
                    limitations=['Daily trend/ADX, ER and ATR regime baseline; historical breadth, gap and VWAP conditioning not available in existing history.',
                    'Daily-close history cannot verify intraperiod touch probabilities without complete high/low paths.',
                    'Option EV, IV-transition and synchronized historical option-price data unavailable: no speculative BUY recommendations.',
                    'Wilson intervals and non-overlapping windows mitigate overlap; residual serial/regime dependence remains.',
                    'No independent options-implied distribution added; existing expiry POP remains a separately labelled model.'])

def reprice_group_scenarios(group,scenarios):
    """Optional full-group HOLD-minus-CLOSE comparison using existing Black-76.

    Requires explicit verified remaining quantities, executable exit marks and
    calendar-time/IV scenarios. Never values one ratio/condor wing in isolation.
    Scenario means are not calibrated option EV or execution authorization.
    """
    from .options_analytics import price
    if group.get('verified') is not True or not group.get('legs'):
        return dict(status='UNVERIFIED',reason='Verified complete strategy group required')
    try:
        outcomes=[]
        for scenario in scenarios:
            pnl=finite(group['close_costs'])-finite(scenario['exit_costs'])
            for leg in group['legs']:
                qty=finite(leg['remaining_quantity'])
                if qty<0 or int(qty)!=qty or leg['side'] not in {'BUY','SELL'}:raise ValueError()
                future=price(finite(group['forward'])*(1+finite(scenario['return_pct'])/100),finite(leg['strike']),
                             max(0,finite(leg['years'])-finite(scenario['calendar_days'])/365),finite(group['rate']),
                             finite(leg['iv'])+finite(scenario['iv_change']),leg['option_type'])
                pnl+=(1 if leg['side']=='BUY' else -1)*qty*(future-finite(leg['executable_exit_price']))
            outcomes.append(pnl)
        if not outcomes:raise ValueError()
        tail=sorted(outcomes)[:max(1,int(len(outcomes)*.05))]
        return dict(status='SCENARIO_ONLY',hold_minus_close=outcomes,mean_incremental=mean(outcomes),tail_5pct_mean=mean(tail),
                    execution_permitted=False,reason='Explicit hypothetical joint price/IV/time scenarios; not calibrated option profit probability')
    except (KeyError,ValueError,TypeError):return dict(status='UNVERIFIED',reason='Incomplete group, IV, costs or remaining quantity')
