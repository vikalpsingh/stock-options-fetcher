from copy import deepcopy
import pytest
from nifty3.performance import baseline,report,account_report


def trade(key,gross,fees,day,**extra):
    return dict(strategy_id=key,status='FULLY_CLOSED',realised_gross=gross,
                realised_net=gross-fees,fees=fees,entry_date='2026-01-01',
                exit_date=day,**extra)


def test_legacy_breakeven_costs():
    r=baseline()
    assert r['breakeven_before_costs_pct']==pytest.approx(67.12328767)
    assert r['breakeven_after_costs_pct']==pytest.approx(75.34246575)


def test_authoritative_net_expectancy_and_drawdown_no_double_costs():
    rows=[trade('a',1200,300,'2026-01-02'),trade('b',-2450,300,'2026-01-03'),
          trade('c',1200,300,'2026-02-01'),trade('d',-2450,300,'2026-02-02')]
    s=report(rows)['summary']
    assert s['net_pnl']==-3700 and s['net_expectancy']==-925
    assert s['charges']==1200 and s['profit_factor']==pytest.approx(1800/5500)
    assert s['maximum_drawdown_inr']==4600 and s['maximum_consecutive_losses']==1
    assert s['average_mae'] is None and s['estimated_slippage'] is None
    assert report(rows)['segments']['month']['2026-01']['net_pnl']==-1850


def test_unknown_costs_and_reconciliation_mismatch_excluded():
    a=trade('a',1000,100,'2026-01-02');a['fees']=None
    b=trade('b',1000,100,'2026-01-02');b['realised_net']=800
    r=report([a,b]);assert r['summary']['net_expectancy'] is None
    assert r['excluded']==dict(unknown_charges_or_pnl=1,cost_reconciliation_mismatch=1)


def test_duplicate_results_and_chronological_sort():
    a=trade('a',-1000,100,'2026-01-02');b=trade('b',1000,100,'2026-01-03')
    r=report([b,a,deepcopy(a)])
    assert r['summary']['total_trades']==2 and r['summary']['maximum_drawdown_inr']==1100
    changed=deepcopy(a);changed['fees']=0
    with pytest.raises(ValueError):report([a,changed])


def test_capital_denominators_are_explicit_and_cleanup_losses_count():
    a=trade('a',1000,100,'2026-01-02',verified_initial_margin=10000,verified_allocated_capital=20000)
    a['status']='CLOSED_INCOMPLETE_ENTRY'
    r=report([a]);assert r['summary']['average_trade_return_on_margin_pct']==9
    assert r['summary']['average_trade_return_on_capital_pct']==4.5
    assert r['status']=='NO_VALIDATED_STRATEGY'


def test_empty_ledger_never_fabricates_zero_return(tmp_path):
    for mode in ('LIVE','PAPER'):
        r=account_report(tmp_path/'temp.db','profile-A',mode)
        assert r['summary']['net_pnl'] is None
        assert r['summary']['total_trades']==0
        assert r['account_mode']==mode
