"""Offline NIFTY 3.0 close tests using the protected executor and fill ledger."""
import hashlib
from types import SimpleNamespace
import pytest

from test_nifty_ticket_service import market
from test_nifty3_execution import setup
from nifty3.execution import advance
from nifty3.repository import Repository
from nifty3.service import dispatch
from nifty_options_engine.ledger import NiftyStrategyRepository


@pytest.fixture
def opened(tmp_path, market, monkeypatch):
    store,row,broker,now=setup(tmp_path,market)
    original_fill=broker.fill
    def fill(oid,quantity=None):
        previous=broker.fills[oid]
        original_fill(oid,quantity)
        trade=broker.fills[oid][0]
        trade.update(trade_id=oid+'-'+str(len(previous)),fill_timestamp=now.isoformat(),
                     quantity=trade['quantity']-sum(t['quantity'] for t in previous))
        broker.fills[oid]=previous+[trade]
    broker.fill=fill
    repo=Repository(store.path)
    repo.initialize('A')
    repo.save_config('A',dict(execution_mode='LIVE',entries_enabled=False))
    eid=row['id']
    ledger=NiftyStrategyRepository(store.path)
    ledger.ensure_schema()
    ticket=row['preview']
    ticket['selection']['mode']='LIVE'
    ticket['session_fingerprint']=hashlib.sha256(b'demo').hexdigest()
    row['strategy_id']=ledger.create_strategy('A',eid,'IRON_CONDOR',ticket['legs'],'LIVE')
    row['nifty3_preview_id']='demo-review'
    store.save(row)
    repo.claim_submission('A','demo-review')
    repo.link_submission('A','demo-review',eid)
    for i in (0,2,4):
        if i:
            broker.fill(str(i-1))
            broker.fill(str(i))
        current=advance(store,'A',eid,broker,lambda *_:None,now,confirmed=True)
    assert current['state']=='OPEN'
    from nifty_options_engine.service import load_market_context
    monkeypatch.setattr('nifty_options_engine.market_session.get_nse_market_session',
                        lambda at:dict(regular_session_open=True))
    session=dict(user_id='demo')
    opts={}
    def positions():
        totals={}
        for order in broker.orders:
            symbol=order['tradingsymbol']
            totals[symbol]=totals.get(symbol,0)+order['filled_quantity']*(1 if order['transaction_type']=='BUY' else -1)
        return dict(net=[dict(tradingsymbol=s,product='NRML',exchange='NFO',quantity=q) for s,q in totals.items() if q])
    sdk=SimpleNamespace(profile=lambda:session,positions=positions,orders=broker.get_orders,
                        quote=broker.get_quote,order_trades=broker.get_order_trades,
                        place_order=lambda **payload:broker.place_order(payload)['order_id'])
    master=[dict(l,name='NIFTY',tick_size=.05,instrument_type=l['option_type']) for l in ticket['legs']]
    def context(selection,master):
        result=load_market_context(sdk,'A',store.path,selection,{},now,master,live_ack_enabled=True,exit_only=True)
        return {**result,**opts}
    def call(action='close-status',**body):
        return dispatch(repo,'A',action,dict(csrf=repo.state('A')['csrf'],execution_id=eid,**body),now,
                        lambda:sdk,lambda:master,context,{})
    return call,broker,session,opts


def test_two_stage_exit(opened):
    call,broker,session,opts=opened
    def confirm(review):
        return call('close',confirmation=True,review_id=review['review_id'])
    review=call('close-review')
    assert review['stage']=='SHORTS' and len(review['prices'])==2
    with pytest.raises(PermissionError):
        call('close',review_id=review['review_id'])
    assert len(broker.orders)==4
    assert confirm(review)['state']=='EXIT_PENDING'
    assert [o['transaction_type'] for o in broker.orders[4:]]==['BUY','BUY']
    with pytest.raises(PermissionError):
        confirm(review)
    broker.fill('5',65)
    broker.fill('6')
    assert call()['state']=='PARTIALLY_CLOSED'
    with pytest.raises(PermissionError):
        call('close-review')
    assert len(broker.orders)==6
    broker.fill('5')
    review=call('close-review')
    assert review['stage']=='HEDGES'
    confirm(review)
    assert [o['transaction_type'] for o in broker.orders[6:]]==['SELL','SELL']
    broker.fill('7')
    broker.fill('8')
    assert call()['state']=='CLOSED'
    assert not any(l['remaining'] for l in call()['legs'])
    assert len(broker.orders)==8


def test_permissions_and_review_change(opened):
    call,broker,session,opts=opened
    session['user_id']='wrong'
    with pytest.raises(PermissionError):call('close-review')
    session['user_id']='demo'
    for k,v in [('market_open',False),('live_ack_enabled',False),('positions',[]),('quotes',{})]:
        opts[k]=v
        with pytest.raises(PermissionError):call('close-review')
        opts.clear()
    stale=call('close-review')
    call('close-review')
    with pytest.raises(PermissionError):call('close',confirmation=True,review_id=stale['review_id'])
    assert len(broker.orders)==4


def test_rejected_short_remains_protected(opened):
    call,broker,_,_=opened
    review=call('close-review')
    call('close',confirmation=True,review_id=review['review_id'])
    broker.fill('5')
    broker.orders[5]['status']='REJECTED'
    assert call()['state']=='EXIT_RECOVERY_READY'
    assert len(broker.orders)==6
    recovery=call('close-review')
    assert recovery['stage']=='SHORTS' and len(recovery['prices'])==1
    call('close',confirmation=True,review_id=recovery['review_id'])
    assert len(broker.orders)==7 and broker.orders[-1]['transaction_type']=='BUY'


def test_unknown_write_not_retried(opened):
    call,broker,_,_=opened
    review=call('close-review')
    attempts=[]
    def uncertain(payload):
        attempts.append(payload)
        raise TimeoutError
    broker.place_order=uncertain
    result=call('close',confirmation=True,review_id=review['review_id'])
    assert result['state']=='RECONCILIATION_REQUIRED'
    with pytest.raises(PermissionError):
        call('close',confirmation=True,review_id=review['review_id'])
    assert len(attempts)==1
