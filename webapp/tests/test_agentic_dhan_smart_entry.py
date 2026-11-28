from copy import deepcopy
from datetime import datetime, timedelta
import pytest
from agentic_dhan_smart_entry import settings, decide, MANDATORY, WEIGHTS, select
from agentic_dhan_smart_market import breadth

NOW=datetime.fromisoformat('2026-11-16T10:00:00+05:30')


def sample(side='PE'):
    row=dict(eligible=True,option_type=side,symbol='TEST',contract='TESTPE')
    evidence=dict(gates={key:True for key in MANDATORY},scores={key:90 for key in WEIGHTS},
                  dtv='ALLOW',quote_at=NOW.isoformat(),market_at=NOW.isoformat(),breadth_at=NOW.isoformat(),
                  breadth=.7 if side=='PE' else .3,breadth_coverage=1.,vwap_confirmed=True,
                  structure_confirmed=True,opening_range_confirmed=True,trend_15m_confirmed=True,
                  sector_confirmed=True,volatility_ok=True,adx14=20,plus_di=30,minus_di=20,
                  required_margin=200000,potential_net_credit=21000,max_loss=40000)
    return row,evidence


def test_defaults_and_ready_are_research_only():
    cfg=settings({'smart_entry_dry_run':False})
    assert cfg['smart_entry_dry_run'] and not cfg['smart_entry_enabled']
    row,e=sample();result=decide(row,e,NOW)
    assert result['decision']=='READY' and result['score']==90 and result['dry_run']
    assert result['next_evaluation'].endswith('10:05:00+05:30')


@pytest.mark.parametrize('key',MANDATORY)
def test_every_mandatory_gate_fail_closed(key):
    row,e=sample();e['gates'].pop(key)
    assert decide(row,e,NOW)['decision']=='WAIT'


@pytest.mark.parametrize('side,plus,minus',[('CE',40,10),('PE',10,40)])
def test_strong_opposing_market(side,plus,minus):
    row,e=sample(side);e.update(adx14=35,plus_di=plus,minus_di=minus)
    assert 'Strong opposing intraday momentum' in decide(row,e,NOW)['reasons']


@pytest.mark.parametrize('key',['vwap_confirmed','structure_confirmed','opening_range_confirmed','trend_15m_confirmed','sector_confirmed','volatility_ok'])
def test_false_breakout_missing_confirmation_and_conflict(key):
    row,e=sample();e[key]=False
    assert decide(row,e,NOW)['decision']=='WAIT'


@pytest.mark.parametrize('key',['quote_at','market_at','breadth_at'])
@pytest.mark.parametrize('delta',[-3600,60])
def test_stale_and_future_data(key,delta):
    row,e=sample();e[key]=(NOW+timedelta(seconds=delta)).isoformat()
    assert decide(row,e,NOW)['decision']=='WAIT'


def test_unattainable_target_no_forced_trade_and_invalid_numbers():
    row,e=sample();e['potential_net_credit']=12000
    assert 'TARGET UNREACHABLE' in decide(row,e,NOW)['reasons']
    assert decide(row,e,NOW.replace(hour=11,minute=20))['decision']=='NO TRADE'
    e['adx14']=float('nan')
    assert decide(row,e,NOW)['decision']=='WAIT'
    with pytest.raises(ValueError):settings({'smart_entry_min_score':float('nan')})
    with pytest.raises(ValueError):settings({'smart_entry_holding_days':6})


def test_rank_quality_not_premium():
    row,e=sample();a=decide(row,e,NOW)
    e=deepcopy(e);e['potential_net_credit']=100000;e['scores']['entry_confirmation']=60
    b=decide(dict(row,contract='HIGH_PREMIUM'),e,NOW)
    assert select([b,a])==a


def test_breadth_coverage_stale_and_flat_quotes():
    q={'NSE:A':dict(timestamp=NOW.isoformat(),last_price=100,ohlc={'close':90}),
       'NSE:B':dict(timestamp=(NOW-timedelta(minutes=2)).isoformat(),last_price=100,ohlc={'close':90})}
    result=breadth(q,['A','B'],NOW)
    assert result['breadth']==1 and result['breadth_coverage']==.5
    q['NSE:A']['ohlc']['close']=100
    assert breadth(q,['A'],NOW)['breadth'] is None


def test_form_config_and_profile_ui():
    from agentic_dhan_config import form_policy
    from agentic_dhan_ui import render_page,setup_section
    cfg=form_policy({'agentic_smart_entry_enabled':['yes'],'agentic_smart_entry_start':['10:15']})
    assert cfg['smart_entry_enabled'] and cfg['smart_entry_start']=='10:15'
    html=render_page('A',cfg).decode()
    assert 'Smart Entry Monitor' in html and 'no new entry orders are sent' in html
    assert 'agentic_smart_entry_enabled' in setup_section('A',{'A':cfg})


def test_completed_candles_ignore_future_and_missing_volume_blocks():
    from agentic_dhan_smart_market import price_confirmation
    # Pure fixtures; no historical-data or broker calls.
    bars=[]
    for day in (12,13,16):
        at=NOW.replace(day=day,hour=9,minute=15)
        for i in range(75 if day!=16 else 10):
            price=100+i*.01
            bars.append(dict(date=at+timedelta(minutes=5*i),open=price,high=price+.2,low=price-.2,close=price+.05,volume=100))
    baseline=price_confirmation(bars,NOW,'PE')
    # The 10:00 candle has not completed. Changing it cannot alter the signal.
    bars[-1].update(open=10000,high=10001,low=9999,close=10000,volume=999999)
    assert price_confirmation(bars,NOW,'PE')==baseline
    assert len(baseline['chart'])==9
    bars[-2]['volume']=None
    with pytest.raises((ValueError,TypeError)):price_confirmation(bars,NOW,'PE')


def test_ready_worker_never_constructs_order_adapter(tmp_path,monkeypatch):
    from agentic_dhan_repository import AgentRepository
    from agentic_dhan_smart_worker import smart_tick
    from types import SimpleNamespace
    a=AgentRepository(tmp_path/'isolated.sqlite')
    a.save_config('A',250000,True,settings={'smart_entry_enabled':True})
    a.set_scheduler('A',True,True,now=NOW)
    row,e=sample()
    monkeypatch.setattr('agentic_dhan_smart_worker.collect',lambda *args:e)
    result=smart_tick(a,'A',lambda _:SimpleNamespace(candidates=lambda:[row]),NOW,lambda:NOW)
    assert result=={'status':'READY','dry_run':True}
    assert a.positions('A','PAPER')==[]


def test_futures_vwap_respects_basis_without_index_volume():
    from agentic_dhan_smart_market import price_confirmation,volatility_confirmation
    bars=[]
    for day in (12,13,16):
        at=NOW.replace(day=day,hour=9,minute=15)
        for i in range(75 if day!=16 else 9):
            bars.append(dict(date=at+timedelta(minutes=5*i),open=100,high=101,low=99,close=100,volume=None))
    futures=[{**b,**{k:b[k]+20 for k in ('open','high','low','close')},'volume':100} for b in bars]
    result=price_confirmation(bars,NOW,'PE',futures_raw=futures)
    assert all(p['vwap']==100 and p['basis']==20 for p in result['chart'])
    assert volatility_confirmation(bars,NOW,2)
    assert not volatility_confirmation(bars,NOW,1)
    assert not volatility_confirmation(bars,NOW,float('nan'))
    with pytest.raises(ValueError):price_confirmation(bars,NOW,'PE',futures_raw=futures[:-1])
