"""Income modes exercise local market and broker doubles only."""
from datetime import timedelta
from copy import deepcopy
import pytest
from banknifty import income
from banknifty.journal import Journal
from test_banknifty import NOW,m,dispatch,income_v2_config
from test_banknifty_live import SDK


def test_defaults_and_same_window():
    p=income.validate({})
    assert (p['mode'],p['years'],p['horizon'])==('BALANCED',2,10)
    assert [income.threshold(k,p) for k in income.WEIGHTS]==[80,90,0]
    assert all(sum(w)==100 for w in income.WEIGHTS.values())
    assert income.threshold('CONSERVATIVE',dict(p,conservative=95))==95
    assert income.threshold('OPPORTUNITY',dict(p,opportunity=72))==72
    path=income.coverage([(5,1),(1,5)]+[(1,1)]*3,5,5)
    assert (path['pe_safe'],path['ce_safe'],path['joint'])==(80,80,60)
    with pytest.raises(ValueError):
        income.validate(dict(weights=dict(income.WEIGHTS,BALANCED=[40,20,10,0])))
    assert income.score(None,p['weights']['BALANCED']) is None
    assert income.score(dict(history=90,reward=50,efficiency=10,resilience=50),p['weights']['BALANCED'])==60


def test_purged_walk_forward():
    windows=[(2,2)]*131
    a=income.walk_forward(windows,10,income.DEFAULTS,4,4)
    windows[-1]=(6,9)
    b=income.walk_forward(windows,10,income.DEFAULTS,4,4)
    assert a['BALANCED']['forecast']==b['BALANCED']['forecast']==100
    assert a['BALANCED']['realized']==100 and b['BALANCED']['realized']==0
    assert income.walk_forward(windows,20,income.DEFAULTS,4,4)['BALANCED']['count']==0


@pytest.fixture
def session(tmp_path,monkeypatch,m):
    from banknifty.movement import calculate
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    monkeypatch.setattr('banknifty.market.classify',lambda *_:'SIDEWAYS')
    db=tmp_path/'test.db'
    now=[NOW]
    kite=SDK(m)
    for leg,k in zip(kite.master,[47300,47500,53300,53000]):
        leg['strike']=k
        leg['tradingsymbol']=f"BANKNIFTY27JAN{k}{leg['instrument_type']}"
    historic=kite.historical_data
    def history(token,start,end,interval):
        if interval=='day' and (end-start).days>500:
            return [dict(date=end-timedelta(days=i),open=50000,close=50001,high=50200,low=49800)
                    for i in range(800) if (end-timedelta(days=i)).weekday()<5]
        return historic(token,start,end,interval)
    kite.historical_data=history
    raw=kite.quote
    def quote(keys):
        data=raw(keys)
        for q in data.values():
            q['timestamp']=now[0]
        return data
    kite.quote=quote
    for name in ('place_order','modify_order','cancel_order','place_gtt','modify_gtt','delete_gtt'):
        setattr(kite,name,lambda *a,**k:pytest.fail('broker write'))
    def call(action,**args):
        return dispatch(db,'demo',action,args,kite,kite.master,income_v2_config({}),lambda k,f,t:f(),lambda:now[0])
    def scan(target=500):
        policy=dict(positional=True,lots=1,holding='POSITIONAL',basis='INR_NET_PROFIT',value=target,
                    risk=dict(otm=4,optimizer='BALANCED'))
        return call('scan',best_fit=True,expiry=m['expiry'],policy=policy)['income']
    return call,scan,kite,now,Journal(db,'demo')


def test_comparison_and_no_trade(session):
    call,scan,kite,now,repo=session
    result=scan()
    assert set(result['winners'])==set(income.WEIGHTS),result['reasons']
    assert len({c['id'] for c in result['winners'].values()})==1
    for key,c in result['winners'].items():
        info=c['income']
        assert info['joint']==100 and info['mode']==key
        assert info['pe_otm']==pytest.approx(5) and info['ce_otm']==pytest.approx(6)
        assert len(info['stress']['rows'])>=7 and 0<=info['score']<=100
        assert c['quick']['checks']['loss']=='PASS' and c['lots']==1
    p=call('income-settings')
    assert p['settings']['mode']=='BALANCED'
    saved=call('income-settings',save=dict(revision=0,settings=dict(mode='CONSERVATIVE',target=1000000)))
    assert saved['settings']['mode']=='CONSERVATIVE'
    assert not scan(99999)['winners']
    assert call('income-settings')['settings']['mode']=='CONSERVATIVE'
    assert not kite.sent and not repo.records()


@pytest.mark.parametrize('mode',list(income.WEIGHTS))
def test_execution_reference_and_test_isolation(session,mode):
    call,scan,kite,now,repo=session
    results=scan()
    assert mode in results['winners'],results['reasons']
    c=results['winners'][mode]
    args=dict(policy=c['policy'],symbols=c['symbols'],expiry=c['expiry'])
    r=call('dry-run',mode='TEST',operation='start',**args)
    assert r['state']=='READY',r['blocks']
    for step in ('countdown','submit','close'):
        if step=='submit':
            now[0]+=timedelta(seconds=11)
        r=call('dry-run',mode='TEST',operation=step,test_run_id=r['test_run_id'],version=r['version'])
    assert r['income']['mode']==mode and r['state']=='TEST_CLOSED'
    assert not repo.records()
    ticket=call('review',**args)
    assert ticket['review'],ticket['selected']['blocks']
    assert repo.get(repo.owner,ticket['review'])['preview']['income']['mode']==mode
    if mode=='BALANCED':
        key=ticket['review']
        call('countdown',id=key,ack=True)
        row=repo.get(repo.owner,key)
        row['reviewed_at']=row['countdown']=now[0].isoformat()
        repo.save(row)
        now[0]+=timedelta(seconds=11)
        assert call('enter',id=key,ack=True)['state']=='OPEN'
        assert call('close',id=key,ack=True)['active'][0]['state']=='CLOSED'
        assert call('history')['income_modes']['BALANCED']['count']==1
    assert not kite.sent




def test_changed_policy_and_research_require_new_pick(session):
    call,scan,kite,now,repo=session
    c=scan()['winners']['BALANCED']
    assert c['final_margin']<=c['margin']
    assert c['income']['liquidation_net'] is not None
    args=dict(symbols=c['symbols'],expiry=c['expiry'],quick=True)
    with pytest.raises(ValueError,match='Basket settings changed'):
        call('preview',policy=dict(c['policy'],value=501),**args)
    call('income-settings',save=dict(revision=0,settings=dict(horizon=5)))
    with pytest.raises(ValueError,match='Research settings changed'):
        call('preview',policy=c['policy'],**args)
    assert not kite.sent and not repo.records()

