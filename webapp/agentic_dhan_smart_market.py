"""Read-only, completed-candle confirmation using existing DTV maths/transport.

Index volume is never synthesized: index candidates remain unverified until a
basis-aware futures VWAP source is supplied. No changes to TRADE calculations.
"""
from datetime import timedelta
from math import isfinite
from app_time import to_ist
from nifty_options_engine.directional_market import historical
from nifty_options_engine.directional_trend import completed_candles, daily_indicators, settings
from agentic_dhan_smart_entry import fresh


def price_confirmation(raw, now, option_type, futures_raw=None):
    now = to_ist(now)
    bars = completed_candles(raw,now,'5minute')
    today = [b for b in bars if b['date'].date()==now.date()]
    start = now.replace(hour=9,minute=15,second=0,microsecond=0)
    expected = [start+timedelta(minutes=5*i) for i in range(int((now-start).total_seconds()//300))]
    if len(today)<5 or [b['date'] for b in today] != expected:
        raise ValueError('Incomplete session candles')
    # Reuse Wilder ADX/DMI calculations; never treat their intraday ER fields as daily ER.
    indicators = daily_indicators(bars,settings({}))[-1]
    volume_bars=today
    if futures_raw is not None:
        volume_bars=[b for b in completed_candles(futures_raw,now,'5minute') if b['date'].date()==now.date()]
        if [b['date'] for b in volume_bars]!=[b['date'] for b in today]:
            raise ValueError('Spot/futures candle timestamps do not align')
    weighted=volume=0.; points=[]
    for b,volume_bar in zip(today,volume_bars):
        v=float(volume_bar['volume'])
        if not isfinite(v) or v<0: raise ValueError('Invalid traded volume')
        volume+=v; weighted+=(volume_bar['high']+volume_bar['low']+volume_bar['close'])/3*v
        if volume<=0: raise ValueError('VWAP unavailable')
        basis=volume_bar['close']-b['close'] if futures_raw is not None else 0.
        points.append(dict(at=b['date'].isoformat(),close=b['close'],vwap=weighted/volume-basis,basis=basis))
    high=max(b['high'] for b in today[:3]);low=min(b['low'] for b in today[:3])
    a,b,c=today[-3:];vwap=points[-1]['vwap']; ce=option_type=='CE'
    weakening=c['close']<b['close']<a['close'] and c['high']<=b['high']
    improving=c['close']>b['close']>a['close'] and c['low']>=b['low']
    # Rejection/recovery may touch OR or prior VWAP, followed by two completed candles.
    reference=max(high,points[-3]['vwap']) if ce else min(low,points[-3]['vwap'])
    rejected=a['high']>=reference and a['close']<reference
    recovered=a['low']<=reference and a['close']>reference
    complete_15=[today[i:i+3] for i in range(0,len(today)-2,3)]
    trend15=len(complete_15)>=2 and ((complete_15[-1][-1]['close']<complete_15[-2][-1]['close']) if ce else (complete_15[-1][-1]['close']>complete_15[-2][-1]['close']))
    return dict(adx14=indicators['adx14'],plus_di=indicators['plus_di'],minus_di=indicators['minus_di'],
                market_at=(c['date']+timedelta(minutes=5)).isoformat(),
                vwap_confirmed=(c['close']<vwap and b['close']<points[-2]['vwap']) if ce else (c['close']>vwap and b['close']>points[-2]['vwap']),
                structure_confirmed=weakening if ce else improving, opening_range_confirmed=rejected if ce else recovered,
                trend_15m_confirmed=trend15, opening_high=high,opening_low=low,chart=points,
                signal_at=a['date'].isoformat())


def volatility_confirmation(raw, now, daily_atr):
    """Initial conservative research veto: session range <= 1.5 daily ATR.

    No claim of optimized thresholds. Missing/stale daily provenance is separately
    rejected by the caller; existing shared DTV parameters are unchanged.
    """
    atr=float(daily_atr)
    if not isfinite(atr) or atr<=0:return False
    bars=[b for b in completed_candles(raw,now,'5minute') if b['date'].date()==to_ist(now).date()]
    return bool(bars) and max(b['high'] for b in bars)-min(b['low'] for b in bars)<=1.5*atr


def breadth(quotes, symbols, now):
    advancing=declining=valid=0
    for symbol in set(symbols):
        q=quotes.get('NSE:'+symbol) or {}
        if not fresh(q.get('timestamp'),now,60): continue
        try:
            last=float(q['last_price']); close=float(q['ohlc']['close'])
            if not all(isfinite(v) and v>0 for v in (last,close)):continue
        except (KeyError,ValueError,TypeError):continue
        valid+=1;advancing+=last>close;declining+=last<close
    return dict(breadth=advancing/(advancing+declining) if advancing+declining else None,
                breadth_coverage=valid/len(set(symbols)) if symbols else 0,
                breadth_at=to_ist(now).isoformat(),constituents_valid=valid,constituents_total=len(set(symbols)))


def collect(adapter, row, now, config=None):
    """Unknown portfolio/event/closing integration stays explicit, never PASS by default."""
    preview,checks=adapter.review(row)
    evidence=dict(gates={},scores={},sector=None,checks=checks,
                  required_margin=preview.get('final_margin'),max_loss=None,potential_net_credit=None,
                  quote_at=preview.get('short_quote_timestamp'), dtv=(preview.get('dtv_decision') or {}).get('decision'))
    try:
        fees=float(preview['estimated_fees'])
        evidence.update(max_loss=float(preview['max_loss'])+fees,potential_net_credit=float(preview['max_profit'])-fees)
    except (KeyError,ValueError,TypeError):pass
    status={c.get('name'):c.get('status') for c in checks}
    # WARNING is advisory for the manual ticket, not approval for automation.
    evidence['gates'].update(hedge=bool(preview.get('hedge_symbol')) and status.get('Selected protective BUY')=='PASS',
                             max_loss=status.get('Defined/covered risk')=='PASS',
                             events=status.get('Earnings blackout')=='PASS',
                             liquidity=preview.get('liquidity_status')=='PASS',
                             margin=status.get('Margin and funds')=='PASS')
    # Typed server evidence replaces advisory manual checks for automation.
    protected_keys=('contracts','hedge','capital','margin','liquidity','slippage','max_loss','pending_orders','account_loss_budget')
    evidence['gates'].update({key:False for key in protected_keys})
    try:
        risk=adapter.risk_evidence(preview,now)
        evidence['gates'].update(risk.get('gates') or {})
        evidence.update({k:v for k,v in risk.items() if k!='gates'})
    except Exception as exc:
        evidence['risk_error']='Risk evidence unavailable: '+type(exc).__name__
    symbol=row['symbol']
    from sector_income import SECTOR_INCOME_UNIVERSE
    sectors=[key for key,values in SECTOR_INCOME_UNIVERSE.items() if symbol in values]
    if len(sectors)==1:
        evidence['sector']=sectors[0]
        symbols=SECTOR_INCOME_UNIVERSE[sectors[0]]
        evidence.update(breadth(adapter.client.quote(['NSE:'+s for s in symbols]),symbols,now))
    master=adapter.client.instruments('NSE')
    is_index=symbol in {'NIFTY','NIFTY 50'}
    instrument=next((i for i in master if
                    (i.get('tradingsymbol')=='NIFTY 50' if is_index else i.get('tradingsymbol')==symbol and i.get('instrument_type')=='EQ')),None)
    if instrument:
        raw=historical(adapter.client,instrument['instrument_token'],to_ist(now)-timedelta(days=7),now,'5minute')
        futures_raw=None
        if is_index:
            futures=[i for i in adapter.client.instruments('NFO') if i.get('name')=='NIFTY' and i.get('instrument_type')=='FUT'
                     and str(i.get('expiry',''))[:10]>to_ist(now).date().isoformat()]
            futures=sorted(futures,key=lambda i:str(i['expiry']))[:2]
            quotes=adapter.client.quote(['NFO:'+i['tradingsymbol'] for i in futures])
            liquid=[]
            for contract in futures:
                quote=quotes.get('NFO:'+contract['tradingsymbol']) or {}
                if not fresh(quote.get('timestamp'),now,15):continue
                try:
                    volume=float(quote['volume']);bid=float(quote['depth']['buy'][0]['price']);ask=float(quote['depth']['sell'][0]['price'])
                    if isfinite(volume) and volume>0 and 0<bid<=ask and (ask-bid)/bid<=.002:
                        liquid.append((volume,contract))
                except (KeyError,ValueError,TypeError,IndexError):continue
            if not liquid:raise ValueError('Fresh liquid NIFTY futures unavailable')
            future=max(liquid,key=lambda item:item[0])[1]
            futures_raw=historical(adapter.client,future['instrument_token'],to_ist(now)-timedelta(days=7),now,'5minute')
            evidence['vwap_source']=future['tradingsymbol']+'; contemporaneous futures-minus-spot basis adjustment'
        evidence.update(price_confirmation(raw,now,row['option_type'],futures_raw=futures_raw))
    stock=(preview.get('dtv') or {}).get('stock') or {}
    evidence['smart_reversal']=stock.get('smart_reversal') or {}
    sector=(preview.get('dtv') or {}).get('sector') or {}
    evidence.update(er5=stock.get('er5'),er10=stock.get('er10'),atr_pct=stock.get('atr_pct'),
                    gap_pct=(stock.get('intraday') or {}).get('gap_pct'))
    from nifty_options_engine.market_session import get_nse_market_session
    last_day=get_nse_market_session(to_ist(now)).get('last_trading_date')
    daily_fresh=bool(last_day) and str(stock.get('data_asof',''))[:10]==last_day and fresh(stock.get('calculated_at'),now,60)
    evidence['volatility_ok']=bool(instrument) and daily_fresh and volatility_confirmation(raw,now,stock.get('atr14') or 0)
    evidence['sector_confirmed']=sector.get(row['option_type'].lower()+'_status')=='ALLOW' and fresh(sector.get('calculated_at'),now,60)
    entry_fields=('vwap_confirmed','structure_confirmed','opening_range_confirmed')
    evidence['scores']['entry_confirmation']=sum(evidence.get(k) is True for k in entry_fields)/3*100
    evidence['scores']['trend_breadth']=sum((evidence.get('dtv')=='ALLOW',evidence.get('sector_confirmed') is True,evidence.get('trend_15m_confirmed') is True))/3*100
    profit,loss=evidence.get('potential_net_credit'),evidence.get('max_loss')
    if profit is not None and loss is not None and isfinite(profit) and isfinite(loss) and profit>0 and loss>0:
        evidence['credit_risk_ratio']=profit/loss
        # Research normalization: credit/risk >= 0.5 earns the full component.
        evidence['scores']['risk_adjusted_credit']=min(100.,profit/loss*200)
    evidence['scores']['execution_quality']=100. if evidence['gates'].get('liquidity') else 0.
    evidence['scores']['event_overnight']=100. if evidence['gates'].get('events') else 0.
    if (config or {}).get('smart_reversal_enabled'):
        from smart_reversal_engine import evaluate
        hourly=historical(adapter.client,instrument['instrument_token'],to_ist(now)-timedelta(days=60),now,'60minute') if instrument else []
        evidence['sre']=evaluate(hourly,evidence.get('smart_reversal') or {},evidence,now,row['option_type'])
        if instrument:
            from smart_reversal import oscillator_series
            evidence['sre']['five_history']=oscillator_series(completed_candles(raw,now,'5minute'))[-1500:]
    evidence['integration_status']='Portfolio/event/correlation and closing handoff certification pending; dry-run only.'
    return evidence
