"""Local research heuristics, never execution approval. No AI or order calls."""
from datetime import timedelta
from math import isfinite,sqrt
from statistics import mean,pstdev
from nifty_options_engine.directional_trend import daily_indicators,settings,timestamp
from smart_reversal import oscillator_series


def indicators(raw,now,minutes=15):
    """Reuse Wilder ADX/DI/ATR/ER engine with correct completed-bar boundaries."""
    rows={}
    for r in raw:
        at=timestamp(r['date'])
        if at+timedelta(minutes=minutes)>now:continue
        row={k:float(r[k]) for k in ('open','high','low','close')}
        if not all(isfinite(v) and v>0 for v in row.values()) or not row['low']<=min(row['open'],row['close'])<=max(row['open'],row['close'])<=row['high']:
            raise ValueError('Invalid readiness OHLC')
        row['date']=at
        if at in rows and rows[at]!=row:raise ValueError('Conflicting readiness candle timestamps')
        rows[at]=row
    bars=[rows[k] for k in sorted(rows)]
    issues=[]
    if any(a['date'].date()==b['date'].date() and b['date']-a['date']!=timedelta(minutes=minutes) for a,b in zip(bars,bars[1:])):
        issues.append('Intraday candle gaps')
    if len(bars)<250:issues.append('Fewer than 250 completed warm-up candles')
    if len(bars)<100:return dict(values={},issues=issues,asof=bars[-1]['date'].isoformat() if bars else None)
    history=daily_indicators(bars,settings({}))
    point=history[-1];widths=[];closes=[b['close'] for b in bars]
    def ema_series(period):
        value=closes[0];values=[]
        for close in closes:
            value+=(close-value)*2/(period+1);values.append(value)
        return values
    e20=ema_series(20);e50=ema_series(50)
    structure='HIGHER_LOWS' if bars[-3]['low']<bars[-2]['low']<bars[-1]['low'] else 'LOWER_HIGHS' if bars[-3]['high']>bars[-2]['high']>bars[-1]['high'] else 'MIXED'
    for i in range(19,len(closes)):
        window=closes[i-19:i+1];widths.append(400*pstdev(window)/mean(window))
    reference=widths[-101:-1]
    percentile=100*sum(w<=widths[-1] for w in reference)/len(reference) if len(reference)==100 else None
    roc=100*(widths[-1]/widths[-2]-1) if widths[-2]>0 else None
    return dict(values={**{k:point.get(k) for k in ('adx14','previous_adx','plus_di','minus_di','er10','atr14','ema20','ema_slope')},
        'di_gap':abs(point['plus_di']-point['minus_di']), 'ema_confirmation':list(zip(e20[-2:],e50[-2:])), 'price_structure':structure,
        'rsi14':oscillator_series(bars)[-1]['rsi14'],'bollinger_width':widths[-1],
        'bollinger_percentile':percentile,'bollinger_roc':roc},issues=issues,
        asof=bars[-1]['date'].isoformat())


def feasibility(basket):
    gross=basket.get('gross_credit');net=basket.get('maximum_profit');target=basket['target']
    capture=100*target/gross if gross and gross>0 else None
    state=('UNVERIFIED' if capture is None or net is None else 'INFEASIBLE' if target>net else
           'HIGHLY_DEMANDING' if capture>50 else 'DEMANDING' if capture>25 else 'FEASIBLE')
    return dict(status=state,target_capture_pct=capture,target=target,loss_trigger=basket['loss_trigger'],
        target_close_debit_inr=basket.get('target_close_debit'),maximum_net_profit=net,
        note='Intraday premium-capture heuristic, not a forecast. Saved target is unchanged.')


def evaluate(data,basket,session,now,vix=None):
    v=data['values'];parts=[]
    def add(name,weight,value,threshold,grade):
        status='UNKNOWN' if value is None else grade(value)
        parts.append(dict(name=name,value=value,max_points=weight,status=status,
            points=None if status=='UNKNOWN' else weight if status=='PASS' else weight/2 if status=='CAUTION' else 0,
            threshold=threshold,source='Kite / local runtime',timestamp=data['asof']))
    add('15m ADX',10,v.get('adx14'),'<20 preferred; ≤25 caution',lambda x:'PASS' if x<20 else 'CAUTION' if x<=25 else 'FAIL')
    add('15m DI gap',10,v.get('di_gap'),'≤10 preferred; ≤15 caution',lambda x:'PASS' if x<=10 else 'CAUTION' if x<=15 else 'FAIL')
    add('India VIX level',10,vix,'14–18 preferred; 11–24 caution (trend unverified)',lambda x:'PASS' if 14<=x<=18 else 'CAUTION' if 11<=x<=24 else 'FAIL')
    add('Expiry IV / volatility acceleration',10,None,'Verified expiry IV and volatility observations required',lambda x:'UNKNOWN')
    add('Futures VWAP / opening range',15,None,'Matching futures price, volume and confirmed opening range required',lambda x:'UNKNOWN')
    # Research rule: a bottom-decile squeeze is breakout risk, not a PASS.
    # Stable/contracting widths below the upper quartile get full points;
    # moderate expansion (<=10% per completed bar) gets half points.
    bb=v.get('bollinger_width');bp=v.get('bollinger_percentile');br=v.get('bollinger_roc')
    bb_ready=all(isinstance(x,(int,float)) and isfinite(x) for x in (bb,bp,br))
    add('Bollinger width %',10,bb if bb_ready else None,
        'FAIL: percentile <10 or ROC >10%; PASS: percentile ≤75 and ROC ≤0%; otherwise CAUTION',
        lambda x:'FAIL' if bp<10 or br>10 else 'PASS' if bp<=75 and br<=0 else 'CAUTION')
    add('15m ER10',10,v.get('er10'),'<0.25 preferred; ≤0.40 caution',lambda x:'PASS' if x<.25 else 'CAUTION' if x<=.4 else 'FAIL')
    add('Daily ATR utilization %',10,v.get('daily_atr_utilization_pct'),
        '≤80% PASS; ≤100% CAUTION; >100% FAIL',lambda x:'PASS' if x<=80 else 'CAUTION' if x<=100 else 'FAIL')
    add('Combined Greeks',10,None,'Verified signed quantity-weighted Greeks required',lambda x:'UNKNOWN')
    add('15m RSI',5,v.get('rsi14'),'40–60 preferred; 30–70 caution',lambda x:'PASS' if 40<=x<=60 else 'CAUTION' if 30<=x<=70 else 'FAIL')
    a=data.get('analytics') or {};iv=a.get('expiry_iv') or {};future=a.get('futures') or {};greeks=a.get('greeks') or {}
    def update(name,value,score,description):
        part=next(p for p in parts if p['name']==name)
        part.update(value=value,points=score,status='UNKNOWN' if score is None else 'PASS' if score==part['max_points'] else 'FAIL' if score==0 else 'CAUTION',threshold=description)
    change=iv.get('change_15m');iv_score=None
    if change is not None and iv.get('quality')=='LIVE':
        iv_score=8 if abs(change)<=.25 else 10 if -1<=change<-.25 else 6 if .25<change<=.5 else 3 if .5<change<=1 else 0 if change>1 else None
    update('Expiry IV / volatility acceleration',iv.get('atm_iv'),iv_score,'ATM IV %; score uses same-strike 15m change. Extreme contraction requires review.')
    fs=None
    if future.get('quality')=='LIVE':
        regime=future['regime'];strategy=basket['config']['strategy']
        if strategy=='IRON_CONDOR':fs=10 if regime=='INSIDE_RANGE' else 0 if regime in {'BULLISH_BREAKOUT','BEARISH_BREAKDOWN'} else None
        elif strategy=='BULL_PUT_SPREAD':fs=15 if regime=='BULLISH_BREAKOUT' else 0 if regime=='BEARISH_BREAKDOWN' else 10 if regime=='INSIDE_RANGE' else None
        else:fs=15 if regime=='BEARISH_BREAKDOWN' else 0 if regime=='BULLISH_BREAKOUT' else 10 if regime=='INSIDE_RANGE' else None
    update('Futures VWAP / opening range',future.get('vwap'),fs,'Completed opening range and two-bar price confirmation; flat-VWAP bonus withheld until slope history verified.')
    gs=None;nd=greeks.get('normalized_delta');cfg=basket['config']
    if nd is not None and iv.get('quality')=='LIVE' and all(cfg.get(k) not in (None,'',0) for k in ('directional_stress_budget','iv_stress_budget')):
        directional_ok=(cfg['strategy']=='IRON_CONDOR' or cfg['strategy']=='BULL_PUT_SPREAD' and nd>=0 or cfg['strategy']=='BEAR_CALL_SPREAD' and nd<=0)
        gs=((4 if abs(nd)<=.05 else 3 if abs(nd)<=.10 else 1 if abs(nd)<=.15 else 0) if cfg['strategy']=='IRON_CONDOR' else 4 if directional_ok else 0)
        gs+=2*(greeks['theta_per_day']>0)+2*(greeks['directional_loss']<=float(cfg['directional_stress_budget']))+2*(greeks['iv_loss']<=float(cfg['iv_stress_budget']))
    update('Combined Greeks',nd,gs,'Forward delta / matched unit; theta/day, full-repricing direction and IV losses versus configured INR budgets.')
    vetoes=[];issues=list(data['issues']);regime='UNKNOWN'
    adx=v.get('adx14');er=v.get('er10');gap=v.get('di_gap')
    if adx is not None and er is not None and gap is not None:
        bullish=v['plus_di']>v['minus_di']
        if adx>=25 and gap>15:regime='STRONG_BULLISH' if bullish else 'STRONG_BEARISH'
        elif adx<20 and er<.25 and gap<=10:regime='RANGE_BOUND'
        else:regime='MIXED'
        if adx>=35 or (adx>25 and adx>v.get('previous_adx',adx) and gap>15):vetoes.append('Directional ADX/DI expansion')
        if er>=.6:vetoes.append('ER10 trend veto')
    if session['status']!='MARKET_OPEN':vetoes.append('Market closed or session unverified')
    if session['status']=='MARKET_OPEN' and (not data['asof'] or now-timestamp(data['asof'])>timedelta(minutes=30)):
        vetoes.append('Stale completed 15-minute candles')
    if vix is not None and not 11<=vix<=24:vetoes.append('VIX outside readiness range')
    if bb_ready and bp<10:vetoes.append('Extreme Bollinger squeeze: wait for breakout confirmation')
    if bb_ready and br>10:vetoes.append('Rapid Bollinger width expansion')
    if v.get('daily_atr_utilization_pct') is not None and v['daily_atr_utilization_pct']>100:
        vetoes.append('Session range exceeds previous completed daily ATR')
    missing=[p['name'] for p in parts if p['status']=='UNKNOWN']
    coverage=sum(p['max_points'] for p in parts if p['status']!='UNKNOWN')
    if missing:vetoes.append('Mandatory evidence incomplete')
    if issues:vetoes.append('Indicator history requires verification')
    f=feasibility(basket)
    if f['status']=='INFEASIBLE':vetoes.append('Profit target exceeds maximum net premium')
    points=sum(p['points'] or 0 for p in parts)
    positives=[p['name'] for p in parts if p['status']=='PASS']
    warnings=[p['name'] for p in parts if p['status']=='FAIL']
    summary=('Supporting evidence: '+(', '.join(positives[:3]) or 'none verified')+'. '
             +'Main concerns: '+('; '.join(vetoes[:3]) or ', '.join(warnings[:3]) or 'execution approval unavailable')+'. '
             +'Missing evidence: '+(', '.join(missing) or 'none')+'.')
    best_case=('Wait for a liquid, confirmed range with complete evidence and a feasible target. '
               'Do not automatically switch the selected strategy.')
    if regime=='STRONG_BEARISH':best_case='Current evidence is bearish: avoid a fresh condor and countertrend PE selling. A protected CE candidate could be reviewed only after fresh confirmation and all risk checks; no trade is approved now.'
    elif regime=='STRONG_BULLISH':best_case='Current evidence is bullish: avoid a fresh condor and countertrend CE selling. A protected PE candidate could be reviewed only after fresh confirmation and all risk checks; no trade is approved now.'
    return dict(source='LOCAL_RUNTIME',asof=now.isoformat(),data_asof=data['asof'],
        decision='NO',decision_label='NO — do not open this basket now',decision_summary=summary,
        best_case_summary=best_case,score_label=f'{points:g}/100 observed'+(' · INCOMPLETE' if missing or issues else ''),
        data_quality='HISTORICAL' if session['status']=='MARKET_CLOSED' else 'INCOMPLETE' if missing or issues else 'CURRENT',
        market_regime=regime,readiness_score=None if missing or issues else points,
        observed_points=points,evidence_coverage_pct=coverage,analytics=a,
        score_breakdown=parts,indicators=v,missing_data=missing,data_issues=issues,market_vetoes=vetoes,
        execution_vetoes=basket.get('reasons',[])+['Exit scheduler / execution worker not activated'],
        execution_permitted=False,strategy_recommendation='WAIT',market_suitable=False,
        ce_status='BLOCK' if regime=='STRONG_BULLISH' else 'UNVERIFIED',
        pe_status='BLOCK' if regime=='STRONG_BEARISH' else 'UNVERIFIED',
        feasibility=f,gpt_status='NOT INTEGRATED',configuration=basket['config'])


def calculate(kite,context,basket,now,repo=None,account=None):
    quote=context.get('quotes',{}).get('NSE:NIFTY 50',{})
    token=quote.get('instrument_token')
    if not token:
        data=dict(values={},issues=['NIFTY index instrument token unavailable'],asof=None)
    else:
        try:
            raw=kite.historical_data(token,now-timedelta(days=30),now,interval='15minute')
            data=indicators(raw,now)
        except Exception:
            data=dict(values={},issues=['Kite indicator history unavailable or invalid'],asof=None)
    vix=context.get('vix')
    # Match session high/low to the actual quote date; closed-market data must
    # use ATR from BEFORE that session, not its own final candle (look-ahead).
    try:
        quote_day=timestamp(quote['timestamp']).date()
        prior=[p for p in context.get('dtv',{}).get('history',[]) if str(p['date'])[:10]<quote_day.isoformat()]
        previous=max(prior,key=lambda p:p['date']) if prior else None
        high=float(quote['ohlc']['high']);low=float(quote['ohlc']['low'])
        atr=float(previous['atr14']) if previous else 0
        if (all(isfinite(x) for x in (high,low,atr)) and high>=low>0 and atr>0
                and (quote_day-timestamp(previous['date']).date()).days<=7):
            data['values']['daily_atr_utilization_pct']=100*(high-low)/atr
    except (KeyError,TypeError,ValueError):
        pass  # Incomplete provenance stays UNKNOWN.
    if not isinstance(vix,(int,float)) or not isfinite(vix) or vix<=0:vix=None
    from .market_analytics import collect
    data['analytics']=collect(kite,context,basket,now,repo,account)
    from .regime import classify
    result=evaluate(data,basket,context['market_session'],now,vix)
    result['confirmed_regime']=classify(data,data['analytics'],now)
    from .probability import NiftyProbabilityEngine
    result['probability']=NiftyProbabilityEngine().evaluate_market(context,result)
    return result
