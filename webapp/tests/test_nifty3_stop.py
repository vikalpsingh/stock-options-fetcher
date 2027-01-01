"""Simulated broker and isolated SQLite only."""
import hashlib
from datetime import timedelta
from types import SimpleNamespace
import pytest
from test_nifty_ticket_service import market
from test_nifty3_execution import setup
from test_nifty3_submission import prepared
from nifty3.repository import Repository
from nifty3.service import dispatch
from nifty3.execution import advance, refresh_status
from nifty3.submission import place
from trade_protected_execution import ProtectedExecutionRepository


def call(repo,now,eid,action='execution-stop',kite=None,account='A',**kwargs):
    def forbidden(*args):
        pytest.fail('Unexpected broker access')
    body=dict(execution_id=eid,confirmation=True,csrf=repo.state(account)['csrf'],**kwargs)
    return dispatch(repo,account,action,body,now,(lambda:kite) if kite else forbidden,forbidden,forbidden,{})


def test_stop_persists_across_restart_and_late_hedge_fills(tmp_path,market):
    store,row,broker,now=setup(tmp_path,market)
    repo=Repository(store.path)
    repo.initialize('A')
    repo.initialize('B')
    eid=row['id']
    before=advance(store,'A',eid,broker,lambda *a:None,now,confirmed=True)
    with pytest.raises(PermissionError):
        call(repo,now,eid,account='B')
    assert call(repo,now,eid)['stopped']
    assert call(repo,now,eid)['stopped']
    with pytest.raises(PermissionError):
        store.save(before)
    broker.fill('1')
    broker.fill('2')
    restarted=ProtectedExecutionRepository(store.path)
    result=refresh_status(restarted,'A',eid,broker)
    assert result['entry_stopped'] and not result['can_continue']
    assert result['state']=='RECOVERY_READY'
    advance(restarted,'A',eid,broker,lambda *a:pytest.fail('No new entry'),now)
    assert len(broker.orders)==2


def test_stop_before_registration(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    assert call(repo,now,None,preview_id=body['preview_id'])['stopped']
    with pytest.raises(PermissionError,match='stopped'):
        place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    assert not broker.orders


def test_release_only_after_empty_broker_check(tmp_path,market):
    store,row,broker,now=setup(tmp_path,market)
    repo=Repository(store.path)
    repo.initialize('A')
    eid=row['id']
    row.update(nifty3_preview_id='review',strategy_id='demo')
    row['preview']['session_fingerprint']=hashlib.sha256(b'demo').hexdigest()
    store.save(row)
    repo.claim_submission('A','review')
    repo.link_submission('A','review',eid)
    broker.place_order=lambda p: (_ for _ in ()).throw(TimeoutError())
    result=advance(store,'A',eid,broker,lambda *a:None,now,confirmed=True)
    assert result['state']=='RECONCILIATION_REQUIRED'
    call(repo,now,eid)
    other={'tradingsymbol':'BANKNIFTYOTHER'}
    match={'tradingsymbol':row['legs'][0]['payload']['tradingsymbol']}
    orders,trades,positions=[other],[],[]
    kite=SimpleNamespace(profile=lambda:dict(user_id='demo'),orders=lambda:orders,
                         trades=lambda:trades,positions=lambda:dict(net=positions,day=[]))
    later=now+timedelta(minutes=3)
    with pytest.raises(PermissionError,match='two minutes'):
        call(repo,now,eid,'release-empty',kite)
    for rows in (orders,trades,positions):
        rows.append(match)
        with pytest.raises(PermissionError,match='Matching'):
            call(repo,later,eid,'release-empty',kite)
        rows.pop()
    assert call(repo,later,eid,'release-empty',kite)['released']
    assert refresh_status(store,'A',eid,broker)['state']=='CLOSED'
    assert not store.owned_symbols('A') and not broker.orders


def test_duplicate_check_targets_exact_instruments(market):
    from nifty_options_engine.ticket import build_ticket
    from nifty3.domain import execution_risk_config
    selection,context,cfg=market
    selection['mode']='LIVE'
    cfg=execution_risk_config(cfg,dict(execution_mode='LIVE'))
    cfg['live_enabled']=True
    context.update(session_fingerprint='demo',live_ack_enabled=True,live_risk_gate=dict(allowed=True))
    order=dict(exchange='NFO',tradingsymbol='NIFTY99999PE',transaction_type='BUY',status='OPEN')
    context['orders']=[order]
    assert build_ticket(selection,context,cfg)['eligible']
    order['tradingsymbol']=selection['hedge_pe']
    assert not build_ticket(selection,context,cfg)['eligible']
    order['status']='CANCELLED'
    assert build_ticket(selection,context,cfg)['eligible']


def test_bulk_stop_keeps_open_unresolved_and_history(tmp_path,market):
    store,row,broker,now=setup(tmp_path,market)
    repo=Repository(store.path)
    repo.initialize('A')
    repo.initialize('B')
    def create(name,state,account='A',origin='NIFTY3'):
        r=store.create_basket_review(account,row['preview'],'LIVE')
        r.update(state=state,origin=origin)
        if state=='RECONCILIATION_REQUIRED':
            r['legs'][0]['status']='SUBMISSION_UNKNOWN'
        store.save(r)
        repo.claim_submission(account,name)
        repo.link_submission(account,name,r['id'])
        return r['id']
    unknown=create('unknown','RECONCILIATION_REQUIRED')
    empty=create('empty','VALIDATED')
    opened=create('open','OPEN')
    other=create('other','VALIDATED','B')
    unrelated=create('unrelated','VALIDATED',origin='BANKNIFTY')
    for i in range(31):
        create(str(i),'CLOSED')
    pending=repo.save_preview('A',{},now)
    result=call(repo,now,None,'stop-and-clean')
    assert {r['execution_id'] for r in result['active']}=={unknown,opened}
    assert store.get('A',empty)['state']=='CLOSED'
    assert repo.submission('A','empty')==(True,empty)
    assert store.get('A',unknown)['entry_stopped_at']
    assert not store.get('A',opened).get('entry_stopped_at')
    assert not store.get('B',other).get('entry_stopped_at')
    assert not store.get('A',unrelated).get('entry_stopped_at')
    with pytest.raises(PermissionError):
        repo.update_preview('A',pending)
    assert call(repo,now,None,'stop-and-clean')['stopped']==0
    assert not broker.orders


def test_review_reports_exact_reservation_without_polling_kite(tmp_path,market):
    store,row,broker,now=setup(tmp_path,market)
    repo=Repository(store.path)
    repo.initialize('A')
    earlier=store.create_basket_review('A',row['preview'],'LIVE')
    earlier.update(origin='NIFTY3',state='RECONCILIATION_REQUIRED',entry_stopped_at=now.isoformat())
    earlier['legs'][0]['status']='SUBMISSION_UNKNOWN'
    store.save(earlier)
    report=call(repo,now,row['id'],'execution-status')
    assert report['conflict']['id']==earlier['id']
    assert all(l['contract'] in report['note'] for l in report['legs'])
    assert not report['can_continue'] and not broker.orders


@pytest.mark.parametrize('kind,definite', [('preflight',True),('permission',True),('input',True),('timeout',False),('server',False)])
def test_first_buy_distinguishes_decline_from_unknown(tmp_path,market,monkeypatch,kind,definite):
    import kite_broker_adapter as adapter
    from kiteconnect.exceptions import PermissionException,InputException,OrderException
    from nifty3.execution import status
    store,row,_,now=setup(tmp_path,market)
    monkeypatch.setenv('TRADING_APP_DB_PATH',str(tmp_path/'isolated.db'))
    monkeypatch.setattr(adapter,'pre_order_risk_check',lambda *a,**kw:SimpleNamespace(allowed=True))
    calls=[]
    class SDK:
        def positions(self):
            if kind=='preflight':raise TimeoutError('private details')
            return {'net':[]}
        def orders(self):return []
        def place_order(self,**payload):
            calls.append(payload)
            if kind=='permission':raise PermissionException('private details',code=403)
            if kind=='input':raise InputException('private details',code=400)
            if kind=='server':raise OrderException('private details',code=500)
            raise TimeoutError('private details')
    broker=adapter.KiteBrokerAdapter(SDK(),paper_trading=False,account_id='A')
    result=advance(store,'A',row['id'],broker,lambda *a:None,now,confirmed=True)
    assert len(calls)==(0 if kind=='preflight' else 1)
    assert result['state']==('CLOSED' if definite else 'RECONCILIATION_REQUIRED')
    assert result['legs'][0]['status']==('REJECTED' if definite else 'SUBMISSION_UNKNOWN')
    assert all(l['status']=='NOT_SUBMITTED' for l in result['legs'][1:])
    assert 'private details' not in str(result)
    assert status(result)['note'] and not status(result)['can_continue']
    assert bool(store.owned_symbols('A')) != definite
