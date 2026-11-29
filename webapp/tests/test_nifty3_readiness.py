from datetime import timedelta
from test_nifty3 import NOW
from nifty3.readiness import evaluate,feasibility,indicators


def basket():
    return dict(config={'hedge_width':200,'profit_target':2700,'loss_trigger':5701},target=2700,
        loss_trigger=5701,gross_credit=3185,maximum_profit=2800,target_close_debit=100,reasons=[])


def evidence(**changes):
    values=dict(adx14=15,previous_adx=14,plus_di=20,minus_di=18,di_gap=2,er10=.2,rsi14=50)
    values.update(changes)
    return dict(values=values,asof=(NOW-timedelta(minutes=15)).isoformat(),issues=[])


def test_missing_evidence_never_gets_complete_score():
    r=evaluate(evidence(),basket(),{'status':'MARKET_OPEN'},NOW,16)
    assert r['market_regime']=='RANGE_BOUND'
    assert r['readiness_score'] is None and r['evidence_coverage_pct']==45
    assert not r['execution_permitted']
    assert next(p for p in r['score_breakdown'] if p['name']=='Combined Greeks')['points'] is None
    assert r['configuration']['profit_target']==2700 and r['configuration']['loss_trigger']==5701
    assert r['configuration']['hedge_width']==200


def test_directional_vetoes_and_closed_session():
    r=evaluate(evidence(adx14=36,plus_di=40,minus_di=10,di_gap=30,er10=.7),basket(),{'status':'MARKET_CLOSED'},NOW,16)
    assert r['market_regime']=='STRONG_BULLISH' and r['ce_status']=='BLOCK'
    assert 'ER10 trend veto' in r['market_vetoes'] and r['data_quality']=='HISTORICAL'
    r=evaluate(evidence(adx14=36,plus_di=10,minus_di=40,di_gap=30),basket(),{'status':'MARKET_OPEN'},NOW,16)
    assert r['pe_status']=='BLOCK'


def test_feasibility_and_missing_adx():
    f=feasibility(basket())
    assert round(f['target_capture_pct'],2)==84.77 and f['status']=='HIGHLY_DEMANDING'
    b=basket();b['maximum_profit']=2600
    assert feasibility(b)['status']=='INFEASIBLE'
    r=evaluate(dict(values={},asof=None,issues=[]),b,{'status':'MARKET_OPEN'},NOW)
    assert r['readiness_score'] is None and r['indicators'].get('adx14') is None


def test_completed_fifteen_minute_boundary():
    raw=[dict(date=NOW-timedelta(minutes=10),open=100,high=101,low=99,close=100)]
    assert indicators(raw,NOW)['asof'] is None
    raw[0]['date']=NOW-timedelta(minutes=15)
    assert indicators(raw,NOW)['asof']==raw[0]['date'].isoformat()


def test_bollinger_values_populate_and_squeeze_never_passes():
    data=evidence(bollinger_width=.72,bollinger_percentile=2,bollinger_roc=-1,daily_atr_utilization_pct=70)
    r=evaluate(data,basket(),{'status':'MARKET_CLOSED'},NOW,16)
    bb=next(p for p in r['score_breakdown'] if p['name']=='Bollinger width %')
    assert bb['value']==.72 and bb['status']=='FAIL' and bb['points']==0
    assert r['evidence_coverage_pct']==65
    assert r['decision']=='NO' and 'INCOMPLETE' in r['score_label']
    assert r['readiness_score'] is None
    assert 'Extreme Bollinger squeeze: wait for breakout confirmation' in r['market_vetoes']
    assert 'Missing evidence' in r['decision_summary']


def test_stable_bollinger_and_atr_thresholds():
    r=evaluate(evidence(bollinger_width=1,bollinger_percentile=40,bollinger_roc=-1,daily_atr_utilization_pct=101),basket(),{'status':'MARKET_OPEN'},NOW,16)
    assert next(p for p in r['score_breakdown'] if p['name']=='Bollinger width %')['points']==10
    assert next(p for p in r['score_breakdown'] if p['name']=='Daily ATR utilization %')['status']=='FAIL'
    assert not r['execution_permitted']
