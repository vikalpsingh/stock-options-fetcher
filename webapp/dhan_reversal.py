"""Read-only DHAN underlying evidence; never an order approval or broker writer."""
from datetime import timedelta
from html import escape

from app_time import to_ist
from agentic_dhan_smart_market import price_confirmation
from nifty_options_engine.directional_market import historical
from nifty_options_engine.directional_trend import completed_candles
from smart_reversal import oscillator_series, compact_html
from smart_reversal_engine import evaluate
from smart_reversal_charts import render as charts
from trade_directional import decision


def collect(client, symbol, side, now, instruments, context):
    now = to_ist(now)
    result = dict(symbol=symbol, side=side, asof=now.isoformat(), research_only=True,
                  status='WAIT', reasons=[], daily={}, hourly={}, five_history=[])
    try:
        if side not in {'CE', 'PE'} or context.get('symbol') != symbol:
            raise ValueError('Selected underlying/side mismatch')
        matches = [i for i in instruments if i.get('exchange') == 'NSE'
                   and i.get('tradingsymbol') == symbol and i.get('instrument_type') == 'EQ']
        if len(matches) != 1 or not matches[0].get('instrument_token'):
            raise ValueError('Unique underlying equity instrument required')
        token = matches[0]['instrument_token']
        raw = historical(client, token, now-timedelta(days=7), now, '5minute')
        hourly = historical(client, token, now-timedelta(days=60), now, '60minute')
        daily = (context.get('stock') or {}).get('smart_reversal') or {}
        result['daily'] = daily
        result['five_history'] = oscillator_series(completed_candles(raw, now, '5minute'))[-1500:]
        confirmation = price_confirmation(raw, now, side)
        dtv = decision(context, 'SELL', side, now)
        confirmation.update(dtv=dtv['decision'], gates={})
        # DHAN has its own execution review. Do not manufacture portfolio/breadth
        # approval from a successful chart fetch or replace those existing checks.
        setup = evaluate(hourly, daily, confirmation, now, side)
        result.update(status=setup['status'], hourly=setup, confirmation=confirmation,
                      dtv=dtv, reasons=setup['reasons'])
    except Exception as exc:
        # Broker errors may include credentials. Only expose the exception type.
        result['reasons'] = ['Intraday evidence unavailable ('+type(exc).__name__+'); evaluate again.']
    return result


def panel(data, symbol, side, now):
    from agentic_dhan_smart_entry import fresh
    if not data or data.get('symbol') != symbol or data.get('side') != side:
        return '<p class="status">Intraday reversal: evaluate this selected pair to load matching evidence.</p>'
    current = fresh(data.get('asof'), now, 60)
    status = data.get('status', 'WAIT') if current else 'STALE — evaluate again'
    setup = data.get('hourly') or {}
    confirmation = data.get('confirmation') or {}
    checks = ' · '.join(label+': '+('confirmed' if confirmation.get(key) is True else 'unverified')
        for key, label in (('vwap_confirmed','VWAP'), ('structure_confirmed','5m structure'),
                           ('opening_range_confirmed','Opening range'), ('trend_15m_confirmed','15m trend')))
    reasons = '; '.join(str(r) for r in data.get('reasons', []))
    return ('<section class="dhan-ticket-card"><h3>Intraday reversal · '+escape(side)+
            '</h3><strong>'+escape(status)+'</strong><p>Research only · '+
            escape(str(data.get('asof', '')))+' · Hourly score '+escape(str(setup.get('score', 'Unavailable')))+
            '/100. Existing order review remains required.</p><p>'+escape(checks)+
            '</p><p>Hourly RSI '+escape(str(setup.get('rsi14','Unavailable')))+
            ' · Williams %R '+escape(str(setup.get('williams_r14','Unavailable')))+
            ' · Intraday ADX '+escape(str(confirmation.get('adx14','Unavailable')))+
            '</p><p>'+escape(reasons)+
            '</p>'+compact_html(data.get('daily'))+
            charts(data.get('daily'), setup, data.get('five_history'))+'</section>')
