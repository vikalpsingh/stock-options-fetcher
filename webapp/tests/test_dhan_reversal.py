from unittest.mock import Mock
import pytest
import dhan_reversal as module
from test_smart_reversal_engine import fixture, NOW


@pytest.mark.parametrize('side', ['CE', 'PE'])
def test_collect_uses_underlying_and_retains_risk_blocks(monkeypatch, side):
    bars, daily, confirmation = fixture()
    transport = Mock(side_effect=[[], bars])
    monkeypatch.setattr(module, 'historical', transport)
    monkeypatch.setattr(module, 'price_confirmation', lambda *a: confirmation.copy())
    monkeypatch.setattr(module, 'decision', lambda *a: {'decision':'BLOCK'})
    client = object()
    result = module.collect(client,'ABC',side,NOW,
        [{'exchange':'NSE','tradingsymbol':'ABC','instrument_type':'EQ','instrument_token':123}],
        {'symbol':'ABC','stock':{'smart_reversal':daily}})
    assert result['status']=='BLOCK' and result['research_only']
    assert [c.args[-1] for c in transport.call_args_list]==['5minute','60minute']
    assert all(c.args[1]==123 for c in transport.call_args_list)
    assert 'margin not verified' in result['reasons']


def test_identity_error_does_not_fetch_and_sdk_error_is_sanitized(monkeypatch):
    transport=Mock(side_effect=RuntimeError('secret-token'))
    monkeypatch.setattr(module,'historical',transport)
    result=module.collect(object(),'ABC','CE',NOW,[],{'symbol':'OTHER'})
    transport.assert_not_called()
    assert result['status']=='WAIT'
    result=module.collect(object(),'ABC','CE',NOW,
        [{'exchange':'NSE','tradingsymbol':'ABC','instrument_type':'EQ','instrument_token':123}],{'symbol':'ABC'})
    assert 'secret-token' not in str(result)


def test_panel_identity_staleness_and_escaping():
    data=dict(symbol='ABC',side='CE',asof=NOW.isoformat(),status='WATCH',reasons=['<script>'])
    assert '&lt;script&gt;' in module.panel(data,'ABC','CE',NOW)
    assert 'STALE' in module.panel(data,'ABC','CE',NOW.replace(minute=20))
    assert 'matching evidence' in module.panel(data,'ABC','PE',NOW)
