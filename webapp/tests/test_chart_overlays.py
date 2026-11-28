import json
import pytest
from chart_overlays import hull, pine_ema, harmonics, overlays
from chart_registry import ChartRepository, DEFAULT_ID


def fixture_bars():
    levels=[130,100,200,138.2,169.1,121.4,145]
    bars=[]
    for a,b in zip(levels,levels[1:]):
        for j in range(10):
            v=a+(b-a)*j/10
            bars.append(dict(time=100000+len(bars)*300,open=v,close=v,high=v,low=v))
    return bars


def test_hull_constant_and_pine_ema():
    values=hull([100.0]*100)
    assert all(v is None for v in values[:60])
    assert values[60:]==pytest.approx([100]*40)
    assert pine_ema([1.,3.,5.],3)==[1.,2.,3.5]


def test_gartley_requires_completed_right_hand_confirmation():
    bars=fixture_bars()
    assert harmonics(bars[:53])==[]
    patterns=harmonics(bars[:54])
    assert len(patterns)==1
    p=patterns[0]
    assert p['name']=='gartley' and p['bullish']
    assert p['confirmed_at']==bars[53]['time']
    assert p['points'][-1]['time']==bars[50]['time']
    assert harmonics(bars)==patterns
    mirrored=[dict(b,open=300-b['open'],close=300-b['close'],high=300-b['low'],low=300-b['high']) for b in bars]
    assert harmonics(mirrored)[0]['bullish'] is False


def test_switches_do_not_claim_portfolio_eligibility():
    bars=fixture_bars()
    assert overlays(bars,2,55,{})==dict(lines=[],patterns=[],messages=[])
    result=overlays(bars,2,55,dict(wheel=True,hull=True,harmonics=True))
    assert len(result['lines'])==4 and len(result['patterns'])==1
    assert 'WAIT' in ' '.join(result['messages'])
    json.dumps(result,allow_nan=False)


def test_retired_markets_hidden_without_deletion_and_settings_persist(tmp_path):
    repo=ChartRepository(tmp_path/'chart.db');repo.initialize('a')
    row=dict(id='old',market_category='US Stocks',exchange='US',asset_type='Equity')
    with repo.connect() as db:
        db.execute('INSERT INTO chart_v2_watchlist VALUES (?,?,?,?,?,?)',('a','old',json.dumps(row),99,1,0))
        db.execute('UPDATE chart_v2_profiles SET settings=? WHERE account=?',(json.dumps(dict(category='US Stocks',selected='old',recent=['old'],by_category={'US Stocks':'old'})),'a'))
    state=repo.state('a')
    assert state['settings']['category']=='Indian Stocks'
    assert 'old' not in {r['id'] for r in state['instruments']}
    assert repo.item('a','old')==row
    repo.update('a','settings',dict(category='Indian Stocks',selected=DEFAULT_ID,timeframe='day',scripts=dict(hull=True,harmonics=True,wheel=False)))
    assert ChartRepository(repo.path).state('a')['settings']['scripts']==dict(hull=True,harmonics=True,wheel=False)


def test_completed_candle_filter_applies_to_overlays():
    from chart_data import technical
    from datetime import datetime,timedelta,timezone
    now=datetime(2026,11,28,tzinfo=timezone.utc)
    bars=[dict(date=now-timedelta(minutes=5*(60-i)),**{k:v for k,v in b.items() if k!='time'}) for i,b in enumerate(fixture_bars())]
    expected=technical(bars,now,'5minute',{'harmonics':True})
    bars.append(dict(date=now,open=1,high=9999,low=1,close=9999))
    assert technical(bars,now,'5minute',{'harmonics':True})['overlays']==expected['overlays']
