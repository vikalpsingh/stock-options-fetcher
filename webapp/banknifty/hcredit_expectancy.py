"""Five-way comparison of protected HCredit candidates on one dated chain."""
from datetime import date
from math import isfinite
from statistics import mean, pstdev

from nifty_options_engine.directional_trend import timestamp
from .market import RATE, require
from .hcredit_regime import classify, config as regime_config

BANDS = dict(NEAR_ATM_IC=[.35,.45], BALANCED_IC=[.2,.3], CONSERVATIVE_IC=[.1,.2],
             BULL_PUT_SPREAD=[.12,.2], BEAR_CALL_SPREAD=[.12,.2])
NEAR, BALANCED, FAR, PUT, CALL = BANDS
PREFER = dict(SIDEWAYS_LOW_VOLATILITY=[NEAR,BALANCED], SIDEWAYS_HIGH_VOLATILITY=[BALANCED,FAR],
              MILD_BULLISH=[PUT,BALANCED], MILD_BEARISH=[CALL,BALANCED],
              STRONG_BULLISH_TREND=[PUT], STRONG_BEARISH_TREND=[CALL], GAP_REVERSAL=[PUT,CALL])
DEFAULT = dict(bands=BANDS, prefer=PREFER, width=600, lots=1, min_dte=21, max_dte=35,
               risk=15000, basket=25000, utilisation=50, min_net=0, samples=100,
               comparable=30, holdout=30, factor=1, objective='per_lakh', entry='10:00',
               days=5, target=25, stop=30, slippage=0, preset=False, fixed_profit=1200, fixed_stop=2450)
TIMES = ['09:30','09:45','10:00','10:30','11:00']


def number(v):
    return type(v) in (float,int) and isfinite(v)


def options(raw):
    require(isinstance(raw,dict) and set(raw)<=set(DEFAULT),'Unknown comparison setting')
    p={**DEFAULT,**raw}
    for k,v in DEFAULT.items():
        if type(v) is int:
            require(number(p[k]) and 0<=p[k]<=1e8,'Invalid '+k)
    require(all(type(p[k]) is int for k in ('width','lots','min_dte','max_dte','samples','comparable','holdout','days'))
            and p['width'] in (300,500,600,700,800,900,1200) and p['lots'] in (1,2,4,6,8,10)
            and 1<=p['min_dte']<=p['max_dte']<=365 and p['entry'] in TIMES
            and p['days'] in (1,3,5,10,15) and type(p['preset']) is bool
            and p['objective'] in ('per_lakh','per_day','per_lot','expectancy','risk_pct','margin_pct')
            and min(p[k] for k in ('samples','comparable','holdout','risk','basket','fixed_profit','fixed_stop'))>0
            and 0<p['utilisation']<=50 and 0<p['target']<=100 and 0<p['stop']<=100,
            'Check DTE, lots, holding and comparison limits')
    require(isinstance(p['bands'],dict) and set(p['bands'])==set(BANDS) and
            all(isinstance(b,list) and len(b)==2 and all(number(x) for x in b) and 0<b[0]<b[1]<=.5
                for b in p['bands'].values()),'Use absolute delta bands between 0 and 0.50')
    require(isinstance(p['prefer'],dict) and set(p['prefer'])==set(PREFER) and
            all(isinstance(v,list) and all(s in BANDS for s in v) for v in p['prefer'].values()),
            'Unknown regime preference')
    return p


def regime(m,info,raw,now):
    settings=regime_config(raw)
    state=classify(m,info,settings,now)
    original=state['regime']
    name={'MODERATE_BULLISH':'MILD_BULLISH','MODERATE_BEARISH':'MILD_BEARISH',
          'STRONG_BULLISH':'STRONG_BULLISH_TREND','STRONG_BEARISH':'STRONG_BEARISH_TREND',
          'NARROW_RANGE':'SIDEWAYS_LOW_VOLATILITY','VOLATILE':'SIDEWAYS_HIGH_VOLATILITY',
          'EVENT_RISK':'HIGH_EVENT_RISK'}.get(original,'UNKNOWN')
    info=info or {}
    if state['action']=='EVALUATE':
        if original=='RANGE_BOUND':
            name='SIDEWAYS_HIGH_VOLATILITY' if state['rv']>state['iv'] else 'SIDEWAYS_LOW_VOLATILITY'
        if (info.get('absorbed') or 0)>=100 and abs(info['percent'])>=info['history']['levels'][90] and (
                (info['percent']<0 and original.endswith('_BULLISH')) or
                (info['percent']>0 and original.endswith('_BEARISH'))):
            name='GAP_REVERSAL'
    elif name!='HIGH_EVENT_RISK':
        name='UNKNOWN'
    frames=m.get('frames',{})
    bars=frames.get('15minute',{}).get('bars',[])
    values=frames.get('15minute',{}).get('values',{})
    features={k:values.get(k) for k in ('adx14','plus_di','minus_di','RSI14','ATR14')}
    def rank(seq):
        return 100*sum(x<=seq[-1] for x in seq)/len(seq) if len(seq)>=20 else None
    if len(bars)>=21:
        widths=[]; trs=[]
        for j in range(1,len(bars)):
            b=bars[j];prev=bars[j-1]['close']
            trs.append(max(b['high'],prev)-min(b['low'],prev))
            if j>=19:
                closes=[x['close'] for x in bars[j-19:j+1]]
                widths.append(400*pstdev(closes)/mean(closes))
        features.update(bb_percentile=rank(widths),atr_percentile=rank([mean(trs[j-14:j]) for j in range(14,len(trs)+1)]))
        for k in ('e20','e50'):
            if bars[-1].get(k) and bars[-4].get(k):
                features[k+'_slope']=100*(bars[-1][k]/bars[-4][k]-1)
    for interval in ('5minute','15minute'):
        rows=frames.get(interval,{}).get('bars',[])
        if len(rows)>1:
            features[interval+'_move_pct']=100*(rows[-1]['close']/rows[-2]['close']-1)
            features[interval+'_vs_vwap']=rows[-1]['close']-rows[-1]['vwap'] if rows[-1].get('vwap') else None
    levels=(info.get('history') or {}).get('levels',{})
    gap=info.get('percent')
    features.update(spot=m.get('spot'),future=(m.get('future_fly') or {}).get('price'),
        gap_pct=gap,gap_percentile=info.get('rank'),absorption=info.get('absorbed'),opening=(info.get('range') or {}).get('status'),
        gap_percentile_floor=max((int(k) for k,v in levels.items() if number(gap) and number(v) and abs(gap)>=v),default=None),
        vix=m.get('vix'),iv=m.get('iv'),iv_percentile=m.get('iv_percentile'),iv_change=state.get('change'),
        realised_volatility=state.get('rv'),iv_minus_rv=state['iv']-state['rv'] if state.get('rv') else None,
        event=settings['event'],global_risk=m.get('verified_global_risk'),futures_vwap=state.get('vwap'))
    # Evidence agreement score, never a trading probability.
    score=None if name in ('UNKNOWN','HIGH_EVENT_RISK') else (
        60+20*(state['confidence']=='High')+10*(state['change']<=0)+10*(features['opening']=='Inside range'))
    return state,settings,name,score,features


def select(chain,expiry,spot,at,p,sid,max_spread):
    """Select complete pairs only, with the same deterministic tie-breaks in replay."""
    width=p['width']
    lo,hi=p['bands'][sid]
    kinds=['PE'] if sid==PUT else ['CE'] if sid==CALL else ['PE','CE']
    index={(l['instrument_type'],l['strike']):l for l in chain.values()
           if l.get('expiry')==expiry and l.get('instrument_type') in kinds}
    strikes=[];symbols=[]
    for kind in kinds:
        sign=1 if kind=='CE' else -1
        pairs=[]
        for (k,s),short in index.items():
            if k!=kind or sign*(s-spot)<=0 or not number(short.get('delta')) or not lo<=abs(short['delta'])<=hi:
                continue
            hedge=index.get((k,s+sign*width))
            if not hedge or short.get('lot_size')!=hedge.get('lot_size'):
                continue
            legs=[hedge,short]
            try:
                qty=short['lot_size']*p['lots']
                if not (type(qty) is int and qty>0 and all(
                    l['tradingsymbol'].startswith('BANKNIFTY') and chain[l['tradingsymbol']] is l and
                    0<l['bid']<=l['ask'] and 100*(l['ask']/l['bid']-1)<=max_spread and
                    min(l['ask_qty'],l['bid_qty'])>=qty and 0<=(at-timestamp(l['asof'])).total_seconds()<=5
                    for l in legs) and short['bid']>hedge['ask']):
                    continue
                spread=sum(l['ask']-l['bid'] for l in legs)
                pairs.append(((abs(abs(short['delta'])-(lo+hi)/2),spread,s),legs))
            except (KeyError,TypeError,ValueError,ArithmeticError):
                continue
        require(pairs,f'{kind}: no fresh liquid short with delta {lo}–{hi} and listed {width}-point hedge')
        for j,l in enumerate(min(pairs,key=lambda x:x[0])[1]):
            symbols.append(l['tradingsymbol'])
            strikes.append(dict(kind=kind,strike=l['strike'],side='SELL' if j else 'BUY',delta=l.get('delta')))
    require(len(set(symbols))==len(symbols),'Duplicate contract')
    return dict(side='BOTH' if len(kinds)==2 else kinds[0],name=sid,width=width,
                offset=min(abs(x['strike']-spot) for x in strikes[1::2]),strikes=strikes,symbols=symbols,blocks=[])


def research_size(m,r,p):
    # The broker path accepts at most four lots. Project larger quantities without order payloads.
    from .engine import expiry_payoff, limit_price
    legs=[]
    for i,s in enumerate(r['symbols']):
        l=m['chain'][s]
        legs.append(dict(l,quantity=p['lots']*l['lot_size'],transaction_type='SELL' if i%2 else 'BUY',
                         option_type=l['instrument_type'],price=limit_price(l,i%2==0)))
    require(len({l['quantity'] for l in legs})==1,'Mismatched lot sizes')
    costs=m['fees']*p['lots']+2*sum(l['quantity']*l['tick_size'] for l in legs)
    payoff=expiry_payoff(legs,costs,m['spot'])
    require(not payoff['uncovered'],'Incomplete hedges')
    value=payoff['peak']
    c=dict(profit=value,legs=legs,costs=costs,hcredit=p,conservative=dict(net=value))
    return dict(net_credit=value,gross_credit=payoff['credit'],max_profit=value,max_loss=payoff['loss'],
                costs=costs,**diagnostics(c,m))


def diagnostics(c,m):
    from nifty3.options_analytics import price
    from .hcredit import curves
    legs=c['legs']
    def signed(l):
        return l['quantity']*(1 if l['transaction_type']=='BUY' else -1)
    greeks={key:sum(signed(l)*l[key] for l in legs) if all(number(l.get(key)) for l in legs) else None
            for key in ('delta','gamma','theta_per_day','vega_per_pp')}
    theta=greeks['theta_per_day']
    greeks.update(theta_per_lakh=theta*100000/c['margin'] if theta is not None and c.get('margin') else None,
                  theta_to_cost=theta/c['costs'] if theta is not None and c['costs'] else None)
    scenarios=[]
    forward=(m.get('forward') or {}).get('price')
    if forward and all(l.get('iv') for l in legs):
        def value(move,bump,days):
            if m['dte']<=days or min(l['iv'] for l in legs)+bump<=0:
                return None
            return c['profit']+sum(signed(l)*price(forward*(1+move/100),l['strike'],
                (m['dte']-days)/365,RATE,(l['iv']+bump)/100,l['option_type']) for l in legs)
        for move in [-5,-3,-2,-1,-.5,0,.5,1,2,3,5]:
            for bump in (0,2,5,-2):
                scenarios.append(dict(move=move,iv=bump,days=0,pnl=value(move,bump,0)))
        for days in (1,3,5):
            scenarios.append(dict(move=0,iv=0,days=days,pnl=value(0,0,days)))
    return dict(basket_greeks=greeks,risk_scenarios=scenarios,curves=curves(c,m))


def history_checks(history,name,p):
    overall=history.get('overall') or {}
    comparable=(history.get('by_regime') or {}).get(name) or {}
    oos=history.get('out_of_sample') or {}
    counts=dict(overall=overall.get('count',0),regime=comparable.get('count',0),holdout=oos.get('count',0))
    reasons=[]
    for key,floor in [('overall','samples'),('regime','comparable'),('holdout','holdout')]:
        if counts[key]<p[floor]:
            reasons.append(f"{key} sample {counts[key]}/{p[floor]}")
    if history.get('coverage_days',0)<730:
        reasons.append('Less than two years of completed option trades')
    if not all(number(x.get('expectancy')) and x['expectancy']>0 for x in (overall,comparable,oos)):
        reasons.append('Positive overall, regime and holdout expectancy required')
    if comparable.get('expectancy',0)<p['min_net']:
        reasons.append('Regime expectancy below minimum')
    if not number(comparable.get('factor')) or comparable['factor']<p['factor']:
        reasons.append('Regime profit factor unavailable or below threshold')
    if len(history.get('walks',[]))!=2 or any(not w.get('train') or not w.get('validation') for w in history.get('walks',[])):
        reasons.append('Incomplete chronological validation')
    if not comparable.get('ci'):
        reasons.append('Insufficient independent sessions for uncertainty estimate')
    return dict(history=history,historical_sample_counts=counts,net_expectancy=overall.get('expectancy'),
                regime_expectancy=comparable.get('expectancy'),capital_normalised_expectancy=comparable.get('per_lakh'),
                expectancy_confidence_interval=comparable.get('ci'),out_of_sample_performance=oos or None,
                score=comparable.get(p['objective']),confidence='INSUFFICIENT_DATA' if not overall else
                'LOW_CONFIDENCE' if reasons or comparable['ci'][0]<=0 else 'VALIDATED'),reasons


def rank(rows,preferred):
    def key(r):
        stats=r['history']['training']
        return (-r['score'],-r['expectancy_confidence_interval'][0],-(stats['factor'] or 0),
                stats['drawdown'],stats['es'],preferred.index(r['id']),r['spread'])
    eligible=sorted([r for r in rows if not r['rejection_reasons'] and number(r['score'])],key=key)
    for r in rows:
        r['decision']='ELIGIBLE' if r in eligible else 'NO_TRADE'
        r['rank']=eligible.index(r)+1 if r in eligible else None
    return eligible[0]['id'] if eligible else None


def compare(repo,m,info,hc,policy,price,raw,controls,clock,mode,upload=None,selected=None):
    from .hcredit_backtest import archive
    from .hcredit_dynamic import screen
    from .condor import sessions
    p=options(raw)
    now=clock()
    state,params,name,confidence,features=regime(m,info,controls,now)
    holding=params['holding']
    require(upload is None or mode=='PAPER','Backtest archives are PAPER only')
    saved=archive(repo,upload,now,p,hc,holding,m['spread_limit'])
    preferred=p['prefer'].get(name,[])
    if name=='GAP_REVERSAL':
        preferred=[s for s in preferred if s==(PUT if info['percent']<0 else CALL)]
    reasons=[]
    if features['event']!='CLEAR' or features['global_risk'] in ('HIGH','BLOCK'):
        reasons.append('Event risk not cleared')
    if state['action']!='EVALUATE' or name=='UNKNOWN':
        reasons.extend(state['reasons'] or ['Unknown regime'])
    if not p['min_dte']<=m['dte']<=p['max_dte'] or date.fromisoformat(m['expiry'])<=now.date():
        reasons.append('Expiry outside DTE window')
    if not sessions(now.date(),m['expiry'],True):
        reasons.append('Trading calendar unavailable')
    if m['quality']!='LIVE' or not m['session'].get('regular_session_open'):
        reasons.append('Verified regular session required')
    if saved['status']!='REPLAYED':
        reasons.append(saved['status'])
    if p['lots']>4:
        reasons.append('Research only above the four-lot execution limit')
    if holding=='INTRADAY' and (now.strftime('%H:%M')>='14:40' or p['preset']):
        reasons.append('Intraday cutoff or fixed-rupee research preset')
    if now.strftime('%H:%M')!=p['entry']:
        reasons.append('Outside the tested entry minute '+p['entry']+' IST')
    if selected:
        require(selected['regime']==name and selected['day']==now.date().isoformat(),'Market regime changed')
    rows=[];book={}
    for sid in BANDS:
        history=saved['groups'].get(sid,{})
        evidence,missing=history_checks(history,name,p)
        blocked=reasons+missing
        if sid not in preferred:
            blocked.append('Not preferred in this market regime')
        row=dict(id=sid,expiry=m['expiry'],dte=m['dte'],lots=p['lots'],delta_band=p['bands'][sid],
                 net_credit=None,margin=None,max_profit=None,max_loss=None,suggested_strikes=[],
                 risk_scenarios=[],basket_greeks=None,rejection_reasons=blocked,**evidence)
        rows.append(row)
        try:
            require(m['quality']=='LIVE' and not m.get('research'),'Executable chain unavailable')
            r=select(m['chain'],m['expiry'],m['spot'],now,p,sid,m['spread_limit'])
            row.update(suggested_strikes=r['strikes'],symbols=r['symbols'])
            if p['lots']>4:
                row.update(research_size(m,r,p))
                continue
            if selected and selected['strategy']!=sid:
                blocked.append('Review limited to selected strategy')
                continue
            # Preserve the existing protected sequence, depth and credit checks.
            limits=dict(hc,days=p['days'],stop=p['stop'],allocation=min(p['utilisation'],hc['allocation']))
            reference=state if state['action']=='EVALUATE' else dict(regime='UNCERTAIN',gap90=0,gap95=0,expected=None)
            c=screen(m,r,reference,dict(params,capture=p['target']),limits,policy,
                     info or {'config':{'shock':2}},p['lots'],capture=p['target'],diagnostic=reference is not state)
            row.update(net_credit=c['profit'],gross_credit=c['credit'],max_profit=c['profit'],max_loss=c['loss'],
                       costs=c['costs'],spread=r['spread'],peak_risk=r['peak'])
            blocked.extend(r['blocks'])
            if c['loss']>min(p['basket'],p['risk']*p['lots']):
                blocked.append('Comparison risk limit exceeded')
            if m.get('remaining') is None or max(c['loss'],r['peak'])>m['remaining']:
                blocked.append('Portfolio capacity insufficient or unavailable')
            row.update(diagnostics(c,m))
            if not m.get('funds'):
                continue
            c=price(c)
            row.update(margin=c.get('margin'),**diagnostics(c,m))
            blocked.extend(c['blocks'])
            if c.get('margin') and c['margin']>p['utilisation']*(m.get('margin') or 0)/100:
                blocked.append('Configured equity utilisation exceeded')
            if not c.get('quick') or not c['eligible'] or not c.get('margin') or c['margin']>(m.get('funds') or 0)*limits['allocation']/100:
                blocked.append('Funding, margin or execution check failed')
            if m.get('positions') and not c.get('stress') or c.get('stress') and min(c['stress'].values())<-(m.get('remaining') or 0):
                blocked.append('Portfolio stress unavailable or excessive')
            if not blocked:
                c['quick'].update(pricing='HC_DEPTH',floor=max(c['quick']['floor'],c['dynamic_floor']))
                c['policy']['hc_dynamic']=dict(options=params,settings=hc,expectancy=p,strategy=sid,
                    symbols=r['symbols'],lots=p['lots'],regime=name,day=now.date().isoformat(),gap=info['config'])
                book[sid]=c
        except (KeyError,IndexError,TypeError,ArithmeticError,ValueError) as exc:
            blocked.append(str(exc) if isinstance(exc,ValueError) else 'Incomplete quote, risk or margin evidence')
    end=clock()
    for row in rows:
        errors=row['rejection_reasons']
        if row['id'] not in book and not errors:
            errors.append('Incomplete execution checks')
        c=book.get(row['id'])
        if c and any(not -1<=(end-timestamp(at)).total_seconds()<=5 for at in
                     [m['spot_time'],m['future_fly']['at']]+[l['asof'] for l in c['legs']]):
            errors.append('Snapshot expired during comparison')
        row['rejection_reasons']=list(dict.fromkeys(errors))
        row['risk_gate_results']=dict(passed=not errors,blocks=row['rejection_reasons'])
    best=rank(rows,preferred)
    if selected:
        require(best and best==selected['strategy'] and book[best]['symbols']==selected['symbols'],
                'Evidence, strikes or eligibility changed. Analyse again.')
    result=dict(schema_version='hc.expectancy.v1',underlying='BANKNIFTY',market_timestamp=m['asof'],
        data_quality=m['quality'],market_regime=name,regime_confidence=confidence,features=features,
        confidence_basis='60 confirmed +20 strong trend +10 non-expanding IV +10 contained opening range',
        strategy_candidates=rows,preferred_strategy=best,decision='ELIGIBLE' if best else 'NO_TRADE',
        decision_reasons=reasons or (['Highest eligible regime '+p['objective']] if best else ['No strategy passed every gate']),
        rejection_reasons={r['id']:r['rejection_reasons'] for r in rows},holding=holding,day=now.date().isoformat(),
        entry_mode='MANUAL_PAPER',execution_enabled=bool(best and mode=='PAPER'),
        archive={k:v for k,v in saved.items() if k!='groups'},settings=p)
    for key in ('historical_sample_counts','net_expectancy','regime_expectancy','capital_normalised_expectancy',
                'expectancy_confidence_interval','out_of_sample_performance','basket_greeks','risk_scenarios',
                'suggested_strikes','risk_gate_results'):
        result[key]={r['id']:r[key] for r in rows}
    return result,book.get(best)


def ai_review(report,advisor,clock):
    from .research import advise
    if report['data_quality']!='LIVE':
        return 'A verified live snapshot is required.'
    # No account, symbols, user text, uploaded records, or credentials.
    rows=[dict(id=r['id'],eligible=r['decision']=='ELIGIBLE',strategy_type=(
        'BULL_PUT_CREDIT_SPREAD' if r['id']==PUT else 'BEAR_CALL_CREDIT_SPREAD' if r['id']==CALL else 'IRON_CONDOR'),
        **{k:r[k] for k in ('max_profit','max_loss','margin','regime_expectancy','capital_normalised_expectancy')})
        for r in report['strategy_candidates']]
    try:
        answer=advise(dict(underlying='BANKNIFTY',asof=report['market_timestamp'],positions=[],
                           regime=report['market_regime'],candidates=rows),advisor,clock)
        return ' · '.join(answer['reasons']+answer['risk_vetoes'])
    except Exception:
        return 'AI review unavailable. The calculated decision is unchanged.'

