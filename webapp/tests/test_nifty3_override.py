"""Override is explicit and cannot remove mandatory execution blocks."""
import pytest
from nifty3.selection_policy import apply_override
from test_nifty3_submission import prepared
from test_nifty_ticket_service import market
from nifty3 import submission


def test_override_preserves_mandatory_checks():
    basket=dict(risk_eligible=False,reasons=['Regime veto','Capital exceeded'],strategy_override_reasons=['Regime veto'])
    apply_override(basket,True)
    assert basket['reasons']==['Capital exceeded'] and not basket['risk_eligible']
    assert basket['overridden_strategy_reasons']==['Regime veto']


def test_override_default_off():
    basket=dict(risk_eligible=False,reasons=['Regime veto'],strategy_override_reasons=['Regime veto'])
    apply_override(basket,False)
    assert not basket['risk_eligible']


def test_override_requires_explicit_confirmation(tmp_path,market,monkeypatch):
    repo,executions,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    body['strategy_override']=True
    with pytest.raises(PermissionError,match='Type OVERRIDE'):
        submission.place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    assert not broker.orders
    body['override_ack']='OVERRIDE STRATEGY FILTERS'
    response=submission.place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    row=executions.get('A',response['execution_id'])
    assert row['strategy_override']['ack']=='OVERRIDE STRATEGY FILTERS'
    assert len(broker.orders)==2 and all(o['transaction_type']=='BUY' for o in broker.orders)
