"""Optimizer tests use the temporary HCredit desk and injected Kite stub only."""
from datetime import timedelta
import pytest
from test_bnf_hcredit import hc, m, NOW
from banknifty.hcredit_optimizer import combinations, rank
from banknifty.sequence import optimize

SMART=dict(method=7,smart=True,offset=300,width=600,timeout=10)


def sample(prices,qty=30):
    return [dict(option_type=kind,transaction_type=side,strike=k,price=px,quantity=qty,
                 tradingsymbol=str(k)+kind,expiry='2027-01-25')
            for (kind,side,k),px in zip([('PE','BUY',62500),('PE','SELL',63100),
                                         ('CE','BUY',64300),('CE','SELL',63700)],prices)]


def test_all_paths():
    plan=optimize(sample([750,940.05,660.4,894.05]),500,breakdown=True)
    assert len({tuple(p['order']) for p in plan['paths']})==6
    for p in plan['paths']:
        for kind in ('PE','CE'):
            assert p['order'].index('BUY '+kind)<p['order'].index('SELL '+kind)
        assert p['losses'][-1]==pytest.approx(5789)
    assert max(p['peak'] for p in plan['paths'])==pytest.approx(42812)
    assert plan['peak']==pytest.approx(32610.5)
    assert plan['symbols']==['62500PE','63100PE','64300CE','63700CE']
    plan=optimize(sample([15,280,15,320]),500,breakdown=True)
    assert plan['peak']<10000<max(p['peak'] for p in plan['paths'])


def test_weighted_and_blocked():
    assert len(set(combinations({})))==16
    assert combinations(dict(offsets=[600],widths=[400]))==[(600,400)]
    assert rank([]) is None
    good=dict(blocks=[],peak=8500,net=8200,pop=45,loss=3800,spread=1)
    other=dict(good,peak=9500,net=8300,pop=40,loss=3700,spread=2)
    assert rank([dict(good,blocks=['stale']),dict(good,pop=None)]) is None
    assert rank([good,other])==good and good['score']==65


def prices(kite):
    for leg in kite.master:
        if leg['strike'] in (49700,50300):
            leg['bid']=318
        if leg['strike'] in (49100,50900):
            leg['bid']=15


def test_grid(hc):
    call,kite,_=hc
    prices(kite)
    d=call('scan',settings={},smart_grid={})
    report=d['optimizer']
    assert len(report['rows'])==16
    assert report['best'] is None
    assert all(r['blocks'] for r in report['rows'])
    c=report['rows'][3]
    assert len(c['paths'])==6 and c['steps'][-1]['risk']==pytest.approx(c['loss'])
    assert c['gross']==(318-16)*60
    assert not kite.sent


@pytest.fixture
def contained(monkeypatch):
    from banknifty import strategy_action_recommendation_service as svc, hcredit_optimizer as opt
    info=dict(live=True,history=dict(levels={90:.2,95:.3}),config=svc.settings({}),
              iv=dict(current=15,m15=0),rank=20,range=dict(status='Inside range'))
    monkeypatch.setattr(svc,'assess',lambda *args:info)
    monkeypatch.setattr(opt,'stress',lambda *args:dict(worst=-1,breach=False,stop=500))
    return info


def test_smart_market_recheck(hc,contained):
    call,kite,_=hc
    prices(kite)
    d=call('scan',settings=SMART,smart_grid=dict(offsets=[300],widths=[600]))
    assert d['optimizer']['best']==0,d['optimizer']
    c=d['candidates'][7]
    contained['iv']['m15']=1
    r=call('review',settings=SMART,expiry=c['expiry'],symbols=c['symbols'])
    assert not r['review'] and 'Sharp IV' in str(r['selected']['blocks'])
    assert not kite.sent


@pytest.mark.parametrize('mode',['PAPER','LIVE','timeout'])
def test_serial_smart_roundtrip(hc,mode,tmp_path,contained):
    timeout=mode=='timeout'
    if timeout:
        mode='LIVE'
    from banknifty.journal import Journal
    call,kite,repo=hc
    prices(kite)
    if mode=='PAPER':
        repo=Journal(tmp_path/'isolated.db','demo')
    def request(action,**kw):
        return call(action,mode=mode,settings=SMART,**kw)
    c=request('scan')['candidates'][7]
    assert c['eligible'],c['blocks']
    key=request('review',expiry=c['expiry'],symbols=c['symbols'])['review']
    request('countdown',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.get(repo.owner,key),reviewed_at=earlier,countdown=earlier))
    request('enter',id=key,ack=True,serial_ack=True)
    if timeout:
        cancelled=[]
        def cancel_order(variety,order_id):
            cancelled.append(order_id)
            kite.sent[int(order_id)-1]['status']='CANCELLED'
            return order_id
        kite.cancel_order=cancel_order
        kite.fill(0,15)
        repo.save(dict(repo.get(repo.owner,key),basket_consent=(NOW-timedelta(seconds=100)).isoformat()))
        for _ in range(2):
            request('monitor',serial_id=key)
        assert cancelled==['1'] and len(kite.sent)==1
        assert repo.get(repo.owner,key)['state']=='RECOVERY_READY'
        return
    if mode=='LIVE':
        for i,symbol in enumerate(c['sequence']['symbols']):
            assert len(kite.sent)==i+1 and kite.sent[i]['tradingsymbol']==symbol
            kite.fill(i,15)
            request('monitor',serial_id=key)
            assert len(kite.sent)==i+1
            kite.fill(i)
            request('monitor',serial_id=key)
    assert repo.get(repo.owner,key)['state']=='OPEN'
    request('close',id=key,expiry=c['expiry'],ack=True)
    if mode=='LIVE':
        for i in range(4,8):
            assert kite.sent[i]['transaction_type']==('BUY' if i<6 else 'SELL')
            kite.fill(i)
            request('monitor')
    else:
        assert not kite.sent
    assert repo.get(repo.owner,key)['state']=='CLOSED'


def test_fields_distinguish_page_and_account_limits():
    from banknifty.hcredit import risk_summary, settings
    c=dict(stage_cap=10000,margin=40000,budget=dict(basket_limit=10000,
           sides=dict(PE=dict(limit=10000),CE=dict(limit=10000))))
    def checks(**changes):
        p=settings(changes)
        report=risk_summary(c,p,8000,9000,11000,dict(PE=12000,CE=8000),60000,100000)
        return {key for issue in report['issues'] for key in issue['fields']}
    assert checks()=={'loss','target','stop','ratio'}
    assert checks(target=50,credit=9000,ce=7000,allocation=30)=={'credit','loss','ce','allocation'}
    assert checks(target=50,lots=2,credit=4000)==set()
