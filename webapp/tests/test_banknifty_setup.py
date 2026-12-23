from datetime import datetime,timedelta,timezone
from threading import RLock
from types import SimpleNamespace
import pytest

from banknifty.setup import KEY,handle,with_policy
from banknifty.live import authorization

@pytest.fixture
def panel(monkeypatch):
    for key in ('PROFILE','KITE_USER_ID','LIVE','RECOVERY_WORKER','APPROVAL_DATE'):
        monkeypatch.delenv('BANKNIFTY_'+key,raising=False)
    saved={}
    profiles={k:dict(BANKNIFTY_LIVE_ENABLED=True,KITE_CONFIRM_LIVE_ORDER='YES') for k in ['a','b']}
    now=[datetime(2026,12,19,18,29,tzinfo=timezone.utc)]
    def clock():
        return now[0]
    def client(k):
        return SimpleNamespace(profile=lambda:dict(user_id=k,exchanges=['NFO'],products=['NRML'])),{}
    def request(action='read',account='a',**body):
        return handle(account,dict(body,action=action,account=account),profiles,lambda:saved,
                      saved.update,RLock(),clock,client)
    def access(k):
        return authorization(k,client(k)[0],lambda:with_policy(k,profiles[k],saved),
                             dict(live_enabled=True),clock,'NORMAL')
    return request,access,now,saved


def test_plus_test_permission_alone_cannot_approve_live():
    settings={}
    profiles={'a':dict(NIFTY_CONDOR_TEST=True,KITE_CONFIRM_LIVE_ORDER='YES'),
              'b':dict(KITE_CONFIRM_LIVE_ORDER='YES')}
    clock=lambda:datetime(2026,12,19,8,tzinfo=timezone.utc)
    client=lambda _: (SimpleNamespace(profile=lambda:dict(user_id='mock',exchanges=['NFO'],products=['NRML'])),{})
    def request(account='a',action='read'):
        body=dict(account=account,action=action,revision=0,ack=True,inherit=True,today='2026-12-19')
        return handle(account,body,profiles,lambda:settings,settings.update,RLock(),clock,client)
    assert request()['plus_test'] and not request('b')['plus_test']
    with pytest.raises(ValueError):
        request(action='approve')
    profiles['a']['NIFTY_PLUS_LIVE_ENABLED']=True
    result=request(action='approve')
    assert result['approved'] and result['plus_enabled'] and not result['bank_enabled']
    assert not request('b')['approved']


def test_live_test_is_explicit_and_profile_scoped(panel):
    request,access,now,saved=panel
    day=request()['today']
    body=dict(revision=0,today=day,inherit=True,ack=True,live_test=True)
    with pytest.raises(ValueError,match='real-money'):
        request('approve',**body)
    approved=request('approve',test_ack=True,separate_positions=True,**body)
    assert approved['live_test'] and approved['separate_positions']
    assert not request(account='b')['live_test']
    permit=access('a')
    assert permit.test_day()==day
    assert permit.separate_positions()
    now[0]+=timedelta(minutes=1)
    assert permit.test_day() is None and not request()['live_test']
    assert not permit.separate_positions()
    assert permit(False)
    with pytest.raises(ValueError):
        permit(True)


def test_activation_without_restart(panel):
    request,access,now,saved=panel
    permit=access('a')
    result=request('save',enabled=True,user='a',worker=True,revision=0)
    assert result['bound'] and result['worker'] and not result['approved']
    assert saved[KEY]['a']['binding']!='a'
    assert permit(False)
    with pytest.raises(ValueError):
        permit(True)
    request('approve',ack=True,today=result['today'],revision=1)
    assert permit(True)
    assert not request(account='b')['enabled']
    with pytest.raises(ValueError):
        access('b')(True)
    request('revoke',revision=2)
    assert permit(False)
    with pytest.raises(ValueError):
        permit(True)
    request('approve',ack=True,today=result['today'],revision=3)
    now[0]+=timedelta(minutes=1)
    assert not request()['approved']
    with pytest.raises(ValueError):
        permit(True)
    with pytest.raises(ValueError):
        request('approve',ack=True,today=result['today'],revision=4)


def test_stale_and_wrong_account(panel):
    request,access,now,saved=panel
    with pytest.raises(ValueError):
        request('save',revision=0,user='b',enabled=True)
    result=request('save',revision=0,user='a',enabled=True)
    for rev,ack in ((1,False),(0,True)):
        with pytest.raises(ValueError):
            request('approve',revision=rev,ack=ack,today=result['today'])
    request('approve',revision=1,ack=True,today=result['today'])
    off=request('save',revision=2,enabled=False)
    assert not off['approved'] and not off['enabled'] and access('a')(False)


def test_legacy_cannot_reenable_after_revoke(panel,monkeypatch):
    request,access,now,saved=panel
    for k,v in dict(PROFILE='a',KITE_USER_ID='a',LIVE='YES',APPROVAL_DATE='2026-12-19').items():
        monkeypatch.setenv('BANKNIFTY_'+k,v)
    assert access('a')(True)
    request('revoke',revision=0)
    assert request()['managed']
    with pytest.raises(ValueError):
        access('a')(True)


def test_use_connected_profile_on_approval(panel):
    request,access,now,saved=panel
    initial=request()
    assert initial['inherit'] and not saved
    consent=dict(ack=True,today=initial['today'],inherit=True)
    state=request('approve',revision=0,**consent)
    assert state['bound'] and state['enabled'] and access('a')(True)
    assert not state['inherit'] and not request(account='b')['approved']
    request('save',revision=1,enabled=False)
    with pytest.raises(ValueError):
        request('approve',revision=2,**consent)
    assert access('a')(False)

def test_no_inheritance_over_environment_disable(panel,monkeypatch):
    request,_,_,_=panel
    monkeypatch.setenv('BANKNIFTY_PROFILE','a')
    assert not request()['inherit']
    with pytest.raises(ValueError):
        request('approve',revision=0,ack=True,today=request()['today'],inherit=True)
