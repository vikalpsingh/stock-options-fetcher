"""Shared underlying-stock RSI/Williams research snapshot; no order authority.

Uses completed daily OHLC only. Intraday confirmation and portfolio gates remain
external; daily oscillators cannot produce GREEN or bypass an existing DTV veto.
"""
from datetime import datetime, timedelta
from html import escape
from math import isfinite
from app_time import to_ist
from nifty_options_engine.market_session import get_nse_market_session
from nifty_options_engine.directional_trend import completed_candles, wilder


def oscillator_series(bars, period=14):
    closes=[b['close'] for b in bars]
    gains=[max(b-a,0) for a,b in zip(closes,closes[1:])]
    losses=[max(a-b,0) for a,b in zip(closes,closes[1:])]
    avg_gain=wilder(gains,period);avg_loss=wilder(losses,period)
    out=[]
    for i,b in enumerate(bars):
        rsi=wr=None
        if i>=period:
            gain,loss=avg_gain[i-1],avg_loss[i-1]
            rsi=50. if gain==loss==0 else 100. if loss==0 else 100-100/(1+gain/loss)
        if i>=period-1:
            window=bars[i-period+1:i+1]
            high=max(x['high'] for x in window);low=min(x['low'] for x in window)
            if high>low:wr=-100*(high-b['close'])/(high-low)
        out.append(dict(at=b['date'].isoformat(),close=b['close'],rsi14=rsi,williams_r14=wr))
    return out


def snapshot(raw, now, source='Underlying daily OHLC'):
    invalid=dict(valid=False,decision='WAIT',ce='NO TRADE',pe='NO TRADE',rsi14=None,williams_r14=None,
                 source=source,timeframe='Daily · completed',reason='Underlying history unavailable',history=[])
    try:
        now=to_ist(now)
        # Shared daily normalizer uses 15:35. Apply the actual exchange close too
        # so today's equity candle cannot be admitted before the configured session ends.
        filtered=[]
        for item in raw:
            stamp=to_ist(item['date'] if isinstance(item['date'],datetime) else datetime.fromisoformat(str(item['date'])))
            session=get_nse_market_session(stamp.replace(hour=12,minute=0))
            if not session.get('close_time'):continue
            end=datetime.fromisoformat(stamp.date().isoformat()+'T'+session['close_time']).replace(tzinfo=stamp.tzinfo)
            if end<=now:filtered.append(item)
        bars=completed_candles(filtered,now,'day')
        if len(bars)<100:
            invalid['reason']='At least 100 completed underlying daily candles required';return invalid
        series=oscillator_series(bars);current,previous=series[-1],series[-2]
        expected=get_nse_market_session(now).get('last_trading_date')
        if bars[-1]['date'].date().isoformat()!=expected:
            invalid['reason']='Daily stock candle is stale; refresh required';return invalid
        if current['williams_r14'] is None or previous['williams_r14'] is None:
            invalid['reason']='Williams %R invalid: zero rolling high-low range';return invalid
        recent=series[-5:]
        ce_rsi=max(p['rsi14'] for p in recent)>=70 and current['rsi14']<previous['rsi14']
        pe_rsi=min(p['rsi14'] for p in recent)<=30 and current['rsi14']>previous['rsi14']
        def crossing(level,up):
            for age in range(3):
                a,b=series[-2-age]['williams_r14'],series[-1-age]['williams_r14']
                if a is not None and b is not None and ((a<=level<b) if up else (a>=level>b)):
                    return age
            return None
        ce_age,pe_age=crossing(-20,False),crossing(-80,True)
        wr=current['williams_r14'];rsi=current['rsi14']
        ce_watch=rsi>=65 or wr>=-20 or (ce_rsi and ce_age is not None and wr<-20)
        pe_watch=rsi<=35 or wr<=-80 or (pe_rsi and pe_age is not None and wr>-80)
        return dict(valid=True,decision='WAIT',ce='WATCH' if ce_watch else 'NO SIGNAL',pe='WATCH' if pe_watch else 'NO SIGNAL',
                    rsi14=round(rsi,2),previous_rsi14=round(previous['rsi14'],2),rsi_slope=round(rsi-previous['rsi14'],2),
                    williams_r14=round(wr,2),previous_williams_r14=round(previous['williams_r14'],2),
                    williams_zone='OVERBOUGHT' if wr>=-20 else 'OVERSOLD' if wr<=-80 else 'MIDDLE RANGE',
                    ce_reversal_watch=bool(ce_rsi and ce_age is not None and wr<-20),
                    pe_reversal_watch=bool(pe_rsi and pe_age is not None and wr>-80),
                    ce_cross_age=ce_age,pe_cross_age=pe_age,
                    change_20_sessions_pct=round((bars[-1]['close']/bars[-21]['close']-1)*100,2),
                    high_20=max(b['high'] for b in bars[-20:]),low_20=min(b['low'] for b in bars[-20:]),
                    source=source,timeframe='Daily · completed',asof=current['at'],history=series[-126:],
                    reason='Daily context only. Await 60-minute reversal, 5-minute confirmation and all DTV/risk checks.')
    except (ValueError,TypeError,KeyError,IndexError,OverflowError):return invalid


def yahoo_snapshot(result, now):
    """Use consistent raw OHLC (never adjusted close mixed with raw high/low)."""
    quote=((result.get('indicators') or {}).get('quote') or [{}])[0]
    bars=[]
    for i,stamp in enumerate(result.get('timestamp') or []):
        try:
            values={key:float(quote[key][i]) for key in ('open','high','low','close')}
            if not all(isfinite(v) for v in values.values()):continue
            bars.append(dict(date=datetime.fromtimestamp(stamp,to_ist(now).tzinfo),**values))
        except (IndexError,KeyError,ValueError,TypeError):continue
    return snapshot(bars,now,'Yahoo underlying daily OHLC · informational')


def compact_html(data):
    e=lambda v:escape(str(v),quote=True)
    data=data or {}
    if not data.get('valid'):
        return '<small>Williams %R(14): UNAVAILABLE · '+e(data.get('reason','Refresh underlying history'))+'</small>'
    return ('<div class="sre-stock" style="padding:7px;border-left:3px solid #b78a2d;background:#fff9ed;color:#604b20">'
            '<b>Williams %R(14): '+e(data['williams_r14'])+'</b> · '+e(data['williams_zone'])+
            '<small>RSI(14) '+e(data['rsi14'])+' · CE '+e(data['ce'])+' / PE '+e(data['pe'])+' · WAIT</small>'+
            '<small>'+e(data['timeframe'])+' · '+e(data.get('asof',''))+'</small>'+
            '<details><summary>Signal context</summary><small>'+e(data['source'])+' · '+e(data['reason'])+'</small></details></div>')
