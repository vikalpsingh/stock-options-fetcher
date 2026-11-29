from datetime import timedelta
import pytest
from test_nifty3 import NOW,EXPIRY,master
from nifty3.domain import generate


def trend(regime):
    return dict(market_regime=regime,calculated_at=NOW.isoformat(),valid_until=(NOW+timedelta(seconds=60)).isoformat())


@pytest.mark.parametrize('regime,kind,move',[('BULL DEVELOPING','CE',100),('STRONG BULL','CE',100),('BEAR DEVELOPING','PE',-100),('STRONG BEAR','PE',-100)])
def test_one_outward_step_and_preserved_hedge_width(regime,kind,move):
    cfg=dict(expiry=EXPIRY)
    base=generate(cfg,master(),26000,NOW)
    adjusted=generate(cfg,master(),26000,NOW,trend(regime))
    for old,new in zip(base['legs'],adjusted['legs']):
        assert new['strike']==old['strike']+(move if old['option_type']==kind else 0)
        assert new['quantity']==old['quantity']
    assert adjusted['trend_adjustment'][kind]==100


@pytest.mark.parametrize('data',[None,trend('SIDEWAYS'),dict(market_regime='STRONG BULL')])
def test_unknown_sideways_do_not_move_contracts(data):
    cfg=dict(expiry=EXPIRY)
    assert generate(cfg,master(),26000,NOW,data)['selection']==generate(cfg,master(),26000,NOW)['selection']


def test_stale_trend_and_unlisted_adjustment():
    cfg=dict(expiry=EXPIRY);t=trend('STRONG BULL')
    assert generate(cfg,master(),26000,NOW+timedelta(seconds=61),t)['trend_adjustment']['CE']==0
    rows=master();base=generate(cfg,rows,26000,NOW)
    target=next(l['strike'] for l in base['legs'] if l['side']=='SELL' and l['option_type']=='CE')+100
    rows=[r for r in rows if not(r['instrument_type']=='CE' and r['strike']==target)]
    with pytest.raises(ValueError,match='exact 100-point'):generate(cfg,rows,26000,NOW,t)
