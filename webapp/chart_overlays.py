"""Research overlays on completed candles; never an order or eligibility service.

Hull formula follows the supplied Hull Suite by InSilico. Wheel technical
filters follow the supplied Wheel Trader Smart V5.1; portfolio assumptions and
the hardcoded holiday/expiry list are deliberately not execution authority.
"""
import math


def pine_ema(values, period):
    result=[]; previous=None
    for value in values:
        if value is not None:
            previous=value if previous is None else previous+(value-previous)*2/(period+1)
        result.append(previous)
    return result


def wma(values, period):
    period=max(1,int(period)); result=[]
    for i in range(len(values)):
        window=values[max(0,i-period+1):i+1]
        result.append(sum((j+1)*v for j,v in enumerate(window))/(period*(period+1)/2)
                      if len(window)==period and None not in window else None)
    return result


def hull(values, length=55):
    half=wma(values,length//2); full=wma(values,length)
    return wma([2*a-b if a is not None and b is not None else None for a,b in zip(half,full)],int(math.sqrt(length)+0.5))


class ConfirmedPivots:
    """Pivots require three completed bars on each side. No endpoint guesses."""
    def __init__(self, bars, spacing=3):
        self.bars=bars; self.symbol='Chart'; self.interval='selected'; self.peak_data=[]
        for i in range(spacing,len(bars)-spacing):
            neighbours=bars[i-spacing:i]+bars[i+1:i+spacing+1]
            high=all(bars[i]['high']>b['high'] for b in neighbours)
            low=all(bars[i]['low']<b['low'] for b in neighbours)
            if high==low:continue  # Ambiguous outside bar or no pivot.
            self.peak_data.append((i,bars[i]['high' if high else 'low'],int(high)))
        self.peak_type=[p[2] for p in self.peak_data]
    def get_pattern_x_y(self, indexes):
        return [self.peak_data[i][0] for i in indexes],[self.peak_data[i][1] for i in indexes]
    def get_index_x(self, indexes):
        return [self.bars[i]['time'] for i in indexes]


def harmonics(bars):
    from chart_harmonics_vendor.ratios import matches
    # Bound matrix search to the displayed window. Confirmation timestamp is
    # separate from D: hindsight patterns must never masquerade as entry signals.
    bars=bars[-500:]; pivots=ConfirmedPivots(bars)
    patterns=[]
    for i in range(4,len(pivots.peak_data)):
        window=pivots.peak_data[i-4:i+1]
        prices=[p[1] for p in window]; d=window[-1][0]
        for name in matches(prices):
            patterns.append(dict(name=name,bullish=prices[-1]<prices[-2],
                points=[dict(time=bars[j]['time'],value=float(v)) for j,v,_ in window],
                confirmed_at=bars[d+3]['time']))
    return sorted(patterns,key=lambda p:p['confirmed_at'])[-12:]


def overlays(candles, atr, rsi, enabled, *, limit=500):
    result=dict(lines=[],patterns=[],messages=[])
    if not candles:return result
    closes=[b['close'] for b in candles]
    def line(name,values,color):
        result['lines'].append(dict(name=name,color=color,data=[dict(time=b['time'],value=v) for b,v in zip(candles,values) if v is not None][-limit:]))
    if enabled.get('hull'):
        values=hull(closes); line('Hull 55',values,'#35cba4'); line('Hull lag 2',[None,None]+values[:-2],'#d7a663')
        result['messages'].append('Hull Suite: HMA 55, close, current timeframe; band edges shown. Higher-timeframe mode and alerts are not enabled.')
    if enabled.get('wheel'):
        fast=pine_ema(closes,20); slow=pine_ema(closes,200)
        line('Wheel EMA20',fast,'#e8a74f'); line('Wheel EMA200',slow,'#55b4f1')
        slopes=[None if i<10 else v-slow[i-10] for i,v in enumerate(slow)]
        slope=pine_ema(slopes,3)[-1]
        regime='UNAVAILABLE' if len(closes)<200 else 'BULL' if closes[-1]>slow[-1] and slope>=0 else 'BEAR' if closes[-1]<slow[-1] else 'NEUTRAL'
        knife=bool(atr and len(fast)>5 and (fast[-1]-fast[-6])/atr<-.7)
        breakdown=bool(atr and len(candles)>10 and closes[-1]<min(b['low'] for b in candles[-11:-1]) and candles[-1]['high']-candles[-1]['low']>1.2*atr)
        result['messages'].append(f'Wheel technical filters: regime {regime}; RSI14 {rsi}; falling knife {knife}; breakdown {breakdown}. WAIT: holdings, cash and earnings are unverified. No strike or trade approval is implied.')
    if enabled.get('harmonics'):
        result['patterns']=harmonics(candles)
        result['messages'].append(f'Harmonics: {len(result["patterns"])} confirmed XABCD patterns (latest 12). Adapted MIT HarmonicPatterns ratios, 3% tolerance, three-bar pivot confirmation. Different from reees Pine scoring; no win-rate or entry claim.')
    return result
