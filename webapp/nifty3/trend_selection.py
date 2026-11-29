"""One outward 100-point adjustment; never chase or reprice existing orders."""
from datetime import datetime


def adjustment(trend,now):
    result=dict(PE=0,CE=0,regime='UNVERIFIED',reason='Trend unavailable; configured OTM distances retained.')
    if not trend:return result
    try:
        start=datetime.fromisoformat(trend['calculated_at']);end=datetime.fromisoformat(trend['valid_until'])
        if not start<=now<=end:return {**result,'reason':'Trend expired; configured OTM distances retained.'}
    except (KeyError,ValueError,TypeError):return result
    regime=trend.get('market_regime','UNVERIFIED')
    if regime in {'STRONG BULL','BULL DEVELOPING','MILD_BULLISH','STRONG_BULLISH'}:
        return dict(PE=0,CE=100,regime=regime,reason='Bullish trend: CE short and hedge moved 100 points outward. Existing vetoes remain.')
    if regime in {'STRONG BEAR','BEAR DEVELOPING','MILD_BEARISH','STRONG_BEARISH'}:
        return dict(PE=100,CE=0,regime=regime,reason='Bearish trend: PE short and hedge moved 100 points outward. Existing vetoes remain.')
    return {**result,'regime':regime,'reason':'No verified directional adjustment; configured OTM distances retained.'}
