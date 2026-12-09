from datetime import datetime,timedelta
import pytest
from nifty3.probability import NiftyProbabilityEngine,IST,observations,samples,calibration
NOW=datetime(2026,12,7,10,tzinfo=IST)

def history(n):
    start=NOW.date()-timedelta(days=n*2+20);rows=[];day=start;price=20000
    while len(rows)<n:
        if day.weekday()<5:
            price*=1.001
            rows.append(dict(date=day.isoformat(),close=price,adx14=30,plus_di=35,minus_di=10,er10=.6,atr_pct=1))
        day+=timedelta(days=1)
    return rows


def test_weak_history_is_unverified():
    horizons=NiftyProbabilityEngine().estimate_probabilities(history(40),NOW,25000)
    assert all(h['status']=='PROBABILITY_UNVERIFIED' and not h['events'] for h in horizons)


def test_nonoverlapping_and_no_future_leakage():
    from nifty3.probability import regime
    rows=history(400);cutoff=datetime.fromisoformat(rows[200]['date']).replace(hour=10,tzinfo=IST)
    before=observations(rows,cutoff)
    assert len(before)==200
    actual=samples(before,len(before),5,regime(before[-1]))
    assert all(b['index']-a['index']>=5 for a,b in zip(actual,actual[1:]))
    assert all(r['completed']<rows[200]['date'] for r in actual)
    a=NiftyProbabilityEngine().estimate_probabilities(rows,cutoff,25000)
    for r in rows[200:]:r['close']=1
    assert NiftyProbabilityEngine().estimate_probabilities(rows,cutoff,25000)==a


def test_validated_baseline_intervals_not_delta_touch():
    result=NiftyProbabilityEngine().estimate_probabilities(history(400),NOW,25000,[dict(price=26000,side='UP',label='CE')])[0]
    assert result['status']=='BASELINE_VALIDATED'
    assert result['events']['higher']['confidence_interval'][0]<100
    assert result['touch'][0]['estimate'] is None
    assert result['calibration']['samples']>=30


def portfolio(kind='CE',qty=-65,naked=0):
    return dict(verified=True,positions=[dict(option_type=kind,quantity=qty,unmatched_short_qty=naked)],mandatory_reasons=[])

@pytest.mark.parametrize('kind,regime',[('CE','STRONG_BULLISH'),('PE','STRONG_BEARISH')])
def test_adverse_trend_is_review_not_automatic_exit(kind,regime):
    r=NiftyProbabilityEngine().evaluate_four_actions([],portfolio(kind),{'regime':regime})
    c=next(c for c in r['cards'] if c['action']=='CLOSE '+kind)
    assert c['status']=='REVIEW' and r['focus']['action']=='NO ACTION'
    assert not c['execution_permitted']


def test_mandatory_risk_wins_over_forecast():
    p=portfolio('CE');p['mandatory_reasons']=['Hard loss']
    r=NiftyProbabilityEngine().evaluate_four_actions([{'higher':1}],p,{'regime':'STRONG_BEARISH'})
    assert r['focus']['action']=='CLOSE CE'
    assert all(not c['execution_permitted'] for c in r['cards'])


def test_missing_hedge_protection_separate_from_speculation():
    r=NiftyProbabilityEngine().evaluate_four_actions([],portfolio('PE',naked=65),{})
    assert r['focus']['action']=='CLOSE PE'
    assert next(c for c in r['cards'] if c['action']=='BUY PE')['purpose']=='PROTECTIVE_HEDGE'


def test_no_position_and_unverified_positions():
    r=NiftyProbabilityEngine().evaluate_four_actions([],dict(verified=True,positions=[]),{})
    assert all(c['status']=='NOT APPLICABLE' for c in r['cards'] if c['action'].startswith('CLOSE'))
    assert NiftyProbabilityEngine().evaluate_four_actions([],dict(verified=False),{})['focus']['action']=='RECONCILE POSITIONS'


def test_no_buy_from_direction_without_option_ev():
    r=NiftyProbabilityEngine().evaluate_four_actions([{'higher':99,'lower':99}],portfolio(),{})
    assert all(c['status']=='WAIT' for c in r['cards'] if c['action'].startswith('BUY'))


def test_ratio_and_condor_never_profit_book_one_wing():
    p=portfolio();p['strategy_type']='PUT_RATIO_BACKSPREAD';p['positions']+=[dict(option_type='PE',quantity=-65,unmatched_short_qty=0),dict(option_type='PE',quantity=130,unmatched_short_qty=0)]
    r=NiftyProbabilityEngine().evaluate_four_actions([],p,{'regime':'STRONG_BEARISH'})
    assert r['focus']['action']=='NO ACTION'


def test_render_only_recommendation_controls():
    from nifty3.ui import render
    html=render([]).decode()
    assert 'Probability-First Action Intelligence' in html and 'No automatic orders' in html
    assert html.index('id="probability-panel"')<html.index('id="readiness-card"')

def test_full_group_scenario_reuses_existing_pricer():
    from nifty3.probability import reprice_group_scenarios
    group=dict(verified=True,forward=25000,rate=.06,close_costs=100,legs=[dict(side='SELL',option_type='PE',remaining_quantity=65,strike=24000,years=.1,iv=.2,executable_exit_price=100),dict(side='BUY',option_type='PE',remaining_quantity=130,strike=23500,years=.1,iv=.2,executable_exit_price=50)])
    result=reprice_group_scenarios(group,[dict(return_pct=-5,calendar_days=3,iv_change=.02,exit_costs=110)])
    assert result['status']=='SCENARIO_ONLY' and not result['execution_permitted']
    group['verified']=False
    assert reprice_group_scenarios(group,[])['status']=='UNVERIFIED'
