from datetime import date, datetime
from concurrent.futures import ThreadPoolExecutor
import pytest
from agentic_dhan import choose_pair, evaluate_position
from agentic_dhan_repository import AgentRepository


def evaluate(day, pnl, hour=11):
    return evaluate_position(dict(state='ACTIVE',initial_capital=100000,capital_verified=True,opened_at='2026-11-12T10:00:00+05:30'),
        dict(verified=True,fresh=True,estimated_total_net_pnl=pnl),datetime.fromisoformat(f'2026-11-{day:02}T{hour:02}:15:00+05:30'),
        [date(2026,11,d) for d in (12,13,16,17,18,19)],True)


def test_target_uses_total_capital_return_and_trading_days():
    assert evaluate(12,999)['action']=='HOLD'
    assert evaluate(12,1000)['action']=='CLOSE_PAIR'
    assert evaluate(13,1999)['action']=='HOLD'
    assert evaluate(13,2000)['action']=='CLOSE_PAIR'
    assert evaluate(16,0)['trading_day']==3
    assert evaluate(18,0,15)['reason']=='MAX_HOLDING_TRADING_DAYS'
    assert evaluate(19,2000)['action']=='CLOSE_PAIR'


def test_loss_threshold_and_time():
    assert evaluate(18,-5000,14)['reason']=='INTRADAY_CAPITAL_LOSS_LIMIT'
    assert evaluate(18,-5000,15)['action']=='CLOSE_PAIR'
    assert evaluate(17,-4999,15)['action']=='HOLD'


def test_rank_preserves_trade_eligibility_and_capital():
    pair=dict(candidate_id='a',eligible=True,protected=True,fresh=True,capital_verified=True,verified_capital=50000,net_max_profit=4000)
    assert choose_pair([dict(pair,eligible=False),dict(pair,candidate_id='b')],100000)['candidate_id']=='b'
    assert choose_pair([pair],10000) is None
    assert choose_pair([dict(pair,net_max_profit=400)],100000) is None


def test_restart_isolation_and_intent_race(tmp_path):
    path=tmp_path/'agent.sqlite'
    repo=AgentRepository(path)
    repo.save_config('A',100000)
    assert not repo.config('A')['enabled']
    assert repo.config('B')['capital_limit'] is None
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=list(pool.map(lambda _:repo.claim_intent('A','PAPER','entry:2026-11-12',{}),range(2)))
    assert sorted(outcomes)==[False,True]
    assert not AgentRepository(path).claim_intent('A','PAPER','entry:2026-11-12',{})
    assert repo.claim_intent('A','LIVE','entry:2026-11-12',{})
    repo.register('A','PAPER','e1',100000,'2026-11-12T10:00:00+05:30')
    repo.register('A','PAPER','e1',200000,'2026-11-13T10:00:00+05:30')
    assert repo.positions('A','PAPER')[0]['initial_capital']=='100000'
    assert repo.positions('A','LIVE')==[]

@pytest.mark.parametrize('capital',[None,0,-1,float('nan'),True])
def test_bad_capital(capital):
    with pytest.raises((ValueError,TypeError)):
        choose_pair([],capital)

def test_setup_page_is_explicitly_non_trading():
    from agentic_dhan_ui import render_page
    page=render_page('<account>',dict(capital_limit=None)).decode()
    assert '&lt;account&gt;' in page
    assert 'Start PAPER monitor' in page
    assert 'START scheduler · PAPER' in page
    assert 'LIVE entry remains disabled' in page
    assert 'LIVE orders are disabled' in page
    assert 'href="/kite-setup"' in page
    assert 'name="capital_limit"' not in page
    assert 'aria-current="page"' in page


def test_profile_enable_and_capital_are_isolated(tmp_path):
    repo=AgentRepository(tmp_path/'config.db')
    repo.save_config('A',150000,profile_enabled=True)
    repo.save_config('B',50000,profile_enabled=False)
    assert repo.config('A')['profile_enabled'] is True
    assert repo.config('B')['capital_limit']=='50000'
    assert repo.config('A')['enabled'] is False
    repo.save_config('A',160000)
    assert repo.config('A')['profile_enabled'] is True


def test_kite_setup_profile_switch_and_navigation():
    from agentic_dhan_ui import setup_section,render_page
    section=setup_section('A',{'A':dict(capital_limit='150000',profile_enabled=True)})
    assert 'agentic_capital_limit' in section and "select.addEventListener('change',sync)" in section
    page=render_page('A',{},navigation=[('home','Home'),('agentic-dhan','AgenticDhan')]).decode()
    assert 'Income Desk tabs' in page
    assert 'data-tab="agentic-dhan" href="/agentic-dhan" aria-current="page"' in page
    assert 'data-tab="trade"' not in page


def test_max_profit_ranking_not_capital_efficiency():
    base=dict(eligible=True,protected=True,fresh=True,capital_verified=True)
    a=dict(base,candidate_id='A',verified_capital=10000,net_max_profit=1000)
    b=dict(base,candidate_id='B',verified_capital=50000,net_max_profit=2000)
    assert choose_pair([a,b],100000)['candidate_id']=='B'


def test_configured_loss_and_targets():
    p=dict(state='ACTIVE',initial_capital=100000,capital_verified=True,opened_at='2026-11-12T10:00:00+05:30')
    now=datetime.fromisoformat('2026-11-13T11:00:00+05:30')
    days=[date(2026,11,12),date(2026,11,13)]
    def verdict(pnl):
        return evaluate_position(p,dict(verified=True,fresh=True,estimated_total_net_pnl=pnl),now,days,True,
                                 dict(loss_limit_pct=10,later_target_pct=3,max_holding_days=3))
    assert verdict(-5000)['action']=='HOLD'
    assert verdict(-10000)['reason']=='INTRADAY_CAPITAL_LOSS_LIMIT'
    assert verdict(2000)['action']=='HOLD'
    assert verdict(3000)['action']=='CLOSE_PAIR'


@pytest.mark.parametrize('settings',[{'loss_limit_pct':7},{'later_target_pct':float('nan')},{'max_holding_days':2.5},{'day_one_target_pct':0}])
def test_invalid_mandate(settings):
    from agentic_dhan_config import policy
    with pytest.raises(ValueError):policy(settings)

def test_mandate_settings_survive_restart_per_profile(tmp_path):
    path=tmp_path/'mandate.db'
    repo=AgentRepository(path)
    repo.save_config('A',150000,True,dict(later_target_pct=2.5,loss_limit_pct=10,max_holding_days=4))
    saved=AgentRepository(path).config('A')
    assert (saved['later_target_pct'],saved['loss_limit_pct'],saved['max_holding_days'])==(2.5,10,4)
    assert AgentRepository(path).config('B').get('loss_limit_pct') is None
    assert saved['enabled'] is False
