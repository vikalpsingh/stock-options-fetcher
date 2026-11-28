"""Deterministic hourly setup and five-minute confirmation. Research only."""
from datetime import datetime,timedelta
from math import isfinite
from app_time import to_ist
from nifty_options_engine.market_session import get_nse_market_session
from nifty_options_engine.directional_trend import wilder
from smart_reversal import oscillator_series


def completed_hourly(raw, now):
    now=to_ist(now);rows={}
    for item in raw:
        at=to_ist(item['date'] if isinstance(item['date'],datetime) else datetime.fromisoformat(str(item['date'])))
        session=get_nse_market_session(at)
        if not session.get('open_time') or not session.get('close_time'):continue
        opened=datetime.fromisoformat(at.date().isoformat()+'T'+session['open_time']).replace(tzinfo=at.tzinfo)
        closed=datetime.fromisoformat(at.date().isoformat()+'T'+session['close_time']).replace(tzinfo=at.tzinfo)
        if at<opened or (at-opened).total_seconds()%3600:raise ValueError('Hourly alignment invalid')
        # Never count the shortened final session candle as a full hour.
        if at+timedelta(hours=1)>min(closed,now):continue
        row={k:float(item[k]) for k in ('open','high','low','close')}
        if not all(isfinite(v) and v>0 for v in row.values()) or not row['low']<=min(row['open'],row['close'])<=max(row['open'],row['close'])<=row['high']:
            raise ValueError('Invalid hourly OHLC')
        row['date']=at
        if at in rows and rows[at]!=row:raise ValueError('Conflicting hourly candle')
        rows[at]=row
    return [rows[k] for k in sorted(rows)]


def evaluate(hourly_raw, daily, confirmation, now, side):
    """Every mandatory check is independent of score. Never returns order payloads."""
    result=dict(status='WAIT',score=0,side=side,dry_run=True,reasons=[],history=[])
    try:
        now=to_ist(now)
        if side not in {'CE','PE'}:raise ValueError('Invalid side')
        bars=completed_hourly(hourly_raw,now)
        if len(bars)<100:raise ValueError('100 completed hourly candles required')
        last=bars[-1];end=last['date']+timedelta(hours=1)
        if end.date()!=now.date() or not 0<=(now-end).total_seconds()<3600:
            raise ValueError('Completed hourly setup stale/unavailable')
        # Reject missing full hours within the current session.
        todays=[b for b in bars if b['date'].date()==now.date()]
        opened=datetime.fromisoformat(now.date().isoformat()+'T'+get_nse_market_session(now)['open_time']).replace(tzinfo=now.tzinfo)
        expected=[opened+timedelta(hours=i) for i in range(int((now-opened).total_seconds()//3600))]
        if [b['date'] for b in todays]!=expected:raise ValueError('Hourly session gaps')
        series=oscillator_series(bars);current,previous=series[-1],series[-2]
        if any(p['williams_r14'] is None for p in series[-4:]):raise ValueError('Williams range invalid')
        ce=side=='CE';recent=series[-5:]
        rsi_ok=(max(p['rsi14'] for p in recent)>=70 and current['rsi14']<previous['rsi14']) if ce else (min(p['rsi14'] for p in recent)<=30 and current['rsi14']>previous['rsi14'])
        level=-20 if ce else -80
        ages=[age for age in range(3) if ((series[-2-age]['williams_r14']>=level>series[-1-age]['williams_r14']) if ce else (series[-2-age]['williams_r14']<=level<series[-1-age]['williams_r14']))]
        crossing_age=min(ages) if ages else None
        williams_ok=crossing_age is not None and (current['williams_r14']<level if ce else current['williams_r14']>level)
        tr=[max(b['high']-b['low'],abs(b['high']-a['close']),abs(b['low']-a['close'])) for a,b in zip(bars,bars[1:])]
        atr=wilder(tr,14)[-2]
        reference=max(b['high'] for b in bars[-21:-1]) if ce else min(b['low'] for b in bars[-21:-1])
        price_ok=atr>0 and ((abs(last['high']-reference)<=.5*atr and last['close']<last['open'] and last['close']<bars[-2]['close']) if ce else (abs(last['low']-reference)<=.5*atr and last['close']>last['open'] and last['close']>bars[-2]['close']))
        daily_ok=daily.get('valid') is True and str(daily.get('asof',''))[:10]==get_nse_market_session(now).get('last_trading_date')
        dtv_ok=confirmation.get('dtv')=='ALLOW'
        five_ok=all(confirmation.get(k) is True for k in ('vwap_confirmed','structure_confirmed','opening_range_confirmed','trend_15m_confirmed'))
        from agentic_dhan_smart_entry import fresh,MANDATORY
        five_ok &= fresh(confirmation.get('market_at'),now,330)
        breadth=confirmation.get('breadth');coverage=confirmation.get('breadth_coverage')
        breadth_ok=isinstance(breadth,(float,int)) and not isinstance(breadth,bool) and isfinite(breadth) and 0<=breadth<=1
        breadth_ok &= isinstance(coverage,(float,int)) and not isinstance(coverage,bool) and .8<=coverage<=1
        breadth_ok=bool(breadth_ok and (breadth<=.4 if ce else breadth>=.6) and fresh(confirmation.get('breadth_at'),now,60) and confirmation.get('sector_confirmed') is True)
        economics=all((confirmation.get('gates') or {}).get(k) is True for k in ('liquidity','margin','max_loss','slippage','capital'))
        components={'RSI reversal':15*int(rsi_ok),'Williams reversal':20*int(williams_ok),'Price rejection/recovery':25*int(price_ok),
                    'Timeframe agreement':15*int(daily_ok and dtv_ok and five_ok),'VWAP / breadth':15*int(five_ok and breadth_ok),'Execution economics':10*int(economics)}
        reasons=[]
        for ok,label in ((rsi_ok,'RSI reversal'),(williams_ok,'Williams crossing (3-bar validity)'),(price_ok,'ATR-zone price confirmation'),(daily_ok,'Daily candle provenance'),(dtv_ok,'DTV approval'),(five_ok,'Completed 5-minute confirmation'),(breadth_ok,'Fresh breadth/sector confirmation')):
            if not ok:reasons.append(label+' missing or blocked')
        for key in MANDATORY:
            if (confirmation.get('gates') or {}).get(key) is not True:reasons.append(key+' not verified')
        # The wider Smart Entry gate independently rechecks freshness, ADX and all
        # portfolio controls. A research confirmation never means executable GREEN.
        score=sum(components.values())
        extreme=current['rsi14']>=65 or current['williams_r14']>=-20 if ce else current['rsi14']<=35 or current['williams_r14']<=-80
        status='CONFIRMED' if not reasons and score>=80 else 'WATCH' if extreme or rsi_ok or williams_ok else 'NO TRADE'
        if not dtv_ok:status='BLOCK'
        result.update(status=status,score=score,reasons=reasons,components=components,history=series[-126:],
                      rsi14=round(current['rsi14'],2),williams_r14=round(current['williams_r14'],2),
                      crossing_age=crossing_age,asof=end.isoformat(),atr14=atr,price_reference=reference)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError) as exc:
        result['reasons']=['Hourly evidence unavailable: '+str(exc)]
    return result
