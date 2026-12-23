"""Deterministic research only. No broker or journal dependencies."""


def decide(trend, breadth, m, ic_pass=False):
    daily, frames = trend['daily'], trend['frames']
    hourly, mid, fast = [frames[k]['bias'] for k in ('60minute','15minute','5minute')]
    intraday = mid if mid==fast else 'CONFLICT'
    regime = {'STRONG BULL':'STRONG_BULL','STRONG BEAR':'STRONG_BEAR',
              'BULL DEVELOPING':'MODERATE_BULL','BEAR DEVELOPING':'MODERATE_BEAR',
              'SIDEWAYS':'RANGE_BOUND'}.get(daily.get('market_regime'),'UNCERTAIN')
    if regime=='RANGE_BOUND' and (daily['adx14']>=25 or daily['er10']>.35):
        regime = 'UNCERTAIN'
    if trend['volatility']=='EXPANDING' or m['regime']=='VOLATILITY_EXPANSION':
        regime = 'VOLATILITY_EXPANSION'
    bias = 'BULL' if regime.endswith('BULL') else 'BEAR' if regime.endswith('BEAR') else regime
    side = {'BULL':'PE','BEAR':'CE'}.get(bias)
    missing = 'up' not in breadth or not m.get('iv') or not daily or trend['volatility']=='UNKNOWN'
    missing |= 'MISSING' in (hourly,mid,fast) or m['quality'] not in ('LIVE','HISTORICAL')
    missing |= m.get('session',{}).get('status')=='SESSION_UNKNOWN'
    delta = breadth.get('up',0)-breadth.get('down',0)
    levels = trend['levels']
    low,high = levels.get('Previous day',(None,None))
    invalid = low if side=='PE' else high if side=='CE' else [low,high]
    opening = levels.get('Opening 15m')
    vwap = (m.get('futures_metrics') or {}).get('vwap')
    direction = 1 if side=='PE' else -1
    timing = bool(vwap and m.get('future') and opening and direction*(m['future']-vwap)>0
                  and direction*(m['spot']-opening[0 if side=='PE' else 1])>0)
    ready = bool(side and not missing and hourly==bias and intraday==bias and direction*delta>=10
                 and direction*(daily['plus_di']-daily['minus_di'])>0 and invalid
                 and direction*(m['spot']-invalid)>0 and daily[side.lower()+'_status']!='BLOCK'
                 and m['regime']!='UNSTABLE' and (timing or m['quality']=='HISTORICAL'))
    neutral = bool(bias=='RANGE_BOUND' and not missing and abs(delta)<20 and
                   hourly=='MIXED' and intraday=='MIXED' and m['regime']!='UNSTABLE'
                   and daily['ce_status']==daily['pe_status']=='ALLOW')
    decision = 'SELL_'+side+'_SPREAD' if ready else 'SELL_IRON_CONDOR' if neutral and ic_pass else 'NO_TRADE'
    def status(kind):
        if daily.get(kind.lower()+'_status')=='BLOCK' or side and kind!=side:
            return 'DIRECTIONALLY_UNFAVOURABLE'
        if missing:
            return 'DATA_INCOMPLETE'
        if ready and kind==side or neutral:
            return 'DIRECTIONALLY_ELIGIBLE'
        return 'CONDITIONAL_WATCH'
    risks = []
    if missing:
        risks.append('Missing or stale price, volatility, breadth or candle evidence')
    if regime in ('VOLATILITY_EXPANSION','UNCERTAIN') or m['regime']=='UNSTABLE':
        risks.append('Unstable or unclear regime')
    if side and (hourly!=bias or intraday!=bias):
        risks.append('Timeframes disagree')
    if side and 'up' in breadth and direction*delta<10:
        risks.append('Bank participation does not confirm direction')
    if side and invalid and direction*(m['spot']-invalid)<=0:
        risks.append('Previous session boundary breached')
    if side and not timing:
        risks.append('Futures VWAP or opening range unconfirmed')
    if neutral and not ic_pass:
        risks.append('Condor economics and historical comparison pending')
    risks.extend(['Event coverage unavailable','Depth and margin can change','Expiry loss is not a stop price'])
    confirm = ('Bullish hour, 15m and 5m, future above VWAP, spot above opening low' if side=='PE'
               else 'Bearish hour, 15m and 5m, future below VWAP, spot below opening high' if side=='CE'
               else 'Confirm range, both watch strikes, live depth, net credit and risk' if bias=='RANGE_BOUND'
               else 'Wait for a stable regime and aligned completed candles')
    return dict(primary=decision,regime=regime,positional=bias,intraday=intraday,
                pe=status('PE'),ce=status('CE'),ic='DIRECTIONALLY_ELIGIBLE' if neutral and ic_pass else
                'CONDITIONAL_WATCH' if neutral else 'DATA_INCOMPLETE' if missing else 'NOT_PREFERRED',
                confidence='MODERATE' if decision!='NO_TRADE' else 'LOW',
                reasons=[f'Daily {regime} · hourly {hourly}',f'15m {mid} · 5m {fast}',
                         f'Advancing minus declining weight {delta:+.1f} pp' if 'up' in breadth else 'Weighted participation unavailable'],
                risks=risks[:3],confirmation=confirm,invalidation=invalid)
