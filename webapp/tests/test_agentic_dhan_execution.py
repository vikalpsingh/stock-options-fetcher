from datetime import datetime
from copy import deepcopy
import pytest
from test_protected_execution import preview
from test_trade_pair_exit import Paper
from agentic_dhan_repository import AgentRepository
from trade_protected_execution import ProtectedExecutionRepository
from agentic_dhan_execution import begin_paper_entry, continue_paper_entry, recover_paper_entry, reviewed_candidates

NOW=datetime.fromisoformat('2026-11-12T10:00:00+05:30')
KEY='agentic:PAPER:2026-11-12'


def setup(tmp_path,preview):
    agents=AgentRepository(tmp_path/'agent.db')
    executions=ProtectedExecutionRepository(tmp_path/'agent.db')
    agents.save_config('A',100,profile_enabled=True)
    p=dict(preview,estimated_fees=1)
    review=lambda row:(deepcopy(p),[dict(name='Fresh server review',status='PASS')])
    return agents,executions,Paper(),review


def begin(args,validator=lambda p:None,ack=True):
    agents,executions,broker,review=args
    return begin_paper_entry(agents,executions,'A',[dict(eligible=True)],review,validator,broker,NOW,True,ack)


def test_paper_buy_then_renewed_sell_and_restart(tmp_path,preview):
    args=setup(tmp_path,preview);a,e,b,r=args
    first=begin(args)
    assert [p['transaction_type'] for p in b.sent]==['BUY']
    assert a.positions('A','PAPER')[0]['execution_id']==first['id']
    # Restart restores the same ledger, never repeats the hedge.
    restored=recover_paper_entry(AgentRepository(a.path),ProtectedExecutionRepository(e.path),'A',KEY,b)
    assert restored['id']==first['id'] and len(b.sent)==1
    approvals=[]
    def approve(record):
        approvals.append(record['hedge_filled'])
        return dict(quantity=10,price=6)
    result=continue_paper_entry(a,e,'A',KEY,b,approve,True)
    assert approvals==[10]
    assert [p['transaction_type'] for p in b.sent]==['BUY','SELL']
    continue_paper_entry(a,e,'A',KEY,b,approve,True)
    assert len(b.sent)==2


def test_failed_renewal_keeps_hedge(tmp_path,preview):
    args=setup(tmp_path,preview);a,e,b,r=args
    begin(args)
    def blocked(record):raise PermissionError('Fresh risk check failed')
    with pytest.raises(PermissionError):continue_paper_entry(a,e,'A',KEY,b,blocked,True)
    assert len(b.sent)==1


def test_live_and_no_ack_are_rejected(tmp_path,preview):
    args=setup(tmp_path,preview)
    with pytest.raises(PermissionError):begin(args,ack=False)
    args[2].paper_trading=False
    with pytest.raises(PermissionError):begin(args)
    assert args[2].sent==[]


def test_unknown_submission_never_retries(tmp_path,preview):
    args=setup(tmp_path,preview);a,e,b,r=args
    def timeout(p):b.sent.append(p);raise TimeoutError('mock')
    b.place_order=timeout
    assert begin(args)['state']=='HEDGE_SUBMISSION_UNKNOWN'
    recover_paper_entry(a,e,'A',KEY,b)
    assert len(b.sent)==1


def test_orphan_claim_and_cross_day_ownership(tmp_path,preview):
    a,e,b,r=setup(tmp_path,preview)
    a.reserve_entry('A','2026-11-12',dict(status='ENTRY_PENDING',capital='80',created_at=NOW.isoformat()))
    assert recover_paper_entry(a,e,'A',KEY,b)['state']=='RECONCILIATION_REQUIRED'
    with pytest.raises(PermissionError):a.reserve_entry('A','2026-11-13',{})
    assert b.sent==[]


def test_blocked_review_missing_costs_and_capital_never_rank(preview):
    for p,checks in [(dict(preview),[dict(status='PASS')]),(dict(preview,estimated_fees=1),[dict(status='BLOCK')]),
                     (dict(preview,estimated_fees=1,final_margin=0),[dict(status='PASS')])]:
        assert reviewed_candidates([dict(eligible=True)],lambda row:(p,checks),NOW)==[]


def test_disabled_profile_cannot_enter(tmp_path,preview):
    args=setup(tmp_path,preview)
    args[0].save_config('A',100,profile_enabled=False)
    with pytest.raises(PermissionError,match='Enable AgenticDhan'):
        begin(args)
    assert args[2].sent==[]
