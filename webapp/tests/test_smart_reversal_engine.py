from datetime import datetime,timedelta
import pytest
from smart_reversal_engine import completed_hourly,evaluate
from nifty_options_engine.market_session import get_nse_market_session
from agentic_dhan_smart_entry import MANDATORY

NOW=datetime.fromisoformat('2026-11-18T10:15:00+05:30')


def fixture():
    bars=[]
    for offset in range(40,0,-1):
        day=NOW-timedelta(days=offset)
        if get_nse_market_session(day).get('open_time')!='09:15':continue
        for hour in range(6):
            close=100+len(bars)*.1
            bars.append(dict(date=day.replace(hour=9+hour,minute=15),open=close-.05,high=close+.2,low=close-.2,close=close))
    prior=bars[-1]['close']
    bars.append(dict(date=NOW.replace(hour=9),open=prior+.1,high=prior+.25,low=prior-.6,close=prior-.4))
    daily=dict(valid=True,asof='2026-11-17T09:15:00+05:30')
    confirm=dict(dtv='ALLOW',vwap_confirmed=True,structure_confirmed=True,opening_range_confirmed=True,
                 trend_15m_confirmed=True,market_at=NOW.isoformat(),breadth=.3,breadth_coverage=1,
                 breadth_at=NOW.isoformat(),sector_confirmed=True,gates={k:True for k in MANDATORY})
    return bars,daily,confirm


def test_confirmed_setup_is_research_only():
    bars,daily,c=fixture();result=evaluate(bars,daily,c,NOW,'CE')
    assert result['status']=='CONFIRMED',result
    assert result['score']==100 and result['dry_run']
    assert result['crossing_age']==0


@pytest.mark.parametrize('gate',MANDATORY)
def test_each_risk_gate_blocks_confirmation(gate):
    bars,daily,c=fixture();c['gates'][gate]=False
    assert evaluate(bars,daily,c,NOW,'CE')['status']!='CONFIRMED'


def test_dtv_cannot_be_overridden_by_score():
    bars,daily,c=fixture();c['dtv']='BLOCK'
    result=evaluate(bars,daily,c,NOW,'CE')
    assert result['status']=='BLOCK' and result['score']>=80


def test_incomplete_and_shortened_candles_excluded():
    bars,daily,c=fixture();base=evaluate(bars,daily,c,NOW,'CE')
    extra={**bars[-1],'date':NOW,'close':10000,'high':10001}
    assert evaluate(bars+[extra],daily,c,NOW,'CE')==base
    short={**bars[-1],'date':NOW.replace(hour=15)}
    assert completed_hourly([short],NOW.replace(hour=16))==[]


def test_stale_daily_breadth_and_hourly_data_block():
    bars,daily,c=fixture();c['breadth_at']=(NOW-timedelta(minutes=2)).isoformat()
    assert evaluate(bars,daily,c,NOW,'CE')['status']!='CONFIRMED'
    assert evaluate(bars[:-1],daily,c,NOW,'CE')['status']=='WAIT'
    daily['asof']='2026-11-16T09:15:00+05:30'
    assert evaluate(bars,daily,c,NOW,'CE')['status']!='CONFIRMED'


def test_mirrored_put_recovery_and_bear_veto():
    bars,daily,c=fixture()
    mirrored=[{**b,'open':300-b['open'],'close':300-b['close'],'high':300-b['low'],'low':300-b['high']} for b in bars]
    c['breadth']=.7
    assert evaluate(mirrored,daily,c,NOW,'PE')['status']=='CONFIRMED'
    c['dtv']='BLOCK'
    assert evaluate(mirrored,daily,c,NOW,'PE')['status']=='BLOCK'


def test_opt_in_does_not_enable_order_execution():
    from agentic_dhan_config import form_policy
    from agentic_dhan_smart_entry import decide
    from test_agentic_dhan_smart_entry import sample,NOW as decision_now
    cfg=form_policy({'agentic_smart_reversal_enabled':['yes']})
    assert cfg['smart_reversal_enabled'] and cfg['smart_entry_dry_run']
    row,evidence=sample()
    assert decide(row,evidence,decision_now,cfg)['decision']=='WAIT'
