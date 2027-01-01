from datetime import timedelta
from copy import deepcopy
import pytest
from test_banknifty import m, NOW, Feed, income_v2_config
from banknifty import service, nifty_hcredit as nh
from banknifty.index_spec import PLUS,NHC,BANK
from banknifty.journal import Journal



@pytest.fixture
def chain(m):
    template=next(iter(m['chain'].values()))
    m.update(underlying='NIFTY',spot=25301,chain={},forward={'price':25300},
             session={'regular_session_open':True,'new_entries_allowed':True,'status':'LIVE','next_trading_date':'2026-12-21'},frames={'day':{'bars':[
                 dict(time=(NOW-timedelta(days=i)).timestamp(),open=25200,close=25300)
                 for i in range(300,0,-1)]}},asof=NOW.isoformat(),spot_time=NOW.isoformat(),positions=[])
    for i,k in enumerate(range(24100,26500,50)):
        for t in ('CE','PE'):
            s=f'NIFTY27JAN{k}{t}'
            bid=max(10,110+(25300-k if t=='CE' else k-25300)*.34)
            m['chain'][s]=dict(template,underlying='NIFTY',name='NIFTY',exchange='NFO',strike=k,
                lot_size=40,tradingsymbol=s,instrument_type=t,instrument_token=100+i*2+(t=='CE'),
                ask=bid+.05,bid=bid,last_trade=NOW.isoformat(),last_price=bid,bid_qty=600,ask_qty=600)
    return m


def test_strikes(chain):
    eq,rows=nh.strikes(chain,nh.settings({}))
    assert eq['strike']==25300
    assert [(r['put'],r['call']) for r in rows]==[(25300,25300),(24500,26100),(25000,25600),(25100,25550)]
    assert [chain['chain'][s]['strike'] for s in rows[0]['symbols']]==[25000,25300,25600,25300]
    del chain['chain'][rows[0]['symbols'][0]]
    assert nh.strikes(chain,nh.settings({}))[1][0]['blocks']


def test_safe_outward_and_missing_contract(chain):
    assert nh.safe_keys(25000)==[(24000,'PE'),(24250,'PE'),(26000,'CE'),(25750,'CE')]
    cfg=nh.settings(dict(method='Safe',width=600,offset=0))
    for leg in chain['chain'].values():
        leg['age']=999
    eq,rows=nh.strikes(chain,cfg)
    assert eq is None and rows[1]['name']=='Safe'
    assert [chain['chain'][s]['strike'] for s in rows[1]['symbols']]==[24250,24500,26350,26100]
    del chain['chain'][rows[1]['symbols'][2]]
    missing=nh.strikes(chain,cfg)[1][1]
    assert missing['blocks'] and 'symbols' not in missing
    with pytest.raises(ValueError):
        nh.settings(dict(method='Condor'))


@pytest.mark.parametrize('spot,widest',[(25301,250),(25145,300)])
def test_safe_scan_and_drift(desk,chain,spot,widest):
    call,_=desk
    chain['spot']=spot
    cfg=dict(method='Safe',width=600,credit=1000)
    for i,(k,t) in enumerate(nh.safe_keys(chain['spot'])):
        v=30 if i%2==0 else 65
        chain['chain'][f'NIFTY27JAN{k}{t}'].update(bid=v,ask=v+.05,last_price=v)
    row=call('scan',settings=cfg)['rows'][1]
    assert row.get('legs'),row['blocks']
    assert row['conservative']['width']==widest
    assert row['conservative']['risk']==pytest.approx(widest*40-row['profit'])
    assert row['conservative']['risk']==pytest.approx(row['loss'])
    sel=dict(name='Safe',expiry=row['expiry'],symbols=row['symbols'])
    chain['spot']+=100
    pinned=call('scan',settings=cfg,selection=sel)['rows'][-1]
    assert pinned['pinned'] and not pinned['eligible']
    with pytest.raises(ValueError,match='Selection changed'):
        call('review',settings=cfg,selection=sel)


@pytest.fixture
def desk(chain,tmp_path,monkeypatch):
    feed=Feed(chain)
    monkeypatch.setattr(Feed,'margins',lambda self:mock_margins())
    feed.profile=lambda:dict(user_id='mock')
    master=list(chain['chain'].values())
    master.append(dict(master[0],instrument_type='FUT',tradingsymbol='NIFTY27JANFUT',instrument_token=500))
    path=tmp_path/'nh.sqlite'
    monkeypatch.setattr(service,'market',lambda *a,**kw:(deepcopy(chain),[],[],{}))
    monkeypatch.setattr(nh,'sessions',lambda *a:25)
    def call(action,**kw):
        return service.dispatch(path,'demo',action,dict({'mode':'PAPER','settings':{'credit':1000}},**kw),
                    feed,master,income_v2_config({}),lambda k,f,t:f(),lambda:NOW,desk=PLUS,nhc=True)
    return call,path


def mock_margins():
    return dict(equity=dict(enabled=True,net=500000,utilised=dict(debits=0),
                            available=dict(live_balance=400000,cash=400000)))


def test_scan(desk):
    call,path=desk
    report=call('scan')
    assert len(report['rows'])==4
    r=report['rows'][0]
    assert r['eligible'],r['blocks']
    assert r['profit']+r['loss']==pytest.approx(300*40)
    assert len(r['roots'])==2 and r['conservative']['pop'] and r['gap']['worst'] is not None
    sel=dict(name='Fly',symbols=r['symbols'],expiry=r['expiry'])
    test=call('test',selection=sel)
    assert [p['transaction_type'] for p in test['orders']]==['BUY','BUY','SELL','SELL']
    assert test['closed']==test['simulated']==4 and test['broker_writes']==0
    assert test['simulated_triggers']==['PROFIT_TARGET','STOP_LOSS','TIME_EXIT']
    assert not Journal(path,'demo',NHC).records()
    key=call('review',selection=sel)['id']
    repo=Journal(path,'demo',NHC)
    assert not Journal(path,'demo',PLUS).records() and not Journal(path,'demo',BANK).records()
    with pytest.raises(ValueError):
        call('enter',id=key,ack=True)
    call('countdown',id=key,ack=True)
    row=repo.get(repo.owner,key)
    repo.save(dict(row,countdown=(NOW-timedelta(seconds=11)).isoformat(),reviewed_at=(NOW-timedelta(seconds=12)).isoformat()))
    assert call('enter',id=key,ack=True)['state']=='OPEN'
    with pytest.raises(ValueError):
        call('enter',id=key,ack=True)
    active=call('monitor')['active'][0]
    assert not active['protection']['enabled']
    req=dict(id=key,mode='PAPER',ack=True,expiry=r['expiry'],target=25,stop=30,
             timing=active['protection']['timing'],version=0,enabled=True,profit=True)
    call('monitor',hc_authorize=req)
    assert repo.get(repo.owner,key)['hc_auth']['enabled']
    call('monitor',hc_authorize=dict(req,enabled=False,version=1))
    assert not repo.get(repo.owner,key)['hc_auth']['enabled']
    call('close',id=key,ack=True)
    assert call('history')['trades'][0]['state']=='CLOSED'


@pytest.mark.parametrize('action',['scan','review','enter','test','close','modify'])
def test_no_live(desk,action):
    with pytest.raises(ValueError):
        desk[0](action,mode='LIVE')


@pytest.mark.parametrize('reason',['MANUAL','PROFIT_TARGET','STOP_LOSS','TIME_EXIT'])
def test_mock_live(chain,tmp_path,monkeypatch,reason):
    from test_banknifty_live import SDK, MonthlyRiskRepository, authorization, LiveJournal
    db=tmp_path/'isolated.db'
    for k,v in dict(BANKNIFTY_KITE_USER_ID='synthetic',BANKNIFTY_PROFILE='demo',BANKNIFTY_LIVE='YES',
                    BANKNIFTY_APPROVAL_DATE=NOW.date().isoformat(),BANKNIFTY_RECOVERY_WORKER='YES',TRADING_APP_DB_PATH=str(db)).items():
        monkeypatch.setenv(k,v)
    risk=MonthlyRiskRepository(db)
    risk.ensure_schema()
    risk.upsert_snapshot('demo',NOW.date())
    sdk=SDK(chain)
    sdk.margins=mock_margins
    sdk.master=list(chain['chain'].values())
    sdk.master.append(dict(sdk.master[0],instrument_type='FUT',tradingsymbol='NIFTY27JANFUT',instrument_token=500))
    monkeypatch.setattr(service,'market',lambda *a,**kw:(deepcopy(chain),sdk.positions()['net'],sdk.orders(),{}))
    monkeypatch.setattr(nh,'sessions',lambda *a:25)
    cfg=income_v2_config(dict(live_enabled=True))
    auth=authorization('demo',sdk,dict(KITE_CONFIRM_LIVE_ORDER='YES',BANKNIFTY_LIVE_ENABLED=True),cfg,lambda:NOW,'NORMAL')
    def call(action,**kw):
        return service.dispatch(db,'demo',action,dict(mode='LIVE',settings={'credit':1000},**kw),
                        sdk,sdk.master,cfg,lambda k,f,t:f(),lambda:NOW,permit=auth,desk=PLUS,nhc=True)
    r=call('scan')['rows'][0]
    assert r['eligible'],r['blocks']
    key=call('review',selection=dict(name='Fly',symbols=r['symbols'],expiry=r['expiry']))['id']
    call('countdown',id=key,ack=True)
    repo=LiveJournal(db,'demo',NHC)
    with pytest.raises(ValueError):
        LiveJournal(db,'demo',PLUS).owned(key)
    row=repo.owned(key)
    repo.save(dict(row,countdown=(NOW-timedelta(seconds=11)).isoformat(),reviewed_at=(NOW-timedelta(seconds=13)).isoformat()))
    call('enter',id=key,ack=True)
    assert [o['transaction_type'] for o in sdk.sent]==['BUY','BUY']
    if reason=='MANUAL':
        for order in sdk.sent:
            chain['chain'][order['tradingsymbol']]['last_price']-=.05
        proposal=call('modify',id=key,ack=True)['proposal']
        assert len(proposal['changes'])==2
        assert all(o['price']==10 for o in sdk.sent)
        with pytest.raises(ValueError):
            call('modify',id=key,ack=True,action_confirm=True,proposal={})
        call('modify',id=key,ack=True,action_confirm=True,proposal=proposal)
        assert all(o['price']==9.95 for o in sdk.sent)
    sdk.fill(0,10)
    sdk.fill(1)
    call('monitor')
    assert len(sdk.sent)==2
    sdk.fill(0)
    for i in (2,3):
        item=call('monitor')['active'][0]
        assert len(sdk.sent)==i+1,item.get('reason')
        assert sdk.sent[i]['transaction_type']=='SELL'
        sdk.fill(i)
    item=call('monitor')['active'][0]
    assert item['state']=='OPEN'
    if reason=='MANUAL':
        call('close',id=key,ack=True,limits=item['hc_limits'])
    else:
        call('monitor',hc_authorize=dict(id=key,ack=True,mode='LIVE',version=0,enabled=True,
            expiry=r['expiry'],timing=item['protection']['timing'],target=25,stop=30,
            profit=reason=='PROFIT_TARGET',loss=reason=='STOP_LOSS',time=reason=='TIME_EXIT'))
        if reason=='TIME_EXIT':
            monkeypatch.setattr('banknifty.hcredit.sessions',lambda *_:10)
        quote=sdk.quote
        sdk.quote=lambda keys:{}
        call('monitor',exits_only=True)
        call('monitor')
        assert len(sdk.sent)==4
        def depth(keys):
            book=quote(keys)
            for symbol in r['symbols']:
                q=book['NFO:'+symbol]
                px=20 if reason!='STOP_LOSS' or '25300' not in symbol else 180
                q['last_price']=q['depth']['buy'][0]['price']=px
                q['depth']['sell'][0]['price']=px+.05
            return book
        if reason=='PROFIT_TARGET':
            # Only the first mark reaches target. It must be withdrawn before any write.
            first=[True]
            def fade(keys):
                return depth(keys) if first and first.pop() else quote(keys)
            sdk.quote=fade
            call('monitor')
            assert len(sdk.sent)==4 and not repo.owned(key).get('exit_reason')
        sdk.quote=depth
        call('monitor')
        assert repo.owned(key).get('exit_reason')==reason
        call('monitor',exits_only=True)
    assert len(sdk.sent)==6
    sdk.fill(4)
    call('monitor')
    assert len(sdk.sent)==6
    sdk.fill(5)
    call('monitor')
    assert [o['transaction_type'] for o in sdk.sent[4:]]==['BUY','BUY','SELL','SELL']
    sdk.fill(6)
    sdk.fill(7)
    call('monitor')
    assert repo.owned(key)['state']=='CLOSED'


def test_page_in_memory(desk,chain,tmp_path,monkeypatch):
    import json, subprocess, shutil
    from pathlib import Path
    modules=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
    if modules.exists():
        monkeypatch.setenv('NODE_PATH',str(modules))
    if not shutil.which('node') or subprocess.run(['node','-e',"require.resolve('playwright')"],capture_output=True).returncode:
        pytest.skip('Requires local Playwright')
    page=nh.render([('nifty-hcredit','NIFTY-HCredit')],'demo',PLUS).decode()
    # The default synthetic chain prices all four far OTM contracts identically.
    for i,(strike,side) in enumerate(nh.safe_keys(chain['spot'])):
        price=30 if i%2==0 else 65
        chain['chain'][f'NIFTY27JAN{strike}{side}'].update(bid=price,ask=price+.05,last_price=price)
    fixture=tmp_path/'data.json'
    fixture.write_text(json.dumps(dict(page=page,report=desk[0]('scan'))),encoding='utf8')
    subprocess.run(['node',str(Path(__file__).with_suffix('.cjs')),str(fixture)],check=True,timeout=50)


def test_expiry_and_bounds(chain,monkeypatch):
    monkeypatch.setattr(nh,'sessions',lambda *_:22)
    ref=next(iter(chain['chain'].values()))
    rows=[dict(ref,instrument_token=i+1,instrument_type=t,expiry=(NOW.date()+timedelta(days=d)).isoformat())
          for i,(d,t) in enumerate([(20,'PE'),(20,'FUT'),(23,'PE'),(26,'FUT'),(26,'PE'),(56,'PE'),(56,'FUT')])]
    options,selected=nh.expiries(rows,NOW.date(),nh.settings({}))
    assert [o['days'] for o in options]==[23,26,56]
    assert selected==rows[4]['expiry']
    assert nh.expiries(rows,NOW.date(),nh.settings(dict(kind='Weekly')))[1]==rows[2]['expiry']
    with pytest.raises(ValueError):
        nh.settings(dict(width=350))


def test_research(chain):
    start=NOW-timedelta(days=40)
    day=start.date().isoformat()
    expiry=(start.date()+timedelta(days=25)).isoformat()
    later=start+timedelta(minutes=5)
    c=deepcopy(chain)
    c['expiry']=expiry
    for l in c['chain'].values():
        l.update(asof=start.isoformat(),expiry=expiry)
    symbols=nh.strikes(c,nh.settings({}))[1][0]['symbols']
    quotes={s:dict(timestamp=later.isoformat(),last_price=20,depth={'buy':[dict(price=20,quantity=100)],
        'sell':[dict(price=20.05,quantity=100)]}) for s in symbols}
    sample=dict(decision=start.isoformat(),expiry=expiry,regime='RANGE',chain_complete=True,calendar_verified=True,
        regime_asof=start.isoformat(),margin_asof=start.isoformat(),spot_asof=start.isoformat(),spot=c['spot'],
        lots=1,width=300,margin=10000,funds=100000,chain=c['chain'],symbols=symbols,strategy='Fly',
        observations=[dict(asof=later.isoformat(),quotes=quotes,margin=10000)])
    raw=dict(samples=[sample],sessions=[day],schedules=[{'from':day,'through':day,'brokerage':20,
        'stt':.001,'exchange':.0005,'sebi':.0001,'gst':.18,'stamp':.0001,'additional':0}])
    report=nh.research(raw,{},NOW)
    assert len(report['groups'])==20
    assert all(g['hit']==100 and not g['evaluation']['validated'] for g in report['groups'])
    sample['regime_asof']=later.isoformat()
    with pytest.raises(ValueError):
        nh.research(raw,{},NOW)


def test_profile_tab_and_routes(monkeypatch):
    import html,textwrap
    from types import SimpleNamespace
    from test_profile_tab_visibility import SOURCE,scope,visible
    from banknifty import nse_reference
    start=SOURCE.index('def render_profile_tab_configuration(')
    ns=dict(scope,html=html)
    exec(SOURCE[start:SOURCE.index('\ndef ',start+1)],ns)
    tabs=visible('A',{'A':{'VISIBLE_TABS':['nifty-hcredit']}})
    assert 'value="nifty-hcredit" checked' in ns['render_profile_tab_configuration'](tabs)
    assert ('nifty-hcredit','NIFTY-HCredit') in scope['profile_navigation']('A',tabs)
    start=SOURCE.index('    def send_banknifty(')
    ns.update(selected_kite_profile_name=lambda:'A',kite_profile_visible_tabs=lambda _:tabs,
              datetime=SimpleNamespace(now=lambda _:NOW),INDIA_TIME_ZONE=None)
    exec(textwrap.dedent(SOURCE[start:SOURCE.index('\n    def ',start+1)]),ns)
    monkeypatch.setattr(nse_reference,'refresh',lambda *args,**kw:None)
    pages,errors=[],[]
    handler=SimpleNamespace(send_json=errors.append,send_response=lambda *_:None,send_header=lambda *_:None,
        end_headers=lambda:None,wfile=SimpleNamespace(write=pages.append))
    ns['send_banknifty'](handler,plus=True,hcredit=True)
    assert b'href="/nifty-hcredit" aria-current="page"' in pages[0]
    ns['kite_profile_visible_tabs']=lambda _:{"bnf-hcredit","nifty-grow"}
    ns['send_banknifty'](handler,'enter',plus=True,hcredit=True)
    assert 'Enable NIFTY-HCredit' in errors[0]['error']


def test_drift_keeps_original_marked_without_new_approval(desk,chain):
    call,_=desk
    row=call('scan')['rows'][0]
    selection=dict(name=row['name'],expiry=row['expiry'],symbols=row['symbols'])
    for l in chain['chain'].values():
        if l['instrument_type']=='CE' and l['strike']==25300:
            l.update(bid=190,ask=190.05)
    rows=call('scan',selection=selection)['rows']
    pinned=next(r for r in rows if r.get('pinned'))
    assert pinned['symbols']==row['symbols'] and pinned['profit'] and not pinned['eligible']
    with pytest.raises(ValueError,match='Selection changed'):
        call('review',selection=selection)


def test_approval_status(tmp_path,monkeypatch):
    import json
    from banknifty.setup import digest
    from monthly_risk_control import MonthlyRiskRepository
    path=tmp_path/'approval.db'
    monkeypatch.setenv('TRADING_APP_DB_PATH',str(path))
    ledger=MonthlyRiskRepository(path)
    ledger.ensure_schema()
    ledger.upsert_snapshot('Monika',NOW.date())
    class Reads:
        def profile(self):
            return dict(user_id='secret-mock-id',exchanges=['NFO'],products=['NRML'])
    settings=dict(KITE_CONFIRM_LIVE_ORDER='YES',NIFTY_PLUS_LIVE_ENABLED=True,
                  NIFTY_CONDOR_TEST=True,banknifty_deployment=dict(account='Monika',enabled=True,
                  binding=digest('secret-mock-id'),worker=True,approval=NOW.date().isoformat()))
    def report(kite=Reads(),scheduler=True):
        return nh.approval_report(path,'Monika',kite,settings,income_v2_config(dict(live_enabled=True)),NOW,'NORMAL',scheduler)
    result=report()
    assert not result['ready'] and 'secret-mock-id' not in json.dumps(result)
    assert [r['label'] for r in result['checks'] if not r['ok']]==['NIFTY+ SETUP TEST']
    settings['NIFTY_CONDOR_TEST']=False
    assert report()['ready']
    settings.update(NIFTY_PLUS_LIVE_ENABLED=False,BANKNIFTY_LIVE_ENABLED=True)
    settings['banknifty_deployment'].update(worker=False,approval='')
    assert {'Scheduler','NIFTY+ LIVE entries','Background recovery','Kite session','Daily operator approval'} <= {
        r['label'] for r in report(None,False)['checks'] if not r['ok'] and r['fix']}


def test_profile_risk_save_and_revision(desk):
    call,path=desk
    repo=Journal(path,'demo',NHC)
    r=call('scan')['rows'][0]
    sel=dict(name='Fly',symbols=r['symbols'],expiry=r['expiry'])
    key=call('review',selection=sel)['id']
    values=dict(credit=1000,loss=15000,pe=14000,ce=14500,stage=13000,ratio=.75)
    request=dict(revision=0,values=values)
    nh.risk_settings(repo,request)
    assert nh.risk_settings(Journal(path,'demo',NHC))['values']==values
    assert not nh.risk_settings(Journal(path,'other',NHC))['values']
    with pytest.raises(ValueError,match='changed'):
        nh.risk_settings(repo,request)
    with pytest.raises(ValueError,match='changed after review'):
        call('enter',id=key,ack=True)
    with pytest.raises(ValueError,match='Unsaved'):
        call('scan',settings=dict(credit=500))
    assert call('scan')['rows'][0]['policy']['nhc']['stage']==13000


def test_saved_account_ceiling_isolated(chain):
    from banknifty.engine import evaluate
    from banknifty.strategy import budgets
    p=nh.settings(dict(loss=15000,stage=15000))
    _,rows=nh.strikes(chain,p)
    chain.update(hcredit=True,nhc_limits=p)
    c=evaluate(chain,rows[0]['symbols'],dict(risk=dict(per_lot=15000)))
    assert c['stage_cap']==c['budget']['per_lot']==15000
    legs=c['legs']
    for leg,strike,price in zip(legs,[25000,25300,25600,25300],[10,132.05,10,142.45]):
        leg.update(strike=strike,price=price,quantity=65)
    cfg=c['budget']['requested']
    def calc():
        return budgets(chain,legs,1,cfg,3000,16500)
    assert not calc()['blocks']
    assert all(10000<w['loss']<15000 for w in calc()['sides'].values())
    chain['remaining']=9000
    assert calc()['sides']['PE']['limit']==9000
    chain['remaining']=60000
    del chain['nhc_limits']
    assert calc()['sides']['PE']['limit']==10000 and len(calc()['blocks'])==2


def test_hedge_preview_never_credits_negative_margin():
    from banknifty.quick import funding
    class Preview:
        def basket_order_margins(self,orders,consider_positions=True):
            if not consider_positions:
                return dict(initial=dict(total=5000),final=dict(total=6000))
            return dict(initial=dict(total=2000),final=dict(total=-32000 if len(orders)==1 else 3000))
    orders=[dict(quantity=65,price=100,transaction_type=side) for side in ('BUY','SELL')]
    details=dict(policy=dict(nhc=dict(lots=1)))
    assert funding(Preview(),orders,details)==6500 and details['standalone_hedge_check']
    with pytest.raises(ValueError):
        funding(Preview(),orders,{})
    with pytest.raises(ValueError):
        funding(Preview(),orders[:1],details)
    with pytest.raises(ValueError):
        funding(Preview(),orders[::-1],details)


def test_saved_nhc_without_plus_and_explicit_lower_plus(desk):
    call,path=desk
    repo=Journal(path,'demo',NHC)
    inputs=dict(credit=1000,loss=25000,pe=25000,ce=25000,stage=15000,ratio=.75)
    def caps():
        r=call('scan',settings=inputs)['rows'][0]
        return [r['budget']['per_lot'],r['budget']['sides']['PE']['limit'],
                r['budget']['sides']['CE']['limit'],r['configured_stage_cap']]
    assert caps()==[10000]*4
    nh.risk_settings(repo,dict(values=inputs,revision=0))
    assert caps()==[25000,25000,25000,15000]
    from banknifty.strategy import preferences
    preferences(Journal(path,'demo',PLUS),dict(revision=0,risk=dict(per_lot=12000,pe=11000,ce=11500),
                lots=1,side='BOTH',expiry='2027-01-25',basis='PCT_MAX_NET',value=25))
    assert caps()==[12000,11000,11500,12000]


def test_account_margin_boundary_and_cash_independence(desk,monkeypatch):
    equity=mock_margins()['equity']
    equity['available'].update(cash=30000,live_balance=30000)
    monkeypatch.setattr(Feed,'margins',lambda self:dict(equity=deepcopy(equity)))
    def scan():
        return desk[0]('scan')['rows'][0]
    equity['utilised']['debits']=340000
    row=scan()
    assert row['eligible'],row['blocks']
    assert row['account_margin']['headroom']==row['margin']==80000
    equity['utilised']['debits']+=1
    assert any('50% of total' in b for b in scan()['blocks'])
    equity.pop('utilised')
    assert any('utilisation unavailable' in b for b in scan()['blocks'])
    equity.update(utilised=dict(debits=0))
    equity['available']['cash']=1
    assert any('protective cash' in b for b in scan()['blocks'])



def test_stage_trend_and_fractional_quote_age(desk,chain):
    call,_=desk
    chain['regime']='UNCERTAIN'
    for symbol in ('NIFTY27JAN25000PE','NIFTY27JAN25600CE'):
        chain['chain'][symbol].update(bid=65,ask=65.05,last_price=65)
    for leg in chain['chain'].values():
        leg['last_trade']=(NOW-timedelta(seconds=15.25)).isoformat()
    row=next(r for r in call('scan',settings=dict(stage=1000))['rows'] if r['name']=='Wide')
    assert not row['eligible']
    assert any('15.25s · over 15s' in b for b in row['blocks']),row['blocks']
    assert any('Trend conflict' in b for b in row['blocks'])
    assert any('exceeds configured' in b for b in row['blocks'])


def test_saved_stage_independent_of_final_and_wings(desk):
    call,path=desk
    values=dict(credit=1000,loss=10000,stage=22000,pe=15000,ce=15000,ratio=.75)
    nh.risk_settings(Journal(path,'demo',NHC),dict(revision=0,values=values))
    row=call('scan',settings=values)['rows'][0]
    assert row['configured_stage_cap']==22000 and row['budget']['per_lot']==10000
    from banknifty.strategy import preferences
    preferences(Journal(path,'demo',PLUS),dict(revision=0,risk=dict(per_lot=15000,pe=15000,ce=15000),
                lots=1,side='BOTH',expiry='2027-01-25',basis='PCT_MAX_NET',value=25))
    row=call('scan',settings=values)['rows'][0]
    assert row['configured_stage_cap']==15000
    assert row['stage_limits']['Stage setting']==22000
    assert 'NIFTY+ account' in row['stage_source']


def test_stale_scan_requires_fresh_review(desk,chain):
    call,path=desk
    for leg in chain['chain'].values():
        leg['last_trade']=(NOW-timedelta(seconds=100)).isoformat()
    row=call('scan')['rows'][0]
    assert not row['eligible'] and row['refresh_review'],row['blocks']
    sel=dict(name='Fly',symbols=row['symbols'],expiry=row['expiry'])
    with pytest.raises(ValueError,match='Stale|freshness'):
        call('review',selection=sel)
    assert not Journal(path,'demo',NHC).records()
    for leg in chain['chain'].values():
        leg['last_trade']=NOW.isoformat()
    assert call('review',selection=sel)['id']


def test_shared_limits_and_capacity_from_hcredit(desk,chain):
    for i,(strike,side) in enumerate(nh.safe_keys(chain['spot'])):
        v=30 if i%2==0 else 110
        chain['chain'][f'NIFTY27JAN{strike}{side}'].update(bid=v,ask=v+.05,last_price=v)
    from banknifty.strategy import preferences
    call,path=desk
    repo=Journal(path,'demo',NHC)
    plus=Journal(path,'demo',PLUS)
    original=preferences(plus,dict(revision=0,risk=dict(per_lot=12000,pe=15000,ce=15000),
                lots=1,side='BOTH',expiry='2027-01-25',basis='PCT_MAX_NET',value=25))
    values=dict(credit=1000,loss=10000,stage=22000,pe=15000,ce=15000,ratio=.75)
    body=dict(values=values,revision=0,portfolio=3000,plus_revision=1,
              shared_limits=dict(per_lot=22000,basket=23000))
    with pytest.raises(ValueError):
        nh.risk_settings(repo,body)
    saved=nh.risk_settings(repo,dict(body,confirm_shared=True))
    assert saved['plus_revision']==2 and saved['portfolio']==3000
    original['settings']['risk'].update(body['shared_limits'])
    assert preferences(plus)['settings']==original['settings']
    rows=call('scan',settings=values)['rows']
    row=next(r for r in rows if r['name']=='Safe')
    assert row['configured_stage_cap']==22000
    assert row['funding']['remaining']<=3000 and not row['eligible']
    assert row['funding']['capacity']['desk']==3000
    with pytest.raises(ValueError):
        nh.risk_settings(repo,dict(body,revision=1,confirm_shared=True))
    for key,bad in [('portfolio',60001),('shared_limits',dict(per_lot=25001,basket=25000))]:
        with pytest.raises(ValueError):
            nh.risk_settings(repo,{**body,'revision':1,'confirm_shared':True,'plus_revision':2,key:bad})
    assert nh.risk_settings(repo)==saved
    other=nh.risk_settings(Journal(path,'other',NHC))
    assert other['portfolio']==60000 and other['account_limits'] is None
    nh.risk_settings(repo,dict(revision=1,values=values,portfolio=60000,plus_revision=2))
    cfg=dict(values,method='Safe')
    safe=next(r for r in call('scan',settings=cfg)['rows'] if r['name']=='Safe')
    assert safe['eligible'],safe['blocks']
    sel=dict(name='Safe',expiry=safe['expiry'],symbols=safe['symbols'])
    assert call('test',settings=cfg,selection=sel)['broker_writes']==0
    key=call('review',settings=cfg,selection=sel)['id']
    call('countdown',id=key,ack=True)
    row=repo.get(repo.owner,key)
    repo.save(dict(row,countdown=(NOW-timedelta(seconds=11)).isoformat(),reviewed_at=(NOW-timedelta(seconds=12)).isoformat()))
    assert call('enter',id=key,ack=True)['state']=='OPEN'
