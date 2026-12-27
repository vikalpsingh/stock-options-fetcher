"""V6 with synthetic quotes, orders and disposable ledgers only."""
from datetime import timedelta
import pytest
from banknifty.quick import limit, funding
from test_banknifty_live import desk, NOW, m


@pytest.mark.parametrize('price,buy,expected',[(100,True,100),(100,False,101),
                                              (100.025,True,100.05),(100.05,False,101.10)])
def test_strict_tick(price,buy,expected):
    assert limit(dict(last_price=price,tick_size=.05),buy)==expected
    with pytest.raises(ValueError):
        limit(dict(tick_size=.05),buy)


def test_prefix_peak():
    class Broker:
        def basket_order_margins(self,payload):
            return {'initial':{'total':[100,200,900,300][len(payload)-1]},'final':{'total':80}}
    assert funding(Broker(),[1,2,3,4])==900


@pytest.mark.parametrize('desk',['BOTH'],indirect=True)
def test_connectivity_and_review(desk,monkeypatch):
    call,kite,key,repo=desk
    c=repo.owned(key)['preview']
    args=dict(symbols=c['symbols'],expiry=c['expiry'],lots=1)
    for fn in ('place_order','cancel_order','modify_order','place_gtt','modify_gtt','delete_gtt'):
        monkeypatch.setattr(kite,fn,lambda *a,**kw:pytest.fail('unexpected broker write'),raising=False)
    result=call('connectivity',**args)
    assert result['writes']==0 and all(result['checks'].values())
    assert c['quick']['checks']==dict.fromkeys(('otm','profit','margin','loss'),'PASS')
    assert [r['actual'] for r in c['quick']['ranges'].values()]==[5,5]
    assert c['profit']==pytest.approx(c['credit']-c['costs'])
    assert c['quick']['floor']+c['quick']['deterioration']==pytest.approx(c['profit'])
    assert [l['price'] for l in c['legs']]==[39.5,39.5,81.35,86.4]
    for policy,gate in [({'risk':{'otm':6}},'otm'),({'basis':'INR_NET_PROFIT','value':9999},'profit'),
                        ({'risk':{'per_lot':100}},'loss')]:
        blocked=call('review',policy=policy,**args)
        assert not blocked['review'] and blocked['selected']['quick']['checks'][gate]=='FAIL'
    original=kite.margins()
    kite.margins=lambda:original
    original['equity']['available']['cash']=0
    assert call('review',**args)['selected']['quick']['checks']['margin']=='FAIL'
    del original['equity']['available']['cash']
    assert call('review',**args)['selected']['quick']['checks']['margin']=='UNAVAILABLE'
    assert not kite.sent


@pytest.mark.parametrize('desk',['BOTH'],indirect=True)
def test_one_proposal_and_stale_recheck(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.master[0]['bid']-=1
    kite.master[2]['bid']-=1
    p=call('modify',id=key)['proposal']
    assert len(p['changes'])==2 and all(o['price']==39.5 for o in kite.sent)
    kite.master[0]['bid']-=1
    with pytest.raises(ValueError,match='changed'):
        call('modify',id=key,ack=True,action_confirm=True,proposal=p)
    assert all(o['price']==39.5 for o in kite.sent)
    fresh=call('modify',id=key)['proposal']
    result=call('modify',id=key,ack=True,action_confirm=True,proposal=fresh,selected=['1'])
    assert '1/1 confirmed' in result['message']
    assert [o['price'] for o in kite.sent]==[37.5,39.5]
    assert repo.owned(key)['approved_orders'][0]['price']==39.5


def test_timeout_does_not_cancel_and_cancel_does_not_exit(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.fill(0,15)
    repo.save(dict(repo.owned(key),basket_consent=(NOW-timedelta(seconds=80)).isoformat()))
    response=call('monitor')['active'][0]
    assert response['entry_stop'] and kite.sent[0]['status']=='OPEN'
    with pytest.raises(ValueError):
        call('cancel-entry',id=key,ack=False)
    def cancel(variety,order_id):
        assert order_id=='1'
        kite.sent[0]['status']='CANCELLED'
        return order_id
    kite.cancel_order=cancel
    call('cancel-entry',id=key,ack=True)
    assert len(kite.sent)==1 and repo.owned(key)['legs'][0]['filled']==15
    assert repo.owned(key)['state']=='RECOVERY_READY'
    call('close',id=key,ack=True)
    assert len(kite.sent)==2 and kite.sent[1]['quantity']==15


def test_revalidation_stops_changed_limit(desk):
    call,kite,key,repo=desk
    kite.master[1]['bid']+=1
    with pytest.raises(ValueError,match='changed'):
        call('enter',id=key,ack=True)
    assert not kite.sent



def test_withdrawn_countdown_cannot_enter(desk):
    call,kite,key,repo=desk
    c=repo.owned(key)['preview']
    new=call('review',symbols=c['symbols'],expiry=c['expiry'],policy=c['policy'])['review']
    assert call('countdown',id=new,ack=True)['state']=='COUNTDOWN'
    with pytest.raises(ValueError):
        call('countdown',id=new,ack=True)
    assert call('cancel-countdown',id=new)['state']=='CANCELLED'
    with pytest.raises(ValueError,match='cancelled'):
        call('enter',id=new,ack=True)
    assert not kite.sent


@pytest.mark.parametrize('desk',['BOTH'],indirect=True)
def test_two_price_changes_one_approval(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    for i in [0,2]:
        kite.master[i]['bid']-=1
    proposal=call('modify',id=key)['proposal']
    result=call('modify',id=key,proposal=proposal,action_confirm=True,ack=True)
    assert '2/2 confirmed' in result['message']
    assert repo.owned(key)['execution_metrics']['modifications']==2
    assert [o['price'] for o in kite.sent]==[38.5,38.5]
    with pytest.raises(ValueError):
        call('modify',id=key,proposal=proposal,action_confirm=True,ack=True)


def test_filled_hedge_short_repriced_at_current_ltp(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.fill(0)
    kite.master[1]['bid']+=1
    call('monitor')
    assert kite.sent[1]['price']==82.35
    assert repo.owned(key)['approved_orders'][1]['price']==81.35
    kite.fill(1)
    call('monitor')
    stats=repo.owned(key)['execution_metrics']
    assert 'complete' in stats and stats['filled_credit']==pytest.approx((82.35-39.5)*30)


def test_review_exit_depth_only_after_entry(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    for i in (0,1):
        kite.fill(i)
        call('monitor')
    call('close',ack=True,id=key)
    assert len(kite.sent)==3 and kite.sent[2]['transaction_type']=='BUY'
    kite.master[1]['bid']+=2
    proposal=call('modify',id=key)['proposal']
    assert proposal['exit'] and proposal['changes'][0]['price']==83
    assert kite.sent[2]['price']==81
    call('modify',id=key,ack=True,action_confirm=True,selected=['3'],proposal=proposal)
    assert len(kite.sent)==3 and kite.sent[2]['price']==83
    kite.fill(2)
    call('monitor')
    assert kite.sent[3]['transaction_type']=='SELL'
    kite.master[0]['bid']-=2
    proposal=call('modify',id=key)['proposal']
    call('modify',id=key,ack=True,action_confirm=True,selected=['4'],proposal=proposal)
    assert kite.sent[3]['price']==37
    kite.fill(3)
    assert call('monitor')['active'][0]['state']=='CLOSED'


def test_partial_fill_cash_loss_latches_stop(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.fill(0,15)
    original=kite.margins()
    original['equity']['available']['cash']=0
    kite.margins=lambda:original
    result=call('monitor')['active'][0]
    assert 'funding' in result['entry_stop'] and result['funding_update']['cash']==0
    kite.fill(0)
    call('monitor')
    assert len(kite.sent)==1
