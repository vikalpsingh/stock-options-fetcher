import pytest
from nifty3.capital import assess


@pytest.mark.parametrize('margin,loss,allowed',[(50000,99999,True),(50000.01,100,False),(40000,100000,False),(40000,100001,False)])
def test_exact_boundaries(margin,loss,allowed):
    assert assess(margin,loss,100000,100000)['allowed'] is allowed


@pytest.mark.parametrize('value',[None,0,-1,float('nan'),float('inf'),True])
def test_unknown_or_invalid_capacity_blocks(value):
    assert not assess(100,100,value,10000)['allowed']
    assert not assess(100,100,10000,value)['allowed']


def test_no_client_cash_fallback():
    result=assess(10000,5000,None,None)
    assert result['margin_limit'] is None and not result['allowed']
