from copy import deepcopy
from datetime import timedelta
import pytest
from test_nifty3 import NOW,EXPIRY,master
from nifty3.domain import generate,configuration
from nifty3.regime import classify
from nifty3.selection_policy import apply_policy


def evidence():
    return dict(asof=(NOW-timedelta(minutes=15)).isoformat(),issues=[],values=dict(adx14=18,ema_confirmation=[(25000,25000),(25000,25000)],price_structure='MIXED'))


def analytics():
    return dict(futures=dict(quality='LIVE',asof=NOW.isoformat(),vwap=25000,confirmation_closes=[25000,25000],regime='INSIDE_RANGE'),
                expiry_iv=dict(quality='LIVE',asof=NOW.isoformat(),change_15m=.1,atm_iv=18))


def test_regime_requires_multiple_inputs_and_two_candles():
    e=evidence();a=analytics()
    assert classify(e,a,NOW)['market_regime']=='SIDEWAYS'
    e['values'].update(ema_confirmation=[(25100,25000),(25110,25000)],price_structure='HIGHER_LOWS')
    a['futures']['confirmation_closes']=[25100,25120]
    assert classify(e,a,NOW)['market_regime']=='MILD_BULLISH'
    e['values']['adx14']=30
    assert classify(e,a,NOW)['market_regime']=='STRONG_BULLISH'
    assert not classify(e,a,NOW)['entry_allowed']
    a['expiry_iv']['change_15m']=2
    assert classify(e,a,NOW)['market_regime']=='VOLATILITY_EXPANSION'
    a['expiry_iv']['change_15m']=None
    assert classify(e,a,NOW)['market_regime']=='UNKNOWN'


def test_adaptive_repeatability_and_live_block():
    trend=dict(market_regime='MILD_BULLISH',calculated_at=NOW.isoformat(),valid_until=(NOW+timedelta(seconds=15)).isoformat(),atm_iv_pct=18)
    cfg=dict(expiry=EXPIRY,strike_selection='VOLATILITY_ADAPTIVE',adjustment_factor=.10)
    first=generate(cfg,master(),26000,NOW,trend)
    assert first['selection']==generate(cfg,master(),26000,NOW,trend)['selection']
    assert first['trend_adjustment']['PE']==0 and first['trend_adjustment']['CE']%100==0
    with pytest.raises(ValueError,match='PAPER-only'):configuration({**cfg,'execution_mode':'LIVE'})
    fixed=generate({**cfg,'strike_selection':'FIXED_OTM'},master(),26000,NOW,trend)
    assert fixed['trend_adjustment']['CE']==0


@pytest.mark.parametrize('credit,loss,allowed',[(10000,15000,False),(1000,9000,False),(10000,9000,True),(10000,26000,False)])
def test_credit_and_loss_hard_gates(credit,loss,allowed):
    b=generate(dict(expiry=EXPIRY),master(),26000,NOW)
    b.update(gross_credit=credit,maximum_loss=loss,reasons=[],execution_enabled=True,
             readiness={'confirmed_regime':dict(market_regime='SIDEWAYS',entry_allowed=True)})
    assert apply_policy(b)['risk_eligible'] is allowed
    b['readiness']['confirmed_regime']=dict(market_regime='UNKNOWN',entry_allowed=False)
    assert not apply_policy(b)['risk_eligible']
