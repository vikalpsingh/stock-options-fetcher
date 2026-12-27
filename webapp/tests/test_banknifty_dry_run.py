"""Local-only scenarios. Every real broker write method is a tripwire."""
import json
from datetime import timedelta
import pytest
from test_banknifty import NOW,m,dispatch,income_v2_config
from test_banknifty_live import SDK


@pytest.fixture
def setup(tmp_path,m,monkeypatch):
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    kite=SDK(m)
    for l in kite.master[:4]:
        l['strike']+=2000 if l['instrument_type']=='CE' else -2000
        l['tradingsymbol']=f"BANKNIFTY27JAN{l['strike']}{l['instrument_type']}"
    for fn in ('place_order','modify_order','cancel_order','place_gtt','modify_gtt','delete_gtt'):
        setattr(kite,fn,lambda *a,**kw:pytest.fail('real broker write'))
    now=[NOW]
    selected=dict(symbols=[l['tradingsymbol'] for l in kite.master[:4]],expiry=m['expiry'],
                  policy=dict(lots=1,basis='INR_NET_PROFIT',value=500))
    raw=kite.quote
    def quotes(keys):
        book=raw(keys)
        for q in book.values():
            q['timestamp']=now[0]
        return book
    kite.quote=quotes
    def call(op,r=None,seconds=0,owner='demo',action='dry-run',**changes):
        now[0]+=timedelta(seconds=seconds)
        args=dict(operation=op,mode='TEST',price_source='tick',**selected)
        if r:
            args.update(test_run_id=r['test_run_id'],version=r['version'])
        args.update(changes)
        return dispatch(tmp_path/'isolated.db',owner,action,args,kite,kite.master,income_v2_config({}),
                        lambda k,f,t:f(),lambda:now[0])
    return call,kite


@pytest.mark.parametrize('scenario',['immediate','pending','partial'])
def test_full(setup,scenario):
    call,kite=setup
    initial=kite.positions()
    r=call('start',scenario=scenario)
    assert r['state']=='READY',r['blocks']
    assert r['summary']['Four gates']=='PASS'
    r=call('countdown',r)
    with pytest.raises(ValueError):
        call('submit',r,9)
    r=call('submit',r,1)
    if scenario!='immediate':
        assert r['state']=='PENDING',r['blocks']
        assert not any(e['step']=='SELL_ORDER_PREPARED' for e in r['logs'])
        with pytest.raises(ValueError):
            call('proposal',r,9)
        r=call('proposal',r,1)
        assert len(r['proposal'])==2
        before=r
        r=call('confirm',r)
        with pytest.raises(ValueError):
            call('confirm',before)
        if scenario=='partial':
            assert r['state']=='PENDING',r['blocks']
            r=call('keep',call('proposal',r,10))
    assert r['state']=='ACTIVE',r['blocks']
    r=call('mtm',r)
    r=call('close',r)
    assert r['state']=='TEST_CLOSED' and not r['positions'],r['blocks']
    assert kite.positions()==initial and r['real_writes']==0
    prepared=[l['payload'] for l in r['logs'] if l['step'].endswith('_PREPARED')]
    assert [p['transaction_type'] for p in prepared]==['BUY','BUY','SELL','SELL']*2
    assert [p['price'] for p in prepared[:4]]==[39.5,39.5,81.35,86.4]
    assert all(p['order_type']=='LIMIT' for p in prepared)
    assert all(e['test_run_id']==r['test_run_id'] for e in r['logs'])
    assert 'TEST-ORDER-' in json.dumps(r) and 'synthetic' not in json.dumps(r)


def test_denied(setup):
    call,kite=setup
    r=call('start')
    with pytest.raises(ValueError):
        call('status',r,owner='another')
    for action in ('review','enter','close','modify','cancel-entry','monitor','dry-run'):
        with pytest.raises(ValueError):
            call('start',r,mode='LIVE',action=action)
    assert call('cancel',call('countdown',r))['state']=='CANCELLED'
    kite.profile=lambda:(_ for _ in ()).throw(RuntimeError('PRIVATE_KEY'))
    r=call('start')
    assert r['state']=='BLOCKED' and not r['auth'] and 'PRIVATE_KEY' not in json.dumps(r)
    assert call('start',symbols=['BAD'])['state']=='FAILED'


def test_blocked(setup):
    call,kite=setup
    r=call('start',policy=dict(basis='INR_NET_PROFIT',value=99999))
    assert r['state']=='BLOCKED' and r['checks']['profit']=='FAIL'
    with pytest.raises(ValueError):
        call('countdown',r)
    r=call('submit',call('continue-blocked',r),10)
    assert r['state']=='ACTIVE' and r['blocks']
    assert call('close',r)['summary']['Four gates']=='FAIL'


@pytest.mark.parametrize('scenario',['credit-block','risk-block','pending','partial'])
def test_incomplete_close(setup,scenario):
    call,kite=setup
    r=call('submit',call('countdown',call('start',scenario=scenario)),10)
    assert r['state'] in ('STOPPED','PENDING'),r['blocks']
    assert not any(e['step']=='SELL_ORDER_PREPARED' for e in r['logs'])
    r=call('close',r)
    assert r['state']=='TEST_CLOSED' and not r['positions'],r['blocks']
    if scenario in ('partial','pending'):
        assert any(e['step']=='ORDER_CANCELLED_SIMULATED' for e in r['logs'])



def test_closed_snapshot(tmp_path,m,monkeypatch):
    from banknifty.journal import Journal
    kite=SDK(m)
    path=tmp_path/'closed.db'
    clock=[NOW+timedelta(days=1)]
    def run(op,previous=None):
        data=dict(mode='TEST',scenario='immediate',symbols=list(m['chain']),expiry=m['expiry'],
                  operation=op,policy=dict(basis='INR_NET_PROFIT',value=500))
        if previous:
            data.update(test_run_id=previous['test_run_id'],version=previous['version'])
        return dispatch(path,'demo','dry-run',data,None,[],income_v2_config({}),lambda k,f,t:f(),lambda:clock[0])
    dispatch(path,'demo','scan',{},kite,kite.master,income_v2_config({}),lambda k,f,t:f(),lambda:clock[0])
    r=run('start')
    assert r['state']=='BLOCKED' and r['source'].startswith('HISTORICAL'),r['blocks']
    assert not r['auth'] and r['checks']['margin']=='UNAVAILABLE'
    r=run('continue-blocked',r)
    clock[0]+=timedelta(seconds=11)
    r=run('submit',r)
    assert r['state']=='ACTIVE',r['blocks']
    r=run('close',r)
    assert r['state']=='TEST_CLOSED' and not kite.sent and r['blocks']
    assert not Journal(path,'demo').records()


def test_mode_barrier():
    from banknifty.dry_broker import DryRunAdapter,KiteReads
    from trade_protected_execution import _check_mode
    fake=DryRunAdapter(dict(test_run_id='TEST-X',orders={},contracts={}),None)
    with pytest.raises(PermissionError):
        _check_mode(dict(id='TEST-X',mode='LIVE'),fake)
    with pytest.raises(PermissionError):
        _check_mode(dict(id='TEST-X',mode='TEST'),object())
    with pytest.raises(PermissionError):
        _check_mode(dict(id='TEST-Y',mode='TEST'),fake)
    for name in ('place_order','cancel_order','modify_order','place_gtt','modify_gtt','delete_gtt'):
        assert not hasattr(KiteReads(type('Trap',(),{name:lambda:None})()),name)




def test_reprice_requires_current_quote(setup):
    call,kite=setup
    r=call('start',scenario='pending',price_source='quotes')
    r=call('submit',call('countdown',r),10)
    kite.master[0]['bid']-=.1
    r=call('proposal',r,10)
    kite.master[0]['bid']-=.1
    r=call('confirm',r)
    assert r['state']=='PROPOSAL' and r['logs'][-1]['step']=='PROPOSAL_STALE'
    assert call('confirm',r)['state']=='ACTIVE'
    assert not kite.sent

