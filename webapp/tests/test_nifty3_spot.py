from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import pytest
from nifty3 import spot
NOW=datetime(2026,12,1,10,tzinfo=timezone(timedelta(hours=5,minutes=30)))


def test_response_time_not_request_time(monkeypatch):
    clock=iter([0,4]);monkeypatch.setattr(spot,'monotonic',lambda:next(clock))
    kite=SimpleNamespace(quote=lambda keys:{keys[0]:{'last_price':25000,'timestamp':NOW+timedelta(seconds=3)}})
    quote,at=spot.fetch_spot(kite,NOW,{'status':'MARKET_OPEN'})
    assert at==NOW+timedelta(seconds=4)


def test_retry_and_missing_timestamp_block(monkeypatch):
    monkeypatch.setattr(spot,'monotonic',lambda:0)
    values=iter([NOW-timedelta(seconds=20),NOW]);calls=[]
    def fetch(keys):
        calls.append(1);return {keys[0]:{'timestamp':next(values),'last_price':25000}}
    spot.fetch_spot(SimpleNamespace(quote=fetch),NOW,{'status':'MARKET_OPEN'})
    assert len(calls)==2
    with pytest.raises(ValueError,match='missing or invalid'):
        spot.fetch_spot(SimpleNamespace(quote=lambda keys:{}),NOW,{'status':'MARKET_OPEN'})


def test_closed_market_indicative_only():
    q,_=spot.fetch_spot(SimpleNamespace(quote=lambda keys:{keys[0]:{'last_price':25000}}),NOW,{'status':'MARKET_CLOSED'})
    assert 'timestamp' not in q
