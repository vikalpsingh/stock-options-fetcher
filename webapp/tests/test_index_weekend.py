from datetime import datetime, timedelta
import pytest
from banknifty.weekend import IST, window, snapshot, unit_changes, YEAR, RATE
from nifty3.options_analytics import price

FRIDAY=datetime(2026,12,18,15,40,tzinfo=IST)
MONDAY=datetime(2026,12,21,9,15,tzinfo=IST)


def test_weekend_sessions():
    for offset in (-1,0,1,2):
        assert window(FRIDAY+timedelta(days=offset))==(FRIDAY,MONDAY)
    assert window(MONDAY-timedelta(minutes=1))==(FRIDAY,MONDAY)
    # Christmas Friday
    assert window(MONDAY)[0].day==24


@pytest.mark.parametrize('kind', ['PE','CE'])
def test_signed_gap_changes(kind):
    expiry=FRIDAY+timedelta(days=28)
    premium=price(25000,25000,28/365,RATE,.2,kind)
    vals=unit_changes(25000,25000,25000,kind,premium,FRIDAY,expiry,FRIDAY,MONDAY)
    assert vals[2]<0
    assert vals[2]==pytest.approx(price(25000,25000,(expiry-MONDAY).total_seconds()/YEAR,RATE,.2,kind)-premium)
    assert (vals[0]>vals[-1])==(kind=='PE')
    with pytest.raises(ValueError):
        unit_changes(25000,25000,25000,kind,premium,FRIDAY,FRIDAY,FRIDAY,MONDAY)


@pytest.mark.parametrize('name', ['NIFTY','BANKNIFTY'])
def test_positions_other_expiry_and_missing_data(name):
    m=dict(chain={},spot_time=FRIDAY.isoformat(),quality='LIVE',spot=25000,
           underlying=name,expiry='2026-12-29')
    master=[dict(name=name,tradingsymbol='put',exchange='NFO',expiry='2026-12-22',instrument_type='PE',strike=25000)]
    q=dict(timestamp=FRIDAY,depth=dict(buy=[dict(price=190,quantity=100)],sell=[dict(price=191,quantity=100)]))
    result=snapshot(m,master,{'NFO:put':q},FRIDAY,{'put','missing'})
    assert list(result['units'])==['put']
    assert result['units']['put']['proxy']
    assert result['units']['put']['values'][2]<0
    assert snapshot(m,master,{},FRIDAY+timedelta(seconds=16),{'put'}) is None
