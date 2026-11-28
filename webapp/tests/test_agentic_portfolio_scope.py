from copy import deepcopy
from datetime import datetime
from agentic_dhan_entry_context import portfolio_scope_check

NOW = datetime.fromisoformat('2026-11-19T10:15:00+05:30')


def scope():
    return dict(coverage_verified=True, required_accounts=['a','b'], snapshots=[
        dict(account_id=a,mode='LIVE',asof=NOW.isoformat(),positions=[],allocations=[],
             orders=[],instruments=[]) for a in ('a','b')])


def test_complete_scope_with_independent_empty_accounts():
    assert portfolio_scope_check('ABC',scope(),NOW,{'ABC':'IT'})['passed']


def test_missing_duplicate_stale_or_paper_account_blocks():
    variants=[]
    s=scope();s['snapshots'].pop();variants.append(s)
    s=scope();s['snapshots'][1]=deepcopy(s['snapshots'][0]);variants.append(s)
    s=scope();s['snapshots'][0]['asof']='2026-11-18T10:15:00+05:30';variants.append(s)
    s=scope();s['snapshots'][0]['mode']='PAPER';variants.append(s)
    for evidence in variants:
        assert not portfolio_scope_check('ABC',evidence,NOW,{'ABC':'IT'})['passed']


def test_unallocated_position_cannot_be_hidden_in_other_account():
    evidence=scope()
    evidence['snapshots'][1]['positions']=[dict(tradingsymbol='UNKNOWN',quantity=-1,exchange='NFO')]
    assert not portfolio_scope_check('ABC',evidence,NOW,{'ABC':'IT'})['passed']
