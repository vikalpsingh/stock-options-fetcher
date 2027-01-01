"""Synthetic broker only, temporary SQLite; never imports app.py."""
from copy import deepcopy
from datetime import timedelta
import pytest
from test_nifty_ticket_service import market
from test_nifty3_execution import setup
from nifty3.repository import Repository
from nifty3 import submission
from nifty3.execution import advance,status
REAL_VALIDATOR = submission.validator_for


def prepared(tmp_path,market,monkeypatch):
    executions,row,broker,now=setup(tmp_path,market)
    repo=Repository(executions.path);repo.initialize('A')
    repo.save_config('A',{'execution_mode':'LIVE'})
    ticket=deepcopy(row['preview']);ticket.update(mode='LIVE',eligible=True)
    legs=[dict(symbol=p['tradingsymbol'],side=p['transaction_type'],quantity=p['quantity'],limit=p['price']) for p in ticket['order_payloads']]
    saved=repo.save_preview('A',dict(config={'execution_mode':'LIVE'},selection={},legs=legs,
                        risk_eligible=True,maximum_loss=ticket['max_loss']),now-timedelta(seconds=11))
    monkeypatch.setattr(submission,'preview',lambda *a:dict(risk_eligible=True,legs=legs))
    monkeypatch.setattr(submission,'build_ticket',lambda *a:deepcopy(ticket))
    def persist(path,account,t):
        r=executions.create_basket_review(account,t,'LIVE');r['strategy_id']='synthetic';return executions.save(r)
    monkeypatch.setattr(submission,'persist_review',persist)
    monkeypatch.setattr(submission,'sync_execution_fills',lambda *a:None)
    monkeypatch.setattr(submission,'validator_for',lambda *a:lambda r,s:None)
    monkeypatch.setattr(submission,'KiteBrokerAdapter',lambda *a,**kw:broker)
    saved.update(prices_refreshed_at=(now-timedelta(seconds=1)).isoformat(),submit_until=(now+timedelta(seconds=9)).isoformat())
    repo.update_preview('A',saved)
    body=dict(preview_id=saved['preview_id'],confirmation=True,live_ack=True,manual_exit_ack=True)
    context=lambda *a:dict(live_ack_enabled=True,session_fingerprint='test',now=now)
    return repo,executions,broker,now,body,context


def test_initial_submission_duplicate_and_hedge_first(tmp_path,market,monkeypatch):
    repo,executions,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    args=(repo,'A',body,now,lambda:object(),lambda:[],context,{})
    r=submission.place(*args)
    assert len(broker.orders)==2 and all(o['transaction_type']=='BUY' for o in broker.orders)
    assert submission.place(*args)['execution_id']==r['execution_id']
    assert len(broker.orders)==2
    broker.fill('1');broker.fill('2',65)
    advance(executions,'A',r['execution_id'],broker,lambda *a:None,now)
    assert len(broker.orders)==2
    broker.fill('2')
    advance(executions,'A',r['execution_id'],broker,lambda *a:None,now)
    assert len(broker.orders)==4 and all(o['transaction_type']=='SELL' for o in broker.orders[2:])


@pytest.mark.parametrize('key,value',[('confirmation',False),('manual_exit_ack',False),('live_ack',False),('live_ack','CONFIRM'),('live_ack','true')])
def test_explicit_consent(tmp_path,market,monkeypatch,key,value):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    body[key]=value
    with pytest.raises(PermissionError):submission.place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    assert not broker.orders


def test_live_permission_and_registration_claim(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    with pytest.raises(PermissionError):
        submission.place(repo,'A',body,now,lambda:None,lambda:[],lambda *a:dict(now=now,live_ack_enabled=False),{})
    assert not broker.orders
    assert repo.claim_submission('A',body['preview_id'])
    with pytest.raises(PermissionError):submission.place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    assert not broker.orders


@pytest.mark.parametrize('failure',['ack','fingerprint','funds','quote','session'])
def test_continuation_revalidates_guardrails(tmp_path,market,monkeypatch,failure):
    repo,executions,broker,now,body,_=prepared(tmp_path,market,monkeypatch)
    # Use the real validator, not the orchestration test's injected validator.
    module=submission
    monkeypatch.setattr(module,'sync_execution_fills',lambda *a:None)
    approved=[];monkeypatch.setattr(module,'approve_entry',lambda *a:approved.append(True))
    row=executions.recent_baskets('A')[0]
    row['preview']['session_fingerprint']='test'
    context=dict(now=now,live_ack_enabled=True,session_fingerprint='test',margin=100,
                 broker_available_margin=10000,broker_available_funds=1000000,
                 quotes={'NFO:'+l['payload']['tradingsymbol']:dict(timestamp=now) for l in row['legs']})
    monkeypatch.setattr(module,'get_nse_market_session',lambda n:dict(new_entries_allowed=failure!='session'))
    if failure=='ack':context['live_ack_enabled']=False
    if failure=='fingerprint':context['session_fingerprint']='other'
    if failure=='funds':context['broker_available_funds']=1
    if failure=='quote':
        for q in context['quotes'].values():q['timestamp']=now-timedelta(seconds=16)
    with pytest.raises(PermissionError):
        REAL_VALIDATOR(repo,'A',[],lambda *a:context,{},now)(row,'SELL')
    assert not approved and not broker.orders


def test_status_route_syncs_reconciled_fills(tmp_path,market,monkeypatch):
    from nifty3.service import dispatch
    import kite_broker_adapter
    import nifty_options_engine.service as shared
    repo,executions,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    result=submission.place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    broker.fill('1')
    monkeypatch.setattr(kite_broker_adapter,'KiteBrokerAdapter',lambda *a,**kw:broker)
    synced=[]
    monkeypatch.setattr(shared,'sync_execution_fills',lambda path,row:synced.append(row))
    response=dispatch(repo,'A','execution-status',dict(csrf=repo.state('A')['csrf'],execution_id=result['execution_id']),now,lambda:None,lambda:[],context,{})
    assert len(synced)==1
    assert any(l['filled']>0 and l['trades'] for l in synced[0]['legs'])
    assert not response['all_filled'] and len(broker.orders)==2


def test_review_keeps_strikes_and_prices_when_market_moves(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    saved=repo.get_preview('A',body['preview_id'],now)
    saved['dynamic_selection']={'decision':'REVIEW'}
    saved['config'].update(strike_selection='TREND_ADJUSTED')
    repo.update_preview('A',saved)
    monkeypatch.setattr('nifty3.readiness.calculate',lambda *a:{'confirmed_regime':{'entry_allowed':True}})
    monkeypatch.setattr('nifty3.selection_policy.apply_policy',lambda basket:basket)
    moved=deepcopy(saved)
    for leg in moved['legs']:
        leg['limit']+=1 if leg['side']=='BUY' else -1
    monkeypatch.setattr(submission,'preview',lambda *a:moved)
    submission.place(repo,'A',body,now,lambda:object(),lambda:[],context,{})
    assert len(broker.orders)==2
    assert {o['tradingsymbol']:o['price'] for o in broker.orders}=={
        leg['symbol']:leg['limit'] for leg in saved['legs'] if leg['side']=='BUY'}


def test_changed_quantity_cannot_submit(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    saved=repo.get_preview('A',body['preview_id'],now)
    saved['legs'][0]['quantity']+=1
    repo.update_preview('A',saved)
    with pytest.raises(PermissionError,match='quantity changed'):
        submission.place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    assert not broker.orders
