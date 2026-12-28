"""Isolated journals, mock adapters and fixed exchange clocks only."""
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_bnf_hcredit import hc,m,NOW,open_mock_basket
from banknifty.hcredit_monitor import authorize,protection,recovery_exit,evaluate_exit
from banknifty.live import LiveJournal
from banknifty.journal import Journal,run_once
from nifty_options_engine.market_session import get_nse_market_session


def request(row,**flags):
    p=protection(row,NOW)
    c=row['preview']
    return dict(id=row['id'],mode=row['mode'],expiry=c['expiry'],enabled=True,ack=True,
                version=p['version'],target=c['hcredit']['target'],stop=c['hcredit']['stop'],
                timing=p['timing'],**flags)


def test_restart_disarm_and_version(hc,tmp_path):
    call,kite,repo=hc
    key,_=open_mock_basket(hc)
    a=request(repo.owned(key),profit=True)
    for k,v in [('ack',False),('stop',1),('version',1),('id','other'),('timing',{})]:
        with pytest.raises((ValueError,PermissionError)):
            call('monitor',hc_authorize=dict(a,**{k:v}))
    assert call('monitor',hc_authorize=a)['protection']['status']=='DEGRADED'
    fresh=LiveJournal(tmp_path/'isolated.db','demo')
    assert fresh.owned(key)['hc_auth']['enabled']
    assert call('monitor')['active'][0]['protection']['heartbeat'] is None
    call('monitor',worker=True)
    assert protection(fresh.owned(key),NOW)['status']=='SERVER MONITOR ACTIVE'
    assert protection(fresh.owned(key),NOW+timedelta(minutes=2))['degraded']
    revoke=dict(a,enabled=False,version=1)
    with pytest.raises((ValueError,PermissionError)):
        authorize(LiveJournal(tmp_path/'isolated.db','another'),revoke,NOW,'LIVE')
    assert call('monitor',hc_authorize=revoke)['protection']['status']=='DISARMED'
    with pytest.raises((ValueError,PermissionError)):
        call('monitor',hc_authorize=a)
    for l in kite.master[4:6]:
        l['bid']=130
    call('monitor',worker=True)
    assert len(kite.sent)==4


def test_short_first_restart_and_rejection(hc):
    call,kite,repo=hc
    key,_=open_mock_basket(hc)
    call('monitor',hc_authorize=request(repo.owned(key),loss=True))
    for l in kite.master[4:6]:
        l['bid']=200
    call('monitor',worker=True)
    assert recovery_exit(repo.owned(key))
    assert repo.owned(key)['exit_reason']=='STOP_LOSS'
    kite.fill(4,15)
    kite.fill(5)
    for _ in range(2):
        call('monitor',worker=True,exits_only=True)
    assert len(kite.sent)==6
    kite.fill(4)
    call('monitor',worker=True,exits_only=True)
    assert [o['transaction_type'] for o in kite.sent[6:]]==['SELL','SELL']
    kite.sent[6]['status']='REJECTED'
    kite.fill(7)
    for _ in range(2):
        call('monitor',worker=True,exits_only=True)
    assert len(kite.sent)==8
    assert protection(repo.owned(key),NOW)['status']=='RECONCILIATION REQUIRED'


def test_stale_time_trigger_and_recovery(hc,monkeypatch):
    call,kite,repo=hc
    key,_=open_mock_basket(hc)
    row=repo.owned(key)
    row['preview']['policy']['holding']='INTRADAY'
    row['basket_consent']=(NOW-timedelta(days=1)).isoformat()
    repo.save(row)
    call('monitor',hc_authorize=request(repo.owned(key),time=True))
    quote=kite.quote
    monkeypatch.setattr(kite,'quote',lambda keys:{})
    call('monitor',worker=True)
    row=repo.owned(key)
    assert row['exit_reason']=='TIME_EXIT' and not row.get('exit_legs')
    assert protection(row,NOW)['degraded']
    monkeypatch.setattr(kite,'quote',quote)
    call('monitor',worker=True,exits_only=True)
    assert len(kite.sent)==6


def test_unknown_exit_submission(hc):
    call,kite,repo=hc
    key,_=open_mock_basket(hc)
    call('monitor',hc_authorize=request(repo.owned(key),profit=True))
    for l in kite.master[4:6]:
        l['bid']=130
    kite.timeout=True
    call('monitor',worker=True)
    assert repo.owned(key)['exit_reason']=='PROFIT_TARGET'
    for _ in range(2):
        call('monitor',worker=True,exits_only=True)
    assert len({o['tradingsymbol'] for o in kite.sent[4:]})==len(kite.sent)-4
    assert all(o['transaction_type']=='BUY' for o in kite.sent[4:])


def test_concurrent_trigger_and_broker_drop(hc,monkeypatch):
    call,kite,repo=hc
    key,_=open_mock_basket(hc)
    call('monitor',hc_authorize=request(repo.owned(key),profit=True))
    for l in kite.master[4:6]:
        l['bid']=130
    barrier=Barrier(2)
    def submit(_):
        row=repo.owned(key)
        value=dict(asof=NOW.isoformat(),net=5000,covered=True,incomplete=False,
                   hc_limits=dict.fromkeys('abcd'),prices=dict.fromkeys('abcd'),target_inr=100)
        barrier.wait(timeout=10)
        try:
            evaluate_exit(repo,row,value,NOW,get_nse_market_session(NOW),True)
            return True
        except PermissionError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(submit,[1,2]))==1
    with monkeypatch.context() as patch:
        patch.setattr(kite,'orders',lambda:(_ for _ in ()).throw(ConnectionError()))
        call('monitor',worker=True,exits_only=True)
        assert len(kite.sent)==4 and repo.owned(key)['exit_reason']=='PROFIT_TARGET'
    for _ in range(2):
        call('monitor',worker=True,exits_only=True)
    assert len(kite.sent)==6


def test_two_paper_accounts_no_browser_and_two_leg_exit(hc,monkeypatch,tmp_path):
    import json
    from test_hcredit_optimizer import prices
    from banknifty import hcredit_dynamic as dynamic
    call,kite,_=hc
    prices(kite)
    monkeypatch.setattr(dynamic,'classify',lambda *args:dict(regime='STRONG_BULLISH',action='EVALUATE',
                       reasons=[],expected=200,gap90=50,gap95=100))
    monkeypatch.setattr(dynamic,'stress_path',lambda *args:[dict(gap90=0,gap95=0)])
    def req(action,**kw):
        return call(action,mode='PAPER',settings={},**kw)
    d=req('scan',dynamic=dict(event='CLEAR'))['dynamic']
    r=d['rows'][d['selected']]
    sel=dict(symbols=r['symbols'],lots=r['lots'],regime=d['regime'],options=dict(event='CLEAR'),
             day=NOW.date().isoformat(),gap={})
    key=req('review',symbols=r['symbols'],selection=sel,expiry=d['expiry'])['review']
    path=tmp_path/'isolated.db'
    repo=Journal(path,'demo')
    req('countdown',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.get(repo.owner,key),reviewed_at=earlier,countdown=earlier))
    req('enter',id=key,ack=True)
    row=repo.get(repo.owner,key)
    assert len(row['legs'])==2
    # Seed an independent second account fixture without bypassing the
    # one-open-PAPER-basket-per-profile rule.
    other=Journal(path,'second')
    copy=dict(row,id='second-key',account_id=other.owner)
    with other.connect() as db:
        db.execute('INSERT INTO trade_protected_execution VALUES(?,?,?,?,?)',
                   (copy['id'],other.owner,'second-request',copy['version'],json.dumps(copy)))
    for store,basket in [(repo,row),(other,copy)]:
        authorize(store,request(basket,profit=True),NOW,'PAPER')
    seen=set()
    def client(account):
        seen.add(account)
        return kite
    run_once(path,client,lambda:NOW)
    assert seen=={'demo','second'}
    for l in kite.master:
        if l['tradingsymbol']==r['symbols'][1]:
            l['bid']=100
    run_once(path,client,lambda:NOW)
    run_once(path,client,lambda:NOW)
    for store,basket in [(repo,row),(other,copy)]:
        closed=store.get(store.owner,basket['id'])
        assert closed['state']=='CLOSED' and closed['exit_reason']=='PROFIT_TARGET'
        assert [l['payload']['transaction_type'] for l in closed['exit_legs']]==['BUY','SELL']
    assert not kite.sent


def test_position_drift_and_offline_disarm(hc,tmp_path):
    from banknifty.service import dispatch
    call,kite,repo=hc
    key,_=open_mock_basket(hc)
    a=request(repo.owned(key),profit=True,loss=True)
    call('monitor',hc_authorize=a)
    kite.drift=True
    for l in kite.master[4:6]:
        l['bid']=130
    call('monitor',worker=True)
    assert repo.owned(key)['state']=='RECONCILIATION_REQUIRED'
    assert len(kite.sent)==4
    def offline(**body):
        return dispatch(tmp_path/'isolated.db','demo','monitor',dict(mode='LIVE',**body),
                        None,[],{},None,lambda:NOW,hcredit=True)
    status=offline(hc_status=True)['active'][0]['protection']
    assert status['degraded'] and status['status']=='RECONCILIATION REQUIRED'
    assert not offline(hc_authorize=dict(a,version=1,enabled=False))['protection']['enabled']
    kite.drift=False
    call('monitor',worker=True)
    call('monitor',worker=True)
    assert len(kite.sent)==4

