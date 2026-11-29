from copy import deepcopy
from datetime import timedelta
import pytest
from test_nifty3 import NOW,EXPIRY,master
from nifty3.domain import generate,configuration
from nifty3.adaptive_execution import validate_candidate


def fixture():
    b=generate(dict(expiry=EXPIRY),master(),26000,NOW)
    b['config']['strike_selection']='VOLATILITY_ADAPTIVE'
    rows=[]
    for l in b['legs']:
        rows.append(dict(l,analytics=dict(quality='LIVE',asof=NOW.isoformat(),forward_delta=(-1 if l['option_type']=='PE' else 1)*(.17 if l['side']=='SELL' else .05),
            gamma=.001,theta_per_day=-1,vega_per_pp=10,iv_pct=18)))
    r=dict(confirmed_regime=dict(market_regime='SIDEWAYS',entry_allowed=True,calculated_at=NOW.isoformat(),valid_until=(NOW+timedelta(seconds=15)).isoformat()),analytics={'legs':rows})
    return b,dict(now=NOW,spot=26000,instruments=master()),r


def test_exact_candidate_is_not_reselected_or_mutated():
    b,c,r=fixture();before=deepcopy(b)
    assert validate_candidate(b,c,r)
    assert b==before


@pytest.mark.parametrize('failure',['delta','missing','stale','quantity','identity','regime'])
def test_revalidation_blocks_changed_inputs(failure):
    b,c,r=fixture()
    if failure=='delta':r['analytics']['legs'][1]['analytics']['forward_delta']=-.3
    if failure=='missing':r['analytics']['legs'].pop()
    if failure=='stale':r['analytics']['legs'][0]['analytics']['asof']=(NOW-timedelta(seconds=16)).isoformat()
    if failure=='quantity':b['legs'][0]['quantity']+=1
    if failure=='identity':b['legs'][0]['token']+=1
    if failure=='regime':r['confirmed_regime']['entry_allowed']=False
    with pytest.raises(PermissionError):validate_candidate(b,c,r)


def test_live_research_gate_is_not_bypassed():
    with pytest.raises(ValueError,match='PAPER-only'):
        configuration({'strike_selection':'VOLATILITY_ADAPTIVE','execution_mode':'LIVE'})
