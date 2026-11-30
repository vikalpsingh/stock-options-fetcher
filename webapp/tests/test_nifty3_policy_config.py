import pytest
from nifty3.domain import configuration,execution_risk_config
from nifty_options_engine.ticket import build_ticket
from test_nifty_ticket_service import market


def test_scoped_otm_policy_preserves_legacy(market):
    selection,context,base=market
    context['spot']=23000  # 700 points OTM, exceeds 2% but below legacy 1000.
    legacy=build_ticket(selection,context,base)
    assert any(c['name']=='Minimum long-dated OTM distance' and c['status']=='BLOCK' for c in legacy['checks'])
    ticket=build_ticket(selection,context,execution_risk_config(base,{}))
    assert not any(c['name']=='Minimum long-dated OTM distance' and c['status']=='BLOCK' for c in ticket['checks'])
    ticket=build_ticket(selection,context,execution_risk_config(base,{'min_otm_pct':4}))
    assert any(c['name']=='Minimum long-dated OTM distance' and c['status']=='BLOCK' for c in ticket['checks'])


def test_configurable_limits():
    c=configuration()
    assert (c['min_dte'],c['portfolio_loss_cap'],c['min_net_credit'],c['max_loss_per_lot'])==(21,60000,2000,10000)
    assert execution_risk_config({},dict(portfolio_loss_cap=70000))['max_total_nifty_defined_loss_inr']==70000
    for change in [dict(min_dte=20),dict(min_dte=21.5),dict(min_net_credit=-1),dict(max_loss_per_lot=float('nan'))]:
        with pytest.raises(ValueError):configuration(change)
