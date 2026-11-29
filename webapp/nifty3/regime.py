"""Completed-candle regime gate. A score cannot override missing evidence."""
from datetime import datetime,timedelta
from math import isfinite


def classify(evidence,analytics,now):
    unknown=lambda reason:dict(market_regime='UNKNOWN',entry_allowed=False,reasons=[reason],calculated_at=now.isoformat(),valid_until=(now+timedelta(seconds=15)).isoformat())
    v=evidence.get('values') or {};f=analytics.get('futures') or {};iv=analytics.get('expiry_iv') or {}
    try:
        if evidence.get('issues'):return unknown('Indicator history quality is incomplete')
        if not timedelta(0)<=now-datetime.fromisoformat(evidence['asof'])<=timedelta(minutes=30):return unknown('Completed trend candles are stale')
        if f['quality']!='LIVE' or iv['quality']!='LIVE':return unknown('Live futures and expiry IV are required')
        if any(not 0<=(now-datetime.fromisoformat(x['asof'])).total_seconds()<=15 for x in (f,iv)):return unknown('Futures or IV observation is stale')
        adx=v['adx14'];change=iv['change_15m'];ema=v['ema_confirmation'];closes=f['confirmation_closes']
        if len(ema)!=2 or len(closes)!=2 or not all(isfinite(float(x)) for x in [adx,change,f['vwap'],*closes,*[n for pair in ema for n in pair]]):return unknown('Two completed confirmation candles and IV history required')
        bullish=all(a>b for a,b in ema) and all(x>f['vwap'] for x in closes) and v['price_structure']=='HIGHER_LOWS'
        bearish=all(a<b for a,b in ema) and all(x<f['vwap'] for x in closes) and v['price_structure']=='LOWER_HIGHS'
        regime='UNKNOWN'
        if change>1:regime='VOLATILITY_EXPANSION'
        elif bullish:regime='STRONG_BULLISH' if adx>=25 or f['regime']=='BULLISH_BREAKOUT' else 'MILD_BULLISH'
        elif bearish:regime='STRONG_BEARISH' if adx>=25 or f['regime']=='BEARISH_BREAKDOWN' else 'MILD_BEARISH'
        elif adx<20 and f['regime']=='INSIDE_RANGE' and abs(change)<=.25 and all(abs(a/b-1)<=.001 for a,b in ema):regime='SIDEWAYS'
        allowed=regime in {'SIDEWAYS','MILD_BULLISH','MILD_BEARISH'}
        return dict(market_regime=regime,entry_allowed=allowed,reasons=[] if allowed else ['Strong trend, volatility expansion or conflicting evidence: NO TRADE'],
                    calculated_at=now.isoformat(),valid_until=(now+timedelta(seconds=15)).isoformat(),adx14=adx,
                    atm_iv_pct=iv['atm_iv'])
    except (KeyError,TypeError,ValueError,ZeroDivisionError):return unknown('Missing verified ADX, EMA20/50, futures structure or expiry IV')
