from datetime import datetime,timedelta
from copy import deepcopy
import pytest
from smart_reversal import snapshot,oscillator_series,compact_html,yahoo_snapshot
from nifty_options_engine.market_session import get_nse_market_session

NOW=datetime.fromisoformat('2026-11-18T11:00:00+05:30')


def bars():
    result=[]
    for offset in range(230):
        day=NOW-timedelta(days=230-offset)
        if not get_nse_market_session(day).get('open_time'):continue
        close=100+len(result)*.2
        result.append(dict(date=day.replace(hour=9,minute=15),open=close-.1,high=close+.5,low=close-.5,close=close,volume=100))
    return result


def test_williams_formula_and_wilder_rsi():
    rows=[dict(date=NOW+timedelta(days=i),open=10,high=20,low=0,close=15) for i in range(20)]
    values=oscillator_series(rows)
    assert values[12]['williams_r14'] is None
    assert values[-1]['williams_r14']==-25
    assert values[-1]['rsi14']==50  # Flat series: neutral, not falsely overbought.


def test_extreme_is_watch_not_permission():
    result=snapshot(bars(),NOW)
    assert result['valid'] and result['rsi14']==100
    assert result['ce']=='WATCH' and result['decision']=='WAIT'
    assert not result['ce_reversal_watch']


def test_intraday_and_future_bars_do_not_change_daily_signal():
    raw=bars();baseline=snapshot(raw,NOW)
    extra=dict(date=NOW.replace(hour=9,minute=15),open=1000,high=1001,low=999,close=1000)
    assert snapshot(raw+[extra],NOW)==baseline
    extra['date']=NOW+timedelta(days=1)
    assert snapshot(raw+[extra],NOW)==baseline


def test_zero_range_short_history_and_stale_history():
    raw=bars()
    for item in raw:item.update(open=100,high=100,low=100,close=100)
    assert not snapshot(raw,NOW)['valid']
    assert not snapshot(bars()[-20:],NOW)['valid']
    assert not snapshot(bars()[:-1],NOW)['valid']


def test_reversal_after_rally_is_only_watch():
    raw=bars();raw[-1].update(open=130,high=131,low=125,close=126)
    result=snapshot(raw,NOW)
    assert result['valid'] and result['ce_reversal_watch']
    assert result['ce_cross_age']==0 and result['decision']=='WAIT'
    assert result['previous_williams_r14']>=-20>result['williams_r14']


def test_invalid_ohlc_and_escaped_source():
    raw=bars();raw[-1]['high']=0
    assert not snapshot(raw,NOW)['valid']
    rendered=compact_html(snapshot(bars(),NOW,'<script>bad</script>'))
    assert '<script>' not in rendered and '&lt;script&gt;' in rendered
    assert 'Daily' in rendered and 'WAIT' in rendered


def test_yahoo_uses_raw_close_not_adjusted_close():
    raw=bars()
    result=dict(timestamp=[int(b['date'].timestamp()) for b in raw],indicators={
        'quote':[{key:[b[key] for b in raw] for key in ('open','high','low','close')}],
        'adjclose':[{'adjclose':[1 for b in raw]}]})
    actual=yahoo_snapshot(result,NOW)
    assert actual['williams_r14']==snapshot(raw,NOW)['williams_r14']
