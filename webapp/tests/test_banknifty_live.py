"""All clients injected. Risk, P&L and execution databases are disposable."""
import pytest
from datetime import timedelta
from monthly_risk_control import MonthlyRiskRepository
from banknifty.live import LiveJournal, authorization
from test_banknifty import Feed, NOW, m, dispatch, income_v2_config


class SDK(Feed):
    def __init__(self,market):
        super().__init__(market)
        self.sent=[]
        self.timeout=False
        self.drift=False

    def place_order(self,**p):
        oid=str(len(self.sent)+1)
        self.sent.append(dict(p,order_id=oid,status='OPEN',filled_quantity=0))
        if self.timeout:
            self.timeout=False
            raise TimeoutError()
        return oid

    def modify_order(self,variety,order_id,price):
        assert variety=='regular'
        order=self.sent[int(order_id)-1]
        assert order['status']=='OPEN'
        order['price']=price
        return order_id

    def profile(self):
        return dict(user_id='synthetic',exchanges=['NFO'],products=['NRML'])

    def instruments(self,exchange):
        return self.master

    def get_gtts(self):
        return []

    def orders(self):
        return self.sent

    def fill(self,i,qty=None):
        o=self.sent[i]
        o.update(filled_quantity=qty or o['quantity'],status='OPEN' if qty else 'COMPLETE')

    def order_trades(self,oid):
        o=self.sent[int(oid)-1]
        return [dict(o,trade_id='t'+oid,quantity=o['filled_quantity'],average_price=o['price'])]*2 if o['filled_quantity'] else []

    def positions(self):
        net={}
        for o in self.sent:
            p=net.setdefault(o['tradingsymbol'],dict(o,quantity=0,average_price=o['price'],pnl=0))
            p['quantity']+=o['filled_quantity']*(1 if o['transaction_type']=='BUY' else -1)
        return {'net':[] if self.drift else list(net.values())}


@pytest.fixture
def desk(tmp_path,m,monkeypatch,request):
    side=getattr(request,"param","PE")
    plus_test=side=='PLUS_TEST'
    if plus_test:
        side='PLUSBOTH'
    testing=side=='BANK_TEST'
    if testing:
        side='BOTH'
    if side=='BOTH':
        monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    serial=side=='BANK_SERIAL'
    default_bank=serial or side=='BANK_DEFAULT'
    balanced=default_bank or side in ('PLUS_BALANCED','BANK_BALANCED')
    if balanced:
        side='PLUSBOTH' if side=='PLUS_BALANCED' else 'BOTH'
        if default_bank:
            # Exercise the real session counter against a synthetic next-year calendar.
            monkeypatch.setattr('nifty_options_engine.market_session.calendar_2027',
                                lambda:({'2027-01-26':'Test holiday'},NOW.date(),'fixture'))
        else:
            monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
        for leg in m['chain'].values():
            if default_bank:
                short=leg['strike'] in (49500,50500)
                leg['strike']=50000+(1 if leg['instrument_type']=='CE' else -1)*(2500 if short else 2800)
                leg['bid']=170 if short else 39
                if serial:
                    # Both hedges cost 10,112 with fees. PE first peaks at 9,062.
                    ask=205 if leg['instrument_type']=='PE' else 115
                    leg['bid']=ask+130 if short else ask-1
            else:
                leg['strike']+=1500 if leg['instrument_type']=='CE' else -1500
            prefix='NIFTY' if side=='PLUSBOTH' else 'BANKNIFTY'
            leg['tradingsymbol']=f"{prefix}27JAN{leg['strike']}{leg['instrument_type']}"
        m['chain']={l['tradingsymbol']:l for l in m['chain'].values()}
    auto=side=='AUTO'
    if auto:
        side='PLUSBOTH'
        monkeypatch.setenv('BANKNIFTY_RECOVERY_WORKER','YES')
    if side!="PE":
        monkeypatch.setattr("banknifty.market.classify",lambda *_:"SIDEWAYS" if side=="BOTH" else "STRONG_BEAR")
    db=tmp_path/'isolated.db'
    monkeypatch.setenv('TRADING_APP_DB_PATH',str(db))
    risk=MonthlyRiskRepository(db)
    risk.ensure_schema()
    risk.upsert_snapshot('demo',NOW.date())
    from banknifty.index_spec import BANK, PLUS
    index=PLUS if side.startswith("PLUS") else BANK
    kite=SDK(m)
    if index==BANK and not balanced:
        for leg in kite.master[:4]:
            leg['strike']+=2000 if leg['instrument_type']=='CE' else -2000
            leg['tradingsymbol']=f"BANKNIFTY27JAN{leg['strike']}{leg['instrument_type']}"
    if index==PLUS:
        side=side.removeprefix("PLUS") or "PE"
        monkeypatch.setattr("banknifty.market.classify",lambda *_:{"PE":"STRONG_BULL","CE":"STRONG_BEAR","BOTH":"SIDEWAYS"}[side])
        for contract in kite.master:
            contract.update(name="NIFTY",tradingsymbol=contract["tradingsymbol"].replace("BANKNIFTY","NIFTY"))
        original=kite.quote
        def quotes(keys):
            data=original(keys)
            if PLUS.spot in keys:
                data[PLUS.spot].update(last_price=50000,instrument_token=102)
            return data
        kite.quote=quotes
    for k,v in dict(BANKNIFTY_KITE_USER_ID='synthetic',BANKNIFTY_PROFILE='demo',BANKNIFTY_LIVE='YES',
                    BANKNIFTY_APPROVAL_DATE=NOW.date().isoformat()).items():
        monkeypatch.setenv(k,v)
    cfg=income_v2_config(dict(live_enabled=True))
    settings=dict(KITE_CONFIRM_LIVE_ORDER='YES',BANKNIFTY_LIVE_ENABLED=True)
    if plus_test:
        settings['NIFTY_CONDOR_TEST']=True
        kite.test_settings=settings
    if testing:
        from banknifty.setup import KEY,policy
        settings[KEY]=dict(policy('demo',settings),live_test_day=NOW.date().isoformat())
        kite.test_settings=settings[KEY]
    permit=authorization('demo',kite,settings,cfg,lambda:NOW,'NORMAL')
    cache={}
    def cached(k,f,t):
        if k not in cache:
            cache[k]=f()
        return cache[k]
    def request(action,**body):
        return dispatch(db,'demo',action,dict(mode='LIVE',**body),kite,[] if action=='monitor' else kite.master,
                        cfg,cached,lambda:NOW,permit=permit,desk=index)
    policy=dict(auto=True,stop=1000,basis='INR_NET_PROFIT',value=200) if auto else {}
    if balanced:
        policy=dict(positional=True,holding='POSITIONAL',configured=True,lots=1,
                    basis='EARLY_EXIT_REALIZED_NET_PROFIT',value=1000,
                    risk=dict(optimizer='BALANCED',gap=200,ce_gap=300,otm=4))
        if index==BANK:
            policy['basis']='INR_NET_PROFIT'
    if default_bank:
        policy.update(value=7000,risk=dict(optimizer='BALANCED'))
        if serial: policy['serial']=True
    result=request('scan',find=balanced,side=side,policy=policy)
    assert not kite.sent
    c=result['ranked'][side][0]
    assert c['eligible'],c['blocks']
    key=request('review',symbols=c['symbols'],expiry=c['expiry'],
                policy=policy)['review']
    repo=LiveJournal(db,'demo',index)
    with pytest.raises(ValueError):
        request('enter',id=key,ack=True)
    row=repo.owned(key)
    if index==PLUS:
        assert row['origin']=='NIFTY_PLUS'
        with pytest.raises(ValueError):
            LiveJournal(db,'demo',BANK).owned(key)
    repo.save(dict(row,countdown=(NOW-timedelta(seconds=11)).isoformat(),reviewed_at=(NOW-timedelta(seconds=11)).isoformat()))
    return request,kite,key,repo


@pytest.mark.parametrize("desk",["PE","PLUS"],indirect=True)
def test_live_mock_kite_lifecycle(desk):
    call,kite,key,repo=desk
    kite.timeout=True
    call('enter',ack=True,id=key)
    with pytest.raises(ValueError):
        call('enter',ack=True,id=key)
    assert len(kite.sent)==1
    kite.fill(0,15)
    assert call('monitor')['active'][0]['state']=='HEDGE_PARTIAL'
    assert len(kite.sent)==1
    kite.fill(0)
    kite.drift=True
    call('monitor')
    assert len(kite.sent)==1
    kite.drift=False
    call('monitor')
    assert [o['transaction_type'] for o in kite.sent]==['BUY','SELL']
    kite.fill(1)
    assert call('monitor')['active'][0]['state']=='OPEN'
    call('close',id=key,ack=True)
    kite.fill(2,15)
    call('monitor')
    assert len(kite.sent)==3
    kite.fill(2)
    call('monitor')
    assert [o['transaction_type'] for o in kite.sent]==['BUY','SELL','BUY','SELL']
    kite.fill(3)
    assert call('monitor')['active'][0]['state']=='CLOSED'
    assert call('history')['trades'][0]['net']==pytest.approx(-510.5 if repo.desk.symbol=='BANKNIFTY' else -566)
    assert not call('monitor')['active']


def test_monthly_lock_after_hedge(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    kite.fill(0)
    with repo.connect() as db:
        db.execute('UPDATE monthly_risk_ledger SET hard_locked=1')
    call('monitor')
    assert len(kite.sent)==1
    call('close',id=key,ack=True)
    assert kite.sent[-1]['transaction_type']=='SELL'
    assert kite.sent[-1]['tradingsymbol']==kite.sent[0]['tradingsymbol']


@pytest.mark.parametrize('desk',['BOTH','CE','PLUSBOTH','PLUSCE','PLUS_BALANCED','BANK_BALANCED','PLUS_TEST'],indirect=True)
def test_condor_and_call(desk):
    call,kite,key,repo=desk
    is_test=hasattr(kite,'test_settings')
    if is_test:
        assert repo.owned(key)['preview']['live_test_day']==NOW.date().isoformat()
        with pytest.raises(ValueError,match='separately'):
            call('enter',ack=True,id=key)
        kite.test_settings['NIFTY_CONDOR_TEST']=False
        with pytest.raises(ValueError,match='setting changed'):
            call('enter',ack=True,test_ack=True,id=key)
        assert not kite.sent
        kite.test_settings['NIFTY_CONDOR_TEST']=True
    call('enter',ack=True,id=key,test_ack=is_test)
    count=len(repo.owned(key)['legs'])//2
    assert count==len(kite.sent)
    assert all(o['transaction_type']=='BUY' for o in kite.sent)
    for i in range(count):
        kite.fill(i)
        call('monitor')
        if i<count-1:
            assert len(kite.sent)==count
    for i in range(count,2*count):
        assert kite.sent[i]['transaction_type']=='SELL'
        kite.fill(i)
        call('monitor')
    assert repo.owned(key)['state']=='OPEN'
    call('close',ack=True,id=key)
    for i in range(2*count,3*count):
        assert kite.sent[i]['transaction_type']=='BUY'
        kite.fill(i)
        call('monitor')
        if i<3*count-1:
            assert len(kite.sent)==3*count
    for i in range(3*count,4*count):
        assert kite.sent[i]['transaction_type']=='SELL'
        kite.fill(i)
    assert call('monitor')['active'][0]['state']=='CLOSED'


@pytest.mark.parametrize('desk',['BANK_TEST'],indirect=True)
def test_separate_existing_positions_live_test(desk):
    call,kite,key,repo=desk
    c=repo.owned(key)['preview']
    existing=[]
    for i,(strike,qty,avg) in enumerate(((48000,30,20),(48100,-30,30))):
        symbol=f'BANKNIFTY27JAN{strike}PE'
        kite.master.append(dict(kite.master[0],tradingsymbol=symbol,strike=strike,
                                instrument_type='PE',instrument_token=800+i))
        existing.append(dict(tradingsymbol=symbol,quantity=qty,average_price=avg,product='NRML',
                             exchange='NFO',pnl=0))
    original=kite.positions
    kite.positions=lambda:dict(net=original()['net']+existing)
    def review():
        return call('review',symbols=c['symbols'],expiry=c['expiry'],policy=c['policy'])
    assert not review()['review']
    kite.test_settings['separate_positions']=True
    existing[0]['quantity']=15
    assert not review()['review']
    existing[0]['quantity']=30
    kite.sent.append(dict(tradingsymbol=existing[0]['tradingsymbol'],exchange='NFO',status='OPEN'))
    kite.positions=lambda:dict(net=existing)
    assert not review()['review']
    kite.sent.clear()
    kite.positions=lambda:dict(net=original()['net']+existing)
    result=review()
    assert result['selected']['separate_reserve']==2700
    assert result['review'],result['selected']['blocks']
    key=result['review']
    repo.save(dict(repo.owned(key),countdown=(NOW-timedelta(seconds=11)).isoformat(),reviewed_at=(NOW-timedelta(seconds=11)).isoformat()))
    kite.test_settings['separate_positions']=False
    with pytest.raises(ValueError,match='position setting changed'):
        call('enter',id=key,ack=True,test_ack=True)
    assert not kite.sent
    kite.test_settings['separate_positions']=True
    call('enter',id=key,ack=True,test_ack=True)
    for i in range(4):
        kite.fill(i)
        call('monitor')
    assert repo.owned(key)['state']=='OPEN'
    call('close',ack=True,id=key)
    for i in range(4,8):
        kite.fill(i)
        call('monitor')
    assert repo.owned(key)['state']=='CLOSED'
    assert repo.test_used(NOW.date().isoformat())
    c=repo.owned(key)['preview']
    assert not call('review',symbols=c['symbols'],expiry=c['expiry'],policy=c['policy'])['review']
    assert {o['tradingsymbol'] for o in kite.sent}==set(c['symbols'])
    assert [p for p in kite.positions()['net'] if p['quantity']]==existing


@pytest.mark.parametrize('desk',['BANK_TEST'],indirect=True)
def test_real_test_needs_fresh_consent_and_only_one_claim(desk):
    call,kite,key,repo=desk
    c=repo.owned(key)['preview']
    day=c['live_test_day']
    for changes in (dict(lots=2),dict(manual_trend=True)):
        result=call('review',symbols=c['symbols'],expiry=c['expiry'],policy=dict(c['policy'],**changes))
        assert not result['review'] and any('LIVE TEST' in b for b in result['selected']['blocks'])
    with pytest.raises(ValueError,match='separately'):
        call('enter',id=key,ack=True)
    kite.test_settings.pop('live_test_day')
    with pytest.raises(ValueError,match='setting changed'):
        call('enter',id=key,ack=True,test_ack=True)
    kite.test_settings['live_test_day']=day
    other=call('review',symbols=c['symbols'],expiry=c['expiry'],policy=c['policy'])['review']
    repo.save(dict(repo.owned(other),countdown=(NOW-timedelta(seconds=11)).isoformat(),reviewed_at=(NOW-timedelta(seconds=11)).isoformat()))
    assert not kite.sent
    call('enter',id=key,ack=True,test_ack=True)
    assert len(kite.sent)==2
    for o in kite.sent:
        o.update(status='REJECTED')
    call('monitor')
    assert repo.owned(key)['state']=='CLOSED' and repo.test_used(day)
    with pytest.raises(PermissionError,match='already attempted'):
        call('enter',id=other,ack=True,test_ack=True)
    assert len(kite.sent)==2
    assert not call('review',symbols=c['symbols'],expiry=c['expiry'],policy=c['policy'])['review']


@pytest.mark.parametrize('desk',['BOTH'],indirect=True)
def test_comparison_calendar_and_after_hours_do_not_send(desk,monkeypatch):
    call,kite,key,repo=desk
    preview=repo.owned(key)['preview']
    for count,reason in [(20,'20 trading'),(None,'unverified through expiry')]:
        monkeypatch.setattr('banknifty.condor.sessions',lambda *_:count)
        result=call('review',symbols=preview['symbols'],expiry=preview['expiry'],policy=preview['policy'])
        assert not result['review'] and any(reason in b for b in result['selected']['blocks'])
    monkeypatch.setattr('banknifty.live.get_nse_market_session',
                        lambda *_:dict(new_entries_allowed=False,regular_session_open=False))
    with pytest.raises(ValueError,match='Outside exchange session'):
        call('enter',ack=True,id=key)
    assert not kite.sent


@pytest.mark.parametrize('desk',['BOTH'],indirect=True)
def test_condor_broker_hedge_rejections_never_sell(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    assert len(kite.sent)==2
    for order in kite.sent:
        order.update(status='REJECTED',status_message='Mock broker rejection')
    call('monitor')
    assert repo.owned(key)['state']=='CLOSED'
    assert [o['transaction_type'] for o in kite.sent]==['BUY','BUY']


def test_rejected_short_and_orphan_recovery(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    kite.fill(0)
    call('monitor')
    kite.sent[1]['status']='REJECTED'
    assert call('monitor')['active'][0]['state']=='RECOVERY_READY'
    call('close',ack=True,id=key)
    assert kite.sent[2]['tradingsymbol']==kite.sent[0]['tradingsymbol']
    kite.fill(2)
    assert call('monitor')['active'][0]['state']=='CLOSED'


def test_unresolved_order_never_retried(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    kite.sent.clear()
    for _ in range(2):
        assert call('monitor')['active'][0]['state']=='RECONCILIATION_REQUIRED'
    assert not kite.sent


def test_disable_and_binding(desk,monkeypatch):
    call,kite,key,repo=desk
    monkeypatch.setenv('BANKNIFTY_LIVE','NO')
    with pytest.raises(ValueError):
        call('enter',ack=True,id=key)
    monkeypatch.setenv('BANKNIFTY_KITE_USER_ID','other')
    with pytest.raises(ValueError):
        call('monitor')
    assert not kite.sent


def test_shared_index_reservation(desk):
    from trade_protected_execution import ProtectedExecutionRepository
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    other=repo.owned(key)
    other.update(id='different',origin='NIFTY3')
    for leg in other['legs']:
        leg['payload']['tradingsymbol']=leg['payload']['tradingsymbol'].replace('BANKNIFTY','NIFTY')
    with pytest.raises(PermissionError,match='shared risk'):
        ProtectedExecutionRepository.claim_basket(repo,other)


def test_pending_gtt_and_buy_rejection(desk):
    call,kite,key,repo=desk
    kite.get_gtts=lambda:[dict(status='active',orders=[repo.owned(key)['legs'][0]['payload']])]
    with pytest.raises(ValueError,match='GTT'):
        call('enter',ack=True,id=key)
    assert not kite.sent
    kite.get_gtts=lambda:[]
    call('enter',ack=True,id=key)
    kite.sent[0]['status']='REJECTED'
    assert call('monitor')['active'][0]['state']=='CLOSED'
    assert len(kite.sent)==1


def test_exit_waits_for_net_positions(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    kite.fill(0)
    call('monitor')
    kite.fill(1)
    call('close',id=key,ack=True)
    kite.fill(2)
    positions=kite.positions
    kite.positions=lambda:dict(net=positions()['net']+[dict(kite.sent[1],quantity=-30)])
    call('monitor')
    assert len(kite.sent)==3
    kite.positions=positions
    call('monitor')
    kite.fill(3)
    kite.positions=lambda:dict(net=[dict(kite.sent[0],quantity=30)])
    assert call('monitor')['active'][0]['state']=='RECONCILIATION_REQUIRED'
    kite.positions=positions
    assert call('monitor')['active'][0]['state']=='CLOSED'


def test_activation_switch_and_diagnostics(desk,monkeypatch):
    from banknifty.live import activation_report
    call,kite,key,repo=desk
    cfg=income_v2_config(dict(live_enabled=True))
    settings=dict(KITE_CONFIRM_LIVE_ORDER='YES')
    permit=authorization('demo',kite,settings,cfg,lambda:NOW,'NORMAL')
    assert permit(False)
    with pytest.raises(ValueError,match='Enable LIVE entries'):
        permit(True)
    def report():
        return activation_report(repo.path,'demo',kite,settings,cfg,NOW,'NORMAL',False)
    def blockers():
        return [r['label'] for r in report()['checks'] if not r['ok'] and r['scope']!='optional']
    assert blockers()==['Profile LIVE switch']
    settings['BANKNIFTY_LIVE_ENABLED']=True
    assert permit(True) and not blockers()
    monkeypatch.delenv('BANKNIFTY_LIVE')
    monkeypatch.delenv('BANKNIFTY_APPROVAL_DATE')
    kite.profile=lambda:(_ for _ in ()).throw(RuntimeError('secret'))
    assert {'Deployment switch','Daily operator approval','Kite session','NFO access'}<=set(blockers())
    assert 'secret' not in str(report())
    assert not kite.sent


def test_profile_isolation():
    from pathlib import Path
    source=(Path(__file__).parents[1]/'app.py').read_text(encoding='utf-8-sig')
    saved={}
    ns=dict(Any=object,load_app_settings=lambda:saved,save_app_settings=saved.update,
            DEFAULT_KITE_ENV={},KITE_PROFILE_NAMES=['first','second'],DEFAULT_KITE_PROFILE='first',
            blank_kite_profile=lambda name:dict(VISIBLE_TABS=[]),shanti_default_kite_profile=dict,
            selected_kite_profile_name=lambda name:name,normalize_profile_visible_tabs=lambda tabs:tabs or [],
            default_nifty_income_enabled_for_profile=lambda name:False,
            default_nifty_grow_enabled_for_profile=lambda name:False,profile_flag=lambda v,d:bool(v))
    for name in ('load_kite_profiles','save_kite_profile'):
        start=source.index('def '+name+'(')
        exec(source[start:source.index('\ndef ',start)],ns)
    save=ns['save_kite_profile']
    flag='BANKNIFTY_LIVE_ENABLED'
    save('second',{flag:True})
    save('first',{})
    save('second',{'VISIBLE_TABS':['banknifty']})
    profiles=ns['load_kite_profiles']()
    assert profiles['second'][flag] and not profiles['first'][flag]
    save('second',{flag:False})
    assert not ns['load_kite_profiles']()['second'][flag]


def test_reprice_filled_hedge_preserves_sell_limit(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    kite.fill(0)
    # The new ask is above our filled hedge. The unfilled short still needs its limit.
    kite.master[0]['bid']+=2
    kite.master[1]['bid']-=2
    call('monitor')
    assert len(kite.sent)==1
    kite.master[1]['bid']+=2
    call('monitor')
    assert len(kite.sent)==1 and repo.owned(key)['entry_stop']


@pytest.mark.parametrize('desk',['BOTH'],indirect=True)
def test_partial_first_sell_waits_before_second(desk):
    call,kite,key,repo=desk
    call('enter',ack=True,id=key)
    kite.fill(0)
    kite.fill(1)
    first=call('monitor')['active'][0]
    assert first['state']=='SHORT_PENDING' and 'Waiting for Kite' in first['reason']
    kite.fill(2,15)
    assert call('monitor')['active'][0]['state']=='SHORT_PARTIAL'
    assert len(kite.sent)==3
    kite.fill(2)
    call('monitor')
    assert [o['transaction_type'] for o in kite.sent]==['BUY','BUY','SELL','SELL']


def test_modify_only_open(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.master[0]['bid']-=1
    def amend():
        proposal=call('modify',id=key)['proposal']
        return call('modify',id=key,proposal=proposal,action_confirm=True,ack=True)['message']
    assert 'confirmed' in amend()
    assert len(kite.sent)==1 and kite.sent[0]['price']==38.5
    kite.fill(0)
    assert call('monitor')['active'][0]['state']=='SHORT_PENDING'
    kite.master[1]['bid']+=1
    assert 'confirmed' in amend()
    assert len(kite.sent)==2 and kite.sent[1]['price']==82.35
    kite.fill(1)
    assert call('monitor')['active'][0]['state']=='OPEN'
    with pytest.raises(ValueError):
        call('modify',id=key)

def test_modify_timeout_blocks_retry(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.fill(0,15)
    kite.master[0]['bid']-=1
    proposal=call('modify',id=key)['proposal']
    assert proposal['changes'][0]['remaining']==15
    def timeout(**kwargs):
        raise TimeoutError()
    kite.modify_order=timeout
    call('modify',id=key,proposal=proposal,action_confirm=True,ack=True)
    assert call('monitor')['active'][0]['amending']
    with pytest.raises(ValueError):
        call('modify',id=key)
    assert len(kite.sent)==1

@pytest.mark.parametrize("lots",[2,3])
def test_multi_lot_execution(desk,lots):
    call,kite,key,repo=desk
    original=repo.owned(key)['preview']
    if lots==3:
        blocked=call('review',symbols=original['symbols'],expiry=original['expiry'],policy={'lots':lots})
        assert not blocked['review'] and blocked['selected']['budget']['sides']['PE']['excess']==751.5
    result=call('review',symbols=original['symbols'],expiry=original['expiry'],policy={'lots':lots,'risk':{'pe':16000}})
    assert result['review'],result['selected']['blocks']
    row=repo.owned(result['review'])
    repo.save(dict(row,countdown=(NOW-timedelta(seconds=11)).isoformat(),reviewed_at=(NOW-timedelta(seconds=11)).isoformat()))
    call('enter',id=result['review'],ack=True)
    assert [(o['transaction_type'],o['quantity']) for o in kite.sent]==[('BUY',30*lots)]
    kite.fill(0)
    call('monitor')
    assert [(o['transaction_type'],o['quantity']) for o in kite.sent]==[('BUY',30*lots),('SELL',30*lots)]


@pytest.mark.parametrize('desk',['BOTH'],indirect=True)
@pytest.mark.parametrize('wing',['PE','CE'])
def test_readonly_mtm_and_live_wing(desk,wing):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.fill(0)
    kite.fill(1)
    call('mtm')
    assert len(kite.sent)==2
    for i in (2,3):
        call('monitor')
        kite.fill(i)
    call('monitor')
    assert call('mtm')['active'][0]['entry_credit']==2662.5
    call('close',id=key,wing=wing,ack=True)
    assert kite.sent[4]['transaction_type']=='BUY' and kite.sent[4]['tradingsymbol'].endswith(wing)
    kite.fill(4,15)
    call('monitor')
    assert len(kite.sent)==5
    kite.fill(4)
    call('monitor')
    assert kite.sent[5]['transaction_type']=='SELL' and kite.sent[5]['tradingsymbol'].endswith(wing)
    kite.fill(5)
    r=call('monitor')['active'][0]
    assert r['state']=='OPEN' and r['covered'] and len(r['strikes'])==2
    call('close',id=key,ack=True)
    assert kite.sent[6]['transaction_type']=='BUY'
    kite.fill(6)
    call('monitor')
    assert kite.sent[7]['transaction_type']=='SELL'
    kite.fill(7)
    assert call('monitor')['active'][0]['state']=='CLOSED'

def test_manual_close_cancels_only_own_entry_and_recovers(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True)
    kite.fill(0,15)
    cancelled=[]
    def cancel_order(variety,order_id):
        cancelled.append(order_id)
        kite.sent[int(order_id)-1]['status']='CANCELLED'
        return order_id
    kite.cancel_order=cancel_order
    call('monitor',exits_only=True)
    assert not cancelled
    call('close',id=key,ack=True,background_exit=True)
    assert cancelled==['1']
    assert kite.sent[-1]['transaction_type']=='SELL' and kite.sent[-1]['quantity']==15
    kite.fill(1)
    result=call('monitor',exits_only=True)
    assert result['active'][0]['state']=='CLOSED'
    assert len(kite.sent)==2

@pytest.mark.parametrize('desk',['AUTO'],indirect=True)
@pytest.mark.parametrize('reason',['PROFIT_TARGET','STOP_LOSS','TIME_EXIT'])
def test_auto_index_exit(desk,reason):
    call,kite,key,repo=desk
    with pytest.raises(ValueError):
        call('enter',ack=True,id=key)
    call('enter',ack=True,id=key,auto_ack=True)
    for i in range(4):
        kite.fill(i)
        call('monitor')
    assert len(kite.sent)==4
    if reason=='TIME_EXIT':
        row=repo.owned(key)
        row['preview']['policy']['holding']='INTRADAY'
        row['basket_consent']=(NOW-timedelta(days=1)).isoformat()
        repo.save(row)
    for contract in kite.master:
        if contract['strike'] in (49500,50500):
            if reason!='TIME_EXIT':
                contract['bid']=45 if reason=='PROFIT_TARGET' else 150
    original=kite.quote
    kite.quote=lambda keys:{}
    call('monitor')
    assert len(kite.sent)==4
    kite.quote=original
    call('monitor')
    assert repo.owned(key)['exit_reason']==reason
    assert [o['transaction_type'] for o in kite.sent[4:]]==['BUY','BUY']
    kite.fill(4)
    kite.fill(5,15)
    call('monitor')
    assert len(kite.sent)==6
    kite.fill(5)
    call('monitor')
    call('monitor')
    assert [o['transaction_type'] for o in kite.sent[6:]]==['SELL','SELL']
    kite.fill(6)
    kite.fill(7)
    assert call('monitor')['active'][0]['state']=='CLOSED'


@pytest.mark.parametrize('desk',['AUTO'],indirect=True)
def test_auto_exit_disabled_worker_and_rejection(desk,monkeypatch):
    call,kite,key,repo=desk
    monkeypatch.setenv('BANKNIFTY_RECOVERY_WORKER','NO')
    with pytest.raises(ValueError,match='background recovery'):
        call('enter',ack=True,id=key,auto_ack=True)
    assert not kite.sent
    monkeypatch.setenv('BANKNIFTY_RECOVERY_WORKER','YES')
    call('enter',ack=True,id=key,auto_ack=True)
    for i in range(4):
        kite.fill(i)
        call('monitor')
    for contract in kite.master:
        if contract['strike'] in (49500,50500):
            contract['bid']=45
    call('monitor')
    kite.fill(4)
    kite.sent[5]['status']='REJECTED'
    for _ in range(3):
        call('monitor')
    assert len(kite.sent)==6
    assert repo.owned(key)['state']!='CLOSED'


@pytest.mark.parametrize('desk',['BANK_DEFAULT'],indirect=True)
def test_bank_default_four_leg_approval(desk,monkeypatch):
    call,kite,key,repo=desk
    c=repo.owned(key)['preview']
    assert c['target']==7000 and c['profit']==7453
    assert c['loss']==1547 and c['stage_loss']==6714.5 and c['stage_cap']==10000
    assert c['dte']==38 and c['condor']['sessions']>20
    def review(**changes):
        return call('review',symbols=c['symbols'],expiry=c['expiry'],policy=dict(c['policy'],**changes))
    assert not review(value=7454)['review']
    loss_block=review(risk=dict(c['policy']['risk'],basket=1546))
    assert not loss_block['review']
    assert any('Basket RISK LIMIT EXCEEDED' in b for b in loss_block['selected']['blocks'])
    assert not review(risk=dict(c['policy']['risk'],per_lot=6714))['review']
    with monkeypatch.context() as patch:
        patch.setattr('banknifty.condor.sessions',lambda *_:20)
        assert not review()['review']
        patch.setattr('banknifty.condor.sessions',lambda *_:None)
        assert not review()['review']
        with pytest.raises(ValueError,match='risk changed'):
            call('enter',ack=True,id=key)
    assert not kite.sent
    call('enter',ack=True,id=key)
    assert [o['transaction_type'] for o in kite.sent]==['BUY','BUY']
    kite.fill(0)
    call('monitor')
    assert len(kite.sent)==2
    kite.fill(1)
    call('monitor')
    for i in (2,3):
        assert kite.sent[i]['transaction_type']=='SELL'
        kite.fill(i)
        call('monitor')
    assert len(kite.sent)==4 and repo.owned(key)['state']=='OPEN'
    assert {o['tradingsymbol'] for o in kite.sent}==set(c['symbols'])
    assert all(o['filled_quantity']==o['quantity']==30 for o in kite.sent)


@pytest.mark.parametrize('desk',['BANK_SERIAL'],indirect=True)
def test_serial_requires_review_and_confirmed_mock_fills(desk):
    call,kite,key,repo=desk
    c=repo.owned(key)['preview']
    assert c['sequence']['standard_peak']>10000 and c['stage_loss']==9062
    with pytest.raises(ValueError,match='Confirm'):
        call('enter',id=key,ack=True)
    assert not kite.sent
    call('enter',id=key,ack=True,serial_ack=True)
    for i,symbol in enumerate(c['sequence']['symbols']):
        assert len(kite.sent)==i+1 and kite.sent[i]['tradingsymbol']==symbol
        kite.fill(i,15)
        call('monitor',serial_id=key)
        assert len(kite.sent)==i+1
        kite.fill(i)
        call('monitor')
        assert len(kite.sent)==i+1
        call('monitor',serial_id=key)
    assert repo.owned(key)['state']=='OPEN'
    assert [o['transaction_type'] for o in kite.sent]==['BUY','SELL','BUY','SELL']


@pytest.mark.parametrize('desk',['BANK_SERIAL'],indirect=True)
def test_serial_rejection_preserves_first_spread(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True,serial_ack=True)
    for i in range(2):
        kite.fill(i)
        call('monitor',serial_id=key)
    kite.sent[2]['status']='REJECTED'
    call('monitor',serial_id=key)
    assert len(kite.sent)==3 and repo.owned(key)['state']=='RECOVERY_READY'
    call('close',ack=True,id=key)
    assert kite.sent[3]['transaction_type']=='BUY' and kite.sent[3]['tradingsymbol']==kite.sent[1]['tradingsymbol']


@pytest.mark.parametrize('desk',['BANK_SERIAL'],indirect=True)
def test_serial_stops_on_monthly_lock_after_hedge(desk):
    call,kite,key,repo=desk
    call('enter',id=key,ack=True,serial_ack=True)
    kite.fill(0)
    with repo.connect() as db:
        db.execute('UPDATE monthly_risk_ledger SET hard_locked=1')
    call('monitor',serial_id=key)
    assert len(kite.sent)==1
    call('close',ack=True,id=key)
    assert kite.sent[-1]['transaction_type']=='SELL'
    assert kite.sent[-1]['tradingsymbol']==kite.sent[0]['tradingsymbol']
