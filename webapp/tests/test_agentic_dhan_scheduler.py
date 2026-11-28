from datetime import datetime,timedelta
import pytest
from test_protected_execution import preview
from test_agentic_dhan_execution import setup,begin
from agentic_dhan_execution import continue_paper_entry
from agentic_dhan_scheduler import monitor_account

NOW=datetime.fromisoformat('2026-11-12T11:00:00+05:30')
KEY='agentic:PAPER:2026-11-12'
CURRENT=NOW


def active(tmp_path,preview,monkeypatch):
    args=setup(tmp_path,preview);a,e,b,r=args
    begin(args)
    continue_paper_entry(a,e,'A',KEY,b,lambda _:dict(quantity=10,price=6),True)
    b.get_quote=lambda keys:{k:dict(timestamp=NOW.isoformat(),last_price=3 if '100PE' in k else 2,
        depth=dict(buy=[dict(price=2,quantity=100)],sell=[dict(price=3,quantity=100)])) for k in keys}
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return CURRENT.astimezone(tz) if tz else CURRENT.replace(tzinfo=None)
    monkeypatch.setattr('pair_exit_review.datetime',Clock)
    a.set_monitor('A',True,True)
    return a,e,b


def run(a,e,b,now=NOW):
    global CURRENT
    CURRENT=now
    return monitor_account(a,e,'A',lambda _:b,now,True,[NOW.date()])


def test_short_first_then_hedge_and_closed(tmp_path,preview,monkeypatch):
    a,e,b=active(tmp_path,preview,monkeypatch)
    result=run(a,e,b)
    assert result['status']=='CHECKED',result
    assert [p['transaction_type'] for p in b.sent]==['BUY','SELL','BUY']
    assert run(a,e,b)['status']=='BUSY_OR_ALREADY_CHECKED'
    result=run(a,e,b,NOW+timedelta(minutes=1))
    assert result['status']=='CHECKED',result
    assert [p['transaction_type'] for p in b.sent]==['BUY','SELL','BUY','SELL']
    run(a,e,b,NOW+timedelta(minutes=2))
    assert a.positions('A','PAPER')[0]['state']=='CLOSED'
    assert run(a,e,b,NOW+timedelta(minutes=3))['status']=='NO_OPEN_POSITIONS'


def test_stop_no_positions_and_live_rejection(tmp_path,preview,monkeypatch):
    a,e,b=active(tmp_path,preview,monkeypatch)
    a.set_monitor('A',False)
    assert run(a,e,b)['status']=='STOPPED'
    a.set_monitor('A',True,True);b.paper_trading=False
    assert run(a,e,b)['status']=='REVIEW_REQUIRED'
    assert len(b.sent)==2


def test_stale_and_lower_profit_do_not_submit(tmp_path,preview,monkeypatch):
    a,e,b=active(tmp_path,preview,monkeypatch)
    assert run(a,e,b,NOW+timedelta(minutes=4))['status']=='REVIEW_REQUIRED'
    assert len(b.sent)==2


def test_window_and_no_duplicate_lock(tmp_path,preview,monkeypatch):
    a,e,b=active(tmp_path,preview,monkeypatch)
    assert run(a,e,b,NOW.replace(hour=9,minute=9))['status']=='OUTSIDE_SESSION'
    assert run(a,e,b,NOW.replace(hour=15,minute=41))['status']=='OUTSIDE_SESSION'
    token=a.claim_monitor('A','test')
    assert token
    assert run(a,e,b)['status']=='BUSY_OR_ALREADY_CHECKED'
    a.finish_monitor('A',token,'CHECKED',[])

def test_pending_order_reprice_and_target_drop(tmp_path,preview,monkeypatch):
    a,e,b=active(tmp_path,preview,monkeypatch)
    run(a,e,b)
    record=e.get('A',a.positions('A','PAPER')[0]['execution_id'])
    record['exit_legs'][0].update(status='OPEN',filled=0,average=0)
    record['exit_legs'][0]['payload']['price']=4
    record['state']='EXIT_PENDING'
    record=e.save(record)
    monkeypatch.setattr('agentic_dhan_scheduler.prepare_pair_exit',lambda repo,account,eid,broker:repo.get(account,eid))
    modified=[]
    b.modify_order=lambda variety,oid,payload:modified.append((oid,payload)) or {'order_id':oid}
    result=run(a,e,b,NOW+timedelta(minutes=1))
    assert result['status']=='CHECKED',result
    assert modified[0][1]['price']==3
    assert len(b.sent)==3 # no second close order or premature hedge SELL
    monkeypatch.setattr('agentic_dhan_scheduler.cmp_review',lambda *args:({'TEST100PE':5,'TEST90PE':2},dict(verified=True,fresh=True,estimated_total_net_pnl=-1)))
    run(a,e,b,NOW+timedelta(minutes=2))
    assert len(modified)==1


def test_modify_timeout_is_not_blindly_retried(tmp_path,preview,monkeypatch):
    a,e,b=active(tmp_path,preview,monkeypatch)
    run(a,e,b)
    record=e.get('A',a.positions('A','PAPER')[0]['execution_id'])
    record['exit_legs'][0]['status']='OPEN'
    record['exit_legs'][0]['payload']['price']=4
    record=e.save(record)
    monkeypatch.setattr('agentic_dhan_scheduler.prepare_pair_exit',lambda repo,account,eid,broker:repo.get(account,eid))
    calls=[]
    def timeout(*args):calls.append(args);raise TimeoutError('no sensitive broker message logged')
    b.modify_order=timeout
    assert run(a,e,b,NOW+timedelta(minutes=1))['status']=='REVIEW_REQUIRED'
    assert run(a,e,b,NOW+timedelta(minutes=2))['status']=='REVIEW_REQUIRED'
    assert len(calls)==1

def test_risk_exit_stays_committed_if_price_recovers(tmp_path,preview,monkeypatch):
    a,e,b=active(tmp_path,preview,monkeypatch)
    from agentic_dhan_scheduler import cmp_review
    calls=[0]
    def marked(record,broker,now):
        prices,mark=cmp_review(record,broker,now)
        mark.update(verified=True,fresh=True,estimated_total_net_pnl=-10 if calls[0]<2 else -1)
        calls[0]+=1
        return prices,mark
    monkeypatch.setattr('agentic_dhan_scheduler.cmp_review',marked)
    assert run(a,e,b)['status']=='CHECKED'
    row=e.get('A',a.positions('A','PAPER')[0]['execution_id'])
    assert row['agent_exit_reason']=='INTRADAY_CAPITAL_LOSS_LIMIT'
    assert run(a,e,b,NOW+timedelta(minutes=1))['status']=='CHECKED'
    assert b.sent[-1]['transaction_type']=='SELL'
