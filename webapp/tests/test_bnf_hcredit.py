"""Synthetic Kite only. Temporary ledger and fixed session."""
from datetime import timedelta
import pytest
from banknifty.hcredit import PremiumBalanceStrikeEngine,settings,expiries
from test_banknifty import NOW,m,dispatch,income_v2_config
from test_banknifty_live import SDK,MonthlyRiskRepository,authorization,LiveJournal


@pytest.fixture
def hc(m,monkeypatch,tmp_path):
    db=tmp_path/'isolated.db'
    for k,v in dict(BANKNIFTY_KITE_USER_ID='synthetic',BANKNIFTY_PROFILE='demo',BANKNIFTY_LIVE='YES',
                    BANKNIFTY_APPROVAL_DATE=NOW.date().isoformat(),BANKNIFTY_RECOVERY_WORKER='YES',TRADING_APP_DB_PATH=str(db)).items():
        monkeypatch.setenv(k,v)
    monkeypatch.setattr('banknifty.market.classify',lambda *_:'SIDEWAYS')
    monkeypatch.setattr('banknifty.hcredit.sessions',lambda start,end,*_:0 if str(start)==end else 20)
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:20)
    ledger=MonthlyRiskRepository(db)
    ledger.ensure_schema()
    ledger.upsert_snapshot('demo',NOW.date())
    kite=SDK(m)
    for l in kite.master[-2:]:
        l['bid']=180
    for l,k in zip(kite.master[:4],[49700,49500,50300,50500]):
        l.update(strike=k,bid=40,tradingsymbol='BANKNIFTY27JAN'+str(k)+l['instrument_type'])
    kite.master.append(dict(kite.master[0],expiry='2026-12-29',tradingsymbol='near',instrument_token=999))
    for k,kind,token in [(49400,'PE',1001),(50600,'CE',1002),(49100,'PE',1004),(50900,'CE',1005)]:
        kite.master.append(dict(kite.master[0],strike=k,instrument_type=kind,instrument_token=token,bid=10 if token in (1004,1005) else 40,
                                tradingsymbol=f'BANKNIFTY27JAN{k}{kind}'))
    kite.master.append(dict(kite.master[0],strike=0,instrument_type='FUT',tradingsymbol='BANKNIFTY27JANFUT',
                            instrument_token=1003,bid=49999))
    config=income_v2_config(dict(live_enabled=True))
    permit=authorization('demo',kite,dict(KITE_CONFIRM_LIVE_ORDER='YES',BANKNIFTY_LIVE_ENABLED=True),config,lambda:NOW,'NORMAL')
    def call(action,mode='LIVE',*,worker=False,**kw):
        kw.setdefault('settings',dict(width=300,method=4,stop=70))
        return dispatch(db,'demo',action,dict(mode=mode,**kw),kite,kite.master,config,
                        lambda k,f,t:f(),lambda:NOW,permit=permit,hcredit=not worker,hc_tick=worker)
    return call,kite,LiveJournal(db,'demo')


def test_matching(m):
    p=settings(dict(method=1))
    for l in m['chain'].values():
        l.update(last_price=52,strike=50000 if l['strike'] in (49500,50500) else l['strike'])
    m.update(spread_limit=10,dte=30)
    engine=PremiumBalanceStrikeEngine(m,p)
    assert engine.best['imbalance']>0 and engine.best['strike']==50000
    with pytest.raises(ValueError,match='Missing listed'):
        engine.legs(p)
    leg=next(l for l in m['chain'].values() if l['strike']==50000)
    for age,ask in [(20,100),(0,1),(0,None)]:
        leg.update(age=age,ask=ask)
        assert PremiumBalanceStrikeEngine(m,p).best is None


def test_test_mode(hc):
    call,kite,repo=hc
    scan=call('scan',mode='PAPER')
    assert len(scan['candidates'])==8 and scan['options'][0]['expiry']=='2027-01-25'
    c=scan['candidates'][1]
    assert c['eligible'],c['blocks']
    assert c['profit']>c['conservative']['net'] and c['quick']['pricing']=='HC_LTP'
    result=call('test',mode='TEST',symbols=c['symbols'],expiry=c['expiry'])
    assert result['simulated']==4 and not kite.sent and not repo.active()
    assert [e['payload']['price'] for e in result['logs'] if e['event'] in ('BUY_ORDER_PREPARED','SELL_ORDER_PREPARED')]==[40.5,40.5,180.5,180.5]


def open_mock_basket(hc):
    call,kite,repo=hc
    c=call('scan')['candidates'][1]
    assert c['eligible'],c['blocks']
    key=call('review',symbols=c['symbols'],expiry=c['expiry'])['review']
    call('countdown',id=key,ack=True)
    with pytest.raises(ValueError):
        call('enter',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.owned(key),reviewed_at=earlier,countdown=earlier))
    call('enter',id=key,ack=True)
    with pytest.raises((ValueError,PermissionError)):
        call('enter',id=key,ack=True)
    assert [o['transaction_type'] for o in kite.sent]==['BUY','BUY']
    kite.fill(0,15)
    kite.fill(1)
    call('monitor')
    assert len(kite.sent)==2
    kite.fill(0)
    for i in (2,3):
        r=call('monitor')
        assert len(kite.sent)==i+1,r['active'][0].get('reason')
        assert kite.sent[i]['price']==180.5
        kite.fill(i)
    active=call('monitor')['active'][0]
    assert active['state']=='OPEN'
    assert active['loss_trigger']==pytest.approx(active['locked_loss']*.70)
    assert active['action']!='Loss limit reached'
    assert active['target_inr']==pytest.approx(active['locked_profit']*.25)
    assert active['remaining_target']==pytest.approx(max(0,active['target_inr']-active['net']))
    assert active['target_progress']==pytest.approx(100*active['net']/active['target_inr'])
    return key,c


def test_order_roundtrip(hc):
    call,kite,repo=hc
    key,c=open_mock_basket(hc)
    with pytest.raises(ValueError,match='expiry'):
        call('close',id=key,expiry='2030-01-01',ack=True)
    assert len(kite.sent)==4
    call('close',id=key,expiry=c['expiry'],ack=True)
    assert [o['transaction_type'] for o in kite.sent[4:]]==['BUY','BUY']
    assert kite.sent[4]['price']==180.5
    for l in kite.master[4:6]:
        l['bid']+=1
    proposal=call('modify',id=key)['proposal']
    assert len(proposal['changes'])==2
    kite.fill(4)
    call('modify',id=key,proposal=proposal,selected=[x['id'] for x in proposal['changes']],action_confirm=True,ack=True)
    assert kite.sent[4]['price']==180.5 and kite.sent[5]['price']==181.5
    call('monitor')
    assert len(kite.sent)==6
    kite.fill(5)
    call('monitor')
    assert [o['price'] for o in kite.sent[6:]]==[40.5,40.5]
    kite.fill(6)
    kite.fill(7)
    call('monitor')
    assert repo.owned(key)['state']=='CLOSED'




def test_browser(hc,tmp_path,monkeypatch):
    import json,subprocess,threading,shutil,os
    from pathlib import Path
    from http.server import BaseHTTPRequestHandler,HTTPServer
    from urllib.parse import parse_qs
    from banknifty.hcredit import render
    from banknifty import ui
    session_script=ui.refresh_script(NOW)
    monkeypatch.setattr(ui,'refresh_script',lambda:session_script)
    monkeypatch.setenv('HC_TEST_TIME',NOW.isoformat())
    node=shutil.which('node')
    modules=Path.home()/".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
    if modules.exists():
        monkeypatch.setenv('NODE_PATH',str(modules))
    if not node or subprocess.run([node,'-e',"require.resolve('playwright')"],capture_output=True).returncode:
        pytest.skip('Playwright needed')
    call,kite,repo=hc
    add_safe_contracts(kite)
    class Handler(BaseHTTPRequestHandler):
        def send(self,raw,kind):
            self.send_response(200)
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self.send(render([], 'demo',None),'text/html')

        def do_POST(self):
            if self.path.startswith('/fixture/'):
                for l in kite.master[4:6]:
                    l['bid']=130 if self.path.endswith('profit') else 200
                self.send(b'{}','application/json')
                return
            body=json.loads(parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode())['payload'][0])
            assert body.pop('account')=='demo'
            action=self.path.split('/')[-1]
            if action=='monitor':
                for i,order in enumerate(kite.sent):
                    if order['status']=='OPEN':
                        kite.fill(i)
                if len(kite.sent)==4 and all(o['status']=='COMPLETE' for o in kite.sent) and not getattr(kite,'loss_mocked',False):
                    kite.loss_mocked=True
                    for l in kite.master[4:6]:
                        l['bid']=200
            result=call(action,**body)
            if action=='countdown':
                earlier=(NOW-timedelta(seconds=11)).isoformat()
                repo.save(dict(repo.owned(body['id']),reviewed_at=earlier,countdown=earlier))
            self.send(json.dumps(result,default=str,allow_nan=False).encode(),'application/json')
    server=HTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        subprocess.run([node,str(Path(__file__).with_suffix('.cjs')),str(server.server_port),
                        os.getenv('HC_SCREEN',str(tmp_path/'desk.png'))],check=True,timeout=150)
    finally:
        server.shutdown()
        server.server_close()
    assert len(kite.sent)==8




def test_changed_ltp_stops_submission(hc):
    call,kite,repo=hc
    c=call('scan')['candidates'][1]
    key=call('review',symbols=c['symbols'],expiry=c['expiry'])['review']
    call('countdown',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.owned(key),reviewed_at=earlier,countdown=earlier))
    kite.master[0]['bid']+=1
    with pytest.raises(ValueError):
        call('enter',id=key,ack=True)
    assert not kite.sent and not repo.owned(key).get('basket_consent')


def test_paper_multilot(hc):
    call,kite,live=hc
    from banknifty.journal import Journal
    c=call('scan',mode='PAPER',settings=dict(lots=2,width=300,method=1))['candidates'][1]
    assert c['legs'][0]['quantity']==60
    assert c['conservative']['risk']==pytest.approx(18000-c['conservative']['net'])
    assert not kite.sent and not live.active()


def test_unavailable_near_contract_and_ineligible_limits(hc):
    call,kite,repo=hc
    with pytest.raises(ValueError):
        call('scan',expiry='2026-12-29')
    with pytest.raises(ValueError):
        call('scan',settings=dict(allocation=99))
    assert not call('scan',settings=dict(width=300,method=1,credit=12000))['candidates'][1]['eligible']
    assert not kite.sent




def test_historical_discovery_rejects_future(hc):
    from banknifty.hcredit_replay import frozen
    call,kite,repo=hc
    c=call('scan',mode='PAPER')['candidates'][1]
    sample=dict(expiry=c['expiry'],decision=NOW.isoformat(),spot=50000,spread_limit=5,
                chain={l['tradingsymbol']:l for l in c['legs']})
    p=settings(dict(width=300,method=1))
    assert frozen(sample,p).legs(p)==c['symbols']
    c['legs'][0]['asof']=(NOW+timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError,match='Future'):
        frozen(sample,p)




def test_paper_entry_and_exit(hc):
    from banknifty.journal import Journal
    call,kite,live=hc
    c=call('scan',mode='PAPER')['candidates'][1]
    key=call('review',mode='PAPER',symbols=c['symbols'],expiry=c['expiry'])['review']
    call('countdown',mode='PAPER',id=key,ack=True)
    import os
    repo=Journal(os.environ['TRADING_APP_DB_PATH'],'demo')
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.get(repo.owner,key),countdown=earlier,reviewed_at=earlier))
    assert call('enter',mode='PAPER',id=key,ack=True)['state']=='OPEN'
    r=call('close',mode='PAPER',id=key,expiry=c['expiry'],ack=True)
    assert r['active'][0]['state']=='CLOSED'
    assert not kite.sent and not live.active()




@pytest.mark.parametrize('width',range(500,1001,100))
def test_equilibrium_distances(width):
    assert settings({})['width']==600
    p=settings({'width':width,'method':1})
    chain={}
    for kind,k in [('CE',50000),('PE',50000),('PE',50000-width),('CE',50000+width)]:
        s=str(k)+kind
        chain[s]=dict(tradingsymbol=s,strike=k,instrument_type=kind,expiry='2027-01-25',
                      last_price=100,bid=99,ask=101,bid_qty=30,ask_qty=30,age=0)
    engine=PremiumBalanceStrikeEngine(dict(chain=chain,spot=50001,expiry='2027-01-25',dte=35,spread_limit=5),p)
    assert engine.legs(p)==[str(50000-width)+'PE','50000PE',str(50000+width)+'CE','50000CE']


def test_fast_exit_bounds():
    from banknifty.hcredit_monitor import fast_price
    leg=dict(tick_size=.05,transaction_type='SELL')
    q=dict(depth=dict(buy=[dict(price=100)],sell=[dict(price=101)]))
    assert fast_price(leg,q,2)==101.1
    assert fast_price(dict(leg,transaction_type='BUY'),q,2)==99.9
    with pytest.raises(ValueError):
        fast_price(leg,q,5)
    with pytest.raises(ValueError):
        fast_price(leg,dict(q,upper_circuit_limit=101),1)




def test_auto_future_and_revalidation(hc):
    call,kite,repo=hc
    d=call('scan',settings={})
    assert settings({})['method']==7
    c=d['candidates'][4]
    assert c['future_fly']['price']==49999.5
    assert c['future_fly']['direction']=='Bullish'
    assert [l['strike'] for l in c['legs']]==[49400,50000,50600,50000]
    assert all(l['last_price']==l['price'] for l in c['legs'])
    assert c['conservative']['risk']==pytest.approx(600*30-c['conservative']['net'])
    assert not c['eligible']
    fly=call('scan')['candidates'][4]
    key=call('review',settings=dict(method=4,width=300),expiry=fly['expiry'],symbols=fly['symbols'])['review']
    call('countdown',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.owned(key),reviewed_at=earlier,countdown=earlier))
    kite.master[-1]['bid']=50051
    with pytest.raises(ValueError):
        call('enter',id=key,ack=True)
    assert not kite.sent


def test_rounding_same_expiry_and_stale(hc):
    from banknifty.hcredit import attach_future
    _,kite,_=hc
    m=dict(expiry='2027-01-25')
    q=dict(timestamp=NOW,last_price=63250)
    book={'NFO:BANKNIFTY27JANFUT':q}
    attach_future(m,kite.master,book,NOW)
    assert m['future_fly']['strike']==63300
    attach_future(m,kite.master,book,NOW+timedelta(seconds=20))
    assert m['future_fly']['issue']
    attach_future(m,kite.master[:-1],book,NOW)
    assert not m['future_fly'].get('strike')




def test_historical_fly_only_same_session(hc):
    from banknifty.hcredit import historical_fly
    call,kite,repo=hc
    c=call('scan',mode='PAPER',settings={})['candidates'][4]
    m=dict(session=dict(last_trading_date=NOW.date().isoformat()),future_fly=c['future_fly'],
           hcredit=True,research=True,blocks=[],quality='HISTORICAL',spot=50000,iv=10,
           expiry=c['expiry'],dte=38,fees=500,remaining=60000,regime='SIDEWAYS')
    display=historical_fly(m,c['hcredit'],c['policy'],c['legs'])
    assert display['net']==c['profit'] and display['risk']==c['loss']
    c['legs'][0]['last_trade']=(NOW-timedelta(days=1)).isoformat()
    assert historical_fly(m,c['hcredit'],c['policy'],c['legs']) is None
    assert not kite.sent and not repo.active()




@pytest.mark.parametrize('price,bias,expected,label',[
    (63315,'BULL',63400,'Bullish'),(63385,'BEAR',63300,'Bearish'),
    (63300,'BULL',63400,'Bullish'),(63300,'BEAR',63200,'Bearish'),
    (63315,'MIXED',63300,'Neutral'),(63350,'MIXED',63400,'Neutral')])
def test_hourly_strike(price,bias,expected,label):
    from banknifty.hcredit import hourly_strike
    frame=dict(bias=bias,asof=(NOW-timedelta(hours=1)).isoformat(),values=dict(plus_di=18,minus_di=16))
    assert hourly_strike(price,frame,NOW)[:2]==(expected,label)


def test_no_stale_direction():
    from banknifty.hcredit import hourly_strike
    frame=dict(bias='BULL',values=dict(plus_di=18,minus_di=16))
    for age in (30,130):
        frame['asof']=(NOW-timedelta(minutes=age)).isoformat()
        assert hourly_strike(63315,frame,NOW)[:2]==(63300,'Unavailable')


@pytest.mark.parametrize('lots',[1,2,3,4])
def test_lot_selection_capture_and_outside_wing_loss(hc,lots):
    call,kite,_=hc
    c=call('scan',mode='PAPER',settings=dict(lots=lots,width=600))['candidates'][4]
    a=c['conservative']
    assert {leg['quantity'] for leg in c['legs']}=={30*lots}
    assert a['units']==30*lots
    assert a['exposure']==18000*lots
    assert a['target']==pytest.approx((a['gross']-c['costs'])/4)
    assert a['risk']==pytest.approx(18000*lots-a['gross']+c['costs'])
    assert not kite.sent


@pytest.mark.parametrize('lots',[0,1.5,5])
def test_invalid_lot_selection(lots):
    with pytest.raises(ValueError,match='lots'):
        settings(dict(lots=lots))


@pytest.mark.parametrize('width',range(500,1001,100))
@pytest.mark.parametrize('lots',range(1,5))
def test_iron_fly_reference(width,lots):
    from banknifty.hcredit import basket_metrics
    from banknifty.summary import distribution
    p=settings(dict(method=1,width=width,lots=lots,stop=30))
    q=30*lots
    legs=[dict(option_type=k,transaction_type=t,strike=s,quantity=q,expiry='2027-01-25')
          for k,t,s in [('PE','BUY',63400-width),('PE','SELL',63400),
                        ('CE','BUY',63400+width),('CE','SELL',63400)]]
    values=[q*v for v in (-850,1097.65,-767.55,1064.25)]
    model=distribution(dict(dte=32,forward=dict(price=63366.4091224),quality='LIVE',iv=14.51998351))
    a=basket_metrics(legs,values,500*lots,p,model)
    assert a['risk']==pytest.approx(width*q-15830.5*lots)
    assert a['target']==pytest.approx(3957.625*lots)
    if width==600 and lots==1:
        for key,v in dict(points=544.35,gross=16330.5,gross_loss=1669.5,net=15830.5,risk=2169.5,
                          lower=62872.3166667,upper=63927.6833333,stop=650.85,max_ratio=7.30,pop=15.34).items():
            assert a[key]==pytest.approx(v,abs=.01)
    assert basket_metrics(legs,values,500*lots,p,None)['pop'] is None
    legs[2]['transaction_type']='SELL'
    legs[3]['transaction_type']='BUY'
    with pytest.raises(ValueError,match='Invalid iron fly'):
        basket_metrics(legs,values,500*lots,p,model)


def test_selected_fly_closest_premiums():
    p=settings(dict(method=1))
    assert (p['method'],p['width'],p['stop'],p['target'])==(1,600,30,25)
    chain={}
    for strike,ce,pe,age in [(49900,200,200,25),(50000,102,100,0),(50100,502,499,0),
                             (49400,None,50,0),(50600,50,None,0)]:
        for kind,mid in [('CE',ce),('PE',pe)]:
            if mid is None:
                continue
            symbol=str(strike)+kind
            chain[symbol]=dict(tradingsymbol=symbol,strike=strike,instrument_type=kind,expiry='2027-01-25',
                               last_price=99,bid=mid-0.5,ask=mid+0.5,bid_qty=30,ask_qty=30,age=age)
    engine=PremiumBalanceStrikeEngine(dict(chain=chain,spot=50100,expiry='2027-01-25',dte=35,spread_limit=5),p)
    assert engine.best['difference']==2
    assert engine.legs(p)==['49400PE','50000PE','50600CE','50000CE']


def test_default_payoff_peak_and_tails(hc):
    call,kite,_=hc
    c=call('scan',mode='PAPER',settings={})['candidates'][4]
    points={s:payoff for s,payoff,_ in c['curves']}
    a=c['conservative']
    assert points[50000]==pytest.approx(a['net'])
    assert points[49400]==points[50600]==pytest.approx(-a['risk'])
    assert a['stop']==pytest.approx(.3*a['risk'])
    assert not kite.sent


@pytest.mark.parametrize('bid,reason',[(130,'PROFIT_TARGET'),(200,'STOP_LOSS')])
def test_hcredit_auto_close(hc,bid,reason):
    call,kite,repo=hc
    key,c=open_mock_basket(hc)
    for leg in kite.master[4:6]:
        leg['bid']=bid
    consent=dict(id=key,expiry=c['expiry'],mode='LIVE',ack=True,profit=True,loss=True,target=25,stop=70)
    v=call('monitor')['active'][0]
    from banknifty.hcredit_monitor import auto_close_reason
    row=repo.owned(key)
    for change in (dict(ack=False),dict(mode='PAPER'),dict(id='other'),dict(expiry='other'),
                   dict(stop=30),dict(profit=False,loss=False)):
        assert auto_close_reason(row,v,dict(consent,**change),'LIVE') is None
    for change in (dict(asof=None),dict(covered=False),dict(incomplete=True),dict(hc_limits={})):
        assert auto_close_reason(row,dict(v,**change),consent,'LIVE') is None
    assert len(kite.sent)==4
    call('monitor',hc_authorize=dict(consent,enabled=True,version=0,timing=v['protection']['timing']))
    call('monitor',worker=True)
    assert repo.owned(key)['exit_reason']==reason
    assert [o['transaction_type'] for o in kite.sent[4:]]==['BUY','BUY']
    kite.fill(4)
    call('monitor')
    assert len(kite.sent)==6
    kite.fill(5)
    call('monitor')
    assert [o['transaction_type'] for o in kite.sent[6:]]==['SELL','SELL']
    kite.fill(6)
    kite.fill(7)
    call('monitor')
    assert len(kite.sent)==8 and repo.owned(key)['state']=='CLOSED'


def test_hcredit_paper_auto_close(hc,tmp_path):
    from banknifty.journal import Journal
    call,kite,_=hc
    repo=Journal(tmp_path/'isolated.db','demo')
    c=call('scan',mode='PAPER')['candidates'][1]
    key=call('review',mode='PAPER',symbols=c['symbols'],expiry=c['expiry'])['review']
    call('countdown',mode='PAPER',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.get(repo.owner,key),reviewed_at=earlier,countdown=earlier))
    call('enter',mode='PAPER',id=key,ack=True)
    for leg in kite.master[4:6]:
        leg['bid']=130
    consent=dict(id=key,expiry=c['expiry'],mode='PAPER',ack=True,profit=True,loss=False,target=25,stop=70)
    assert call('monitor',mode='PAPER')['active'][0]['state']=='OPEN'
    timing=call('monitor',mode='PAPER')['active'][0]['protection']['timing']
    call('monitor',mode='PAPER',hc_authorize=dict(consent,enabled=True,version=0,timing=timing))
    call('monitor',mode='PAPER')
    assert repo.get(repo.owner,key)['state']=='CLOSED'
    assert not kite.sent


def test_nearest_future_and_hourly_choice(hc):
    from banknifty.hcredit import attach_future
    _,kite,_=hc
    frame=dict(values=dict(plus_di=20,minus_di=10),bias='BULL',asof=(NOW-timedelta(hours=1)).isoformat())
    market=dict(expiry='2027-01-25',frames={'60minute':frame})
    book={'NFO:BANKNIFTY27JANFUT':dict(timestamp=NOW,last_price=63315)}
    attach_future(market,kite.master,book,NOW)
    assert market['future_fly']['strike']==63300
    attach_future(market,kite.master,book,NOW,hourly=True)
    assert market['future_fly']['strike']==63400
    assert not kite.sent


def test_three_fly_choices_distinct_strikes(hc):
    call,kite,_=hc
    assert settings({})['hourly'] is True
    kite.master[-1]['bid']=50012
    for i,(strike,kind,bid) in enumerate([(49500,'PE',40),(50100,'PE',182),(50100,'CE',178),(50700,'CE',40)]):
        if any(l['strike']==strike and l['instrument_type']==kind for l in kite.master):
            continue
        kite.master.append(dict(kite.master[0],strike=strike,instrument_type=kind,bid=bid,
            instrument_token=1100+i,tradingsymbol=f'BANKNIFTY27JAN{strike}{kind}'))
    d=call('scan',mode='PAPER',settings={})
    hourly=d['candidates'][4]
    nearest=d['alternatives']['4']
    equilibrium=d['candidates'][1]
    for c,k in [(hourly,50100),(nearest,50000),(equilibrium,50000)]:
        assert [l['strike'] for l in c['legs']]==[k-600,k,k+600,k]
        assert c['conservative']['risk']==pytest.approx(18000-c['conservative']['net'])
    d=call('scan',mode='PAPER',settings=dict(method=4,hourly=False))
    assert d['candidates'][4]['legs']==nearest['legs']
    assert d['alternatives']['hourly']['legs']==hourly['legs']
    assert not kite.sent


def add_safe_contracts(kite):
    for i,(strike,kind) in enumerate([(48000,'PE'),(48500,'PE'),(52000,'CE'),(51500,'CE')]):
        kite.master.append(dict(kite.master[0],strike=strike,instrument_type=kind,instrument_token=1550+i,
            bid=20 if i%2==0 else 220,tradingsymbol=f'BANKNIFTY27JAN{strike}{kind}'))


def test_safe_scan(hc):
    call,kite,_=hc
    add_safe_contracts(kite)
    report=call('scan',mode='PAPER',settings=dict(method=5,width=900,offset=500))
    row=report['candidates'][5]
    assert row['strategy_type'].startswith('SAFE iron condor')
    assert [l['strike'] for l in row['legs']]==[48000,48500,52000,51500]
    assert row['conservative']['width']==500 and not report['widths']
    simulation=call('test',mode='TEST',settings=dict(method=5,width=900,offset=500),
                    symbols=row['symbols'],expiry=row['expiry'])
    assert simulation['simulated']==4
    assert not kite.sent


def test_offset_condor_reference():
    from banknifty.hcredit import basket_metrics
    p=settings(dict(method=5))
    assert (p['method'],p['offset'],p['width'],p['target'],p['stop'])==(5,300,600,25,30)
    chain={}
    for k,kind in [(63400,'PE'),(63400,'CE'),(62500,'PE'),(63100,'PE'),(63700,'CE'),
                   (64300,'CE'),(63800,'CE'),(64400,'CE'),(60800,'PE'),(61500,'PE'),(66000,'CE'),(65400,'CE')]:
        s=str(k)+kind
        chain[s]=dict(strike=k,instrument_type=kind,expiry='2027-01-25',tradingsymbol=s,
                      last_price=100,bid=99,ask=101,bid_qty=30,ask_qty=30,age=0)
    engine=PremiumBalanceStrikeEngine(dict(spot=63410,expiry='2027-01-25',chain=chain,spread_limit=5,dte=30),p)
    assert engine.legs(p)==['60800PE','61500PE','66000CE','65400CE']
    assert engine.legs(dict(p,offset=500,width=1000))==engine.legs(p)
    engine.spot=63550
    with pytest.raises(ValueError,match='Missing listed contract'):
        engine.legs(p)
    engine.spot=63410
    assert engine.legs(dict(p,method=6))==['62500PE','63100PE','64400CE','63800CE']
    legs=[dict(chain[s],option_type=s[-2:],transaction_type='BUY' if i%2==0 else 'SELL',quantity=30)
          for i,s in enumerate(engine.legs(p))]
    values=[30*x for x in (-750,940.05,-660.40,894.05)]
    a=basket_metrics(legs,values,500,p,None)
    for key,v in dict(gross=12711,net=12211,risk=8789,lower=61092.9667,upper=65807.0333,
                      target=3052.75,stop=2636.70).items():
        assert a[key]==pytest.approx(v,abs=.0001)
    legs[2]['transaction_type']='SELL'
    with pytest.raises(ValueError):
        basket_metrics(legs,values,500,p,None)


def test_default_condor_preview(hc):
    call,kite,_=hc
    scan=call('scan',mode='PAPER',settings={})
    safe=scan['candidates'][5]
    assert not safe['eligible'] and 'symbols' not in safe
    assert [l['strike'] for l in safe['indicative']]==[48000,48500,52000,51500]
    assert "Missing listed contract (48000, 'PE')" in safe['blocks']
    for i in (6,7):
        c=scan['candidates'][i]
        assert c.get('legs'),c['blocks']
        a=c['conservative']
        assert a['net']==pytest.approx(30*(40+40-11-11)-c['costs'])
        assert a['risk']==pytest.approx(18000-a['net'])
        assert not c['eligible']
        assert c['initial_margin'] and c['final_margin']
    assert not kite.sent


def test_matched_condor_replay():
    from banknifty.hcredit_replay import replay
    samples=[]
    for i in range(6):
        at=NOW+timedelta(days=2*i)
        expiry=(at+timedelta(days=35)).date().isoformat()
        end=at+timedelta(days=1)
        chain={}
        quotes={}
        for k,kind in [(50000,'PE'),(50000,'CE'),(49400,'PE'),(50600,'CE'),
                       (49700,'PE'),(50300,'CE'),(49100,'PE'),(50900,'CE'),
                       (48000,'PE'),(48500,'PE'),(52000,'CE'),(51500,'CE')]:
            s=str(k)+kind
            bid=325 if abs(k-50000)<=300 else 235 if abs(k-50000)==1500 else 19
            chain[s]=dict(tradingsymbol=s,strike=k,expiry=expiry,lot_size=30,instrument_type=kind,
                          bid=bid,ask=bid+1,bid_qty=60,ask_qty=60,last_price=bid,asof=at.isoformat(),iv=15)
            exit_bid=100 if bid==325 else 15
            quotes[s]=dict(timestamp=end.isoformat(),last_trade_time=end.isoformat(),last_price=exit_bid,
                           depth=dict(buy=[dict(price=exit_bid,quantity=60)],sell=[dict(price=exit_bid+1,quantity=60)]))
        samples.append(dict(chain=chain,spot=50000,expiry=expiry,decision=at.isoformat(),spread_limit=10,
            sessions=20 if i%2==0 else 25,charges=500,slippage=0,remaining=10000,funds=500000,
            margin={'1':100000,'6':100000,'Safe':100000},safe_symbols=['48000PE','48500PE','52000CE','51500CE'],forward=50000,p90_points=300,next_trading_date=end.date().isoformat(),
            observations=[dict(asof=end.isoformat(),sessions=1,quotes=quotes)]))
    matrix=replay(samples,{})[-1]['matched_comparison']
    assert len(matrix)==12
    assert all(r['matched_dates']==3 for r in matrix)
    for stats in matrix[0]['held_out'].values():
        assert stats['target_before_stop_observed_pct']==100
        assert stats['p90_samples']==1


@pytest.mark.parametrize('offset',[100,200,300,400,500,600])
@pytest.mark.parametrize('width',range(500,1001,100))
def test_condor_settings(offset,width):
    assert settings(dict(offset=offset,width=width))['method']==7
    assert settings(dict(method=6,offset=offset,width=width))['method']==6


def test_new_default_paper_entry_and_exit(hc,tmp_path):
    from banknifty.journal import Journal
    call,kite,_=hc
    repo=Journal(tmp_path/'isolated.db','demo')
    for leg in kite.master:
        if leg['strike'] in (49700,50300):
            leg['bid']=318
        if leg['strike'] in (49100,50900):
            leg['bid']=15
    c=call('scan',mode='PAPER',settings={})['candidates'][7]
    assert c['eligible'],c['blocks']
    key=call('review',mode='PAPER',settings={},expiry=c['expiry'],symbols=c['symbols'])['review']
    call('countdown',mode='PAPER',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.get(repo.owner,key),countdown=earlier,reviewed_at=earlier))
    assert call('enter',mode='PAPER',settings={},id=key,ack=True)['state']=='OPEN'
    active=call('monitor',mode='PAPER')['active'][0]
    assert active['target_inr']==pytest.approx(active['locked_profit']*.25)
    assert active['loss_trigger']==pytest.approx(active['locked_loss']*.30)
    call('close',mode='PAPER',id=key,expiry=c['expiry'],ack=True)
    assert repo.get(repo.owner,key)['state']=='CLOSED' and not kite.sent


def test_stress_replay_uses_entry_evidence_only():
    from banknifty.hcredit_replay import stress_switch
    def leg(passed,pnl):
        return dict(stress=passed,net=pnl,gross=pnl+5,fees=5)
    rows=[[leg(False,10),leg(True,-25),leg(True,100)],
          [leg(True,40),leg(True,100),leg(True,100)],
          [leg(False,-50),leg(False,100),leg(False,100)],
          [leg(None,500),leg(True,200),leg(True,200)]]
    result=stress_switch(rows)
    assert result['matched']==3 and result['changed']==result['no_trade']==1
    assert result['net_difference']==15
    assert stress_switch(rows[-1:]) is None


def test_nearest_63400_same_strike_live_and_indicative(hc):
    from banknifty.hcredit import attach_future
    call,kite,_=hc
    p=settings(dict(method=4,hourly=False))
    kite.master[-1]['bid']=63410
    c=call('scan',mode='PAPER',settings=p)['candidates'][4]
    expected=[('BUY','PE',62800),('SELL','PE',63400),('BUY','CE',64000),('SELL','CE',63400)]
    assert [(l['side'],l['kind'],l['strike']) for l in c['indicative']]==expected
    assert not c['eligible'] and not kite.sent
    m=dict(spot=63310,expiry='2027-01-25',spread_limit=5,dte=30,chain={})
    attach_future(m,kite.master,{'NFO:BANKNIFTY27JANFUT':dict(timestamp=NOW,last_price=63410)},NOW)
    for _,kind,k in expected:
        symbol=str(k)+kind
        m['chain'][symbol]=dict(strike=k,instrument_type=kind,expiry=m['expiry'],tradingsymbol=symbol,
                                last_price=100,bid=99,ask=101,bid_qty=30,ask_qty=30,age=0)
    assert PremiumBalanceStrikeEngine(m,p).legs(p)==['62800PE','63400PE','64000CE','63400CE']


def test_futures_atm_high_ratio_cannot_override_stage_or_wing(hc):
    from banknifty.hcredit import historical_fly
    call,kite,repo=hc
    cfg=dict(method=4,hourly=False,width=600,stop=30,stage=10000,pe=10000,ce=10000)
    c=call('scan',mode='PAPER',settings=cfg)['candidates'][4]
    m=dict(session=dict(last_trading_date=NOW.date().isoformat()),future_fly=c['future_fly'],
           hcredit=True,research=True,blocks=[],quality='HISTORICAL',spot=63400,iv=10,
           expiry=c['expiry'],dte=38,fees=500,remaining=60000,regime='SIDEWAYS')
    rows=[dict(l,last_price=px,strike=k,tradingsymbol=f"BANKNIFTY27JAN{k}{l['option_type']}")
          for l,px,k in zip(c['legs'],[850,1097.65,767.55,1064.25],[62800,63400,64000,63400])]
    past=historical_fly(m,c['hcredit'],c['policy'],rows)
    check=past['readiness']
    assert check['ratio']==pytest.approx(6.04,abs=.01)
    assert past['stage']==pytest.approx(49038.5)
    assert '39,038.50' in check['excess'][0] and '826.50' in check['excess'][1]
    for l,r in zip(c['legs'],rows):
        next(x for x in kite.master if x['tradingsymbol']==l['tradingsymbol'])['bid']=r['last_price']-.5
    result=call('review',settings=cfg,expiry=c['expiry'],symbols=c['symbols'])
    assert not result['review'] and not result['selected']['eligible']
    assert not kite.sent and not repo.active()


@pytest.mark.parametrize('moved,high_debit',[(False,False),(True,False),(False,True)])
def test_mock_live_futures_condor_countdown(hc,moved,high_debit,monkeypatch):
    monkeypatch.delenv('BN_PARTIAL_RISK_INR', raising=False)
    call,kite,repo=hc
    for leg in kite.master:
        if leg['strike'] in (49700,50300):
            leg['bid']=875 if high_debit else 318
        if leg['strike'] in (49100,50900):
            leg['bid']=650 if high_debit else 15
    kite.master[-1]['bid']=50012
    c=call('scan',settings={})['candidates'][7]
    if high_debit:
        assert 25000<c['stage_loss']<=c['stage_cap']==50000
        assert all(10000<w['loss']<=w['limit']==15000 for w in c['budget']['sides'].values())
        assert c['budget']['basket_limit']==10000
        for field in ('stage','pe','ce'):
            blocked=call('preview',settings={field:10000},expiry=c['expiry'],symbols=c['symbols'])['selected']
            assert not blocked['eligible']
        monkeypatch.setenv('BN_PARTIAL_RISK_INR','25000')
        restricted=call('preview',settings={},expiry=c['expiry'],symbols=c['symbols'])['selected']
        assert restricted['stage_cap']==25000 and not restricted['eligible']
        monkeypatch.delenv('BN_PARTIAL_RISK_INR')
        assert not kite.sent
    assert c['eligible'],c['blocks']
    assert c['future_fly']['strike']==50000
    key=call('review',settings={},expiry=c['expiry'],symbols=c['symbols'])['review']
    call('countdown',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.owned(key),countdown=earlier,reviewed_at=earlier))
    if moved:
        kite.master[-1]['bid']=50051
        with pytest.raises(ValueError):
            call('enter',settings={},id=key,ack=True)
        assert not kite.sent
        return
    call('enter',settings={},id=key,ack=True)
    assert [o['transaction_type'] for o in kite.sent]==['BUY','BUY']
    kite.fill(0)
    call('monitor')
    assert len(kite.sent)==2
    kite.fill(1)
    for i in (2,3):
        call('monitor')
        assert kite.sent[i]['transaction_type']=='SELL'
        kite.fill(i)
    assert call('monitor')['active'][0]['state']=='OPEN'


def test_futures_condor_63400_and_stage(hc):
    from banknifty.hcredit import historical_fly
    call,kite,repo=hc
    c=call('scan',mode='PAPER',settings={})['candidates'][7]
    m=dict(session=dict(last_trading_date=NOW.date().isoformat()),future_fly=dict(c['future_fly'],price=63412,strike=63500),
           hcredit=True,research=True,blocks=[],quality='HISTORICAL',spot=63310,iv=10,
           expiry=c['expiry'],dte=38,fees=500,remaining=60000,regime='SIDEWAYS',chain={},spread_limit=5)
    rows=[dict(l,last_price=px,strike=k,tradingsymbol=f"BANKNIFTY27JAN{k}{l['option_type']}")
          for l,px,k in zip(c['legs'],[750,940.05,660.40,894.05],[62500,63100,64300,63700])]
    m['chain']={l['tradingsymbol']:dict(l,instrument_type=l['option_type']) for l in rows}
    expected=list(m['chain'])
    for kind in ('CE','PE'):
        symbol='BANKNIFTY27JAN63300'+kind
        m['chain'][symbol]=dict(rows[0],tradingsymbol=symbol,strike=63300,instrument_type=kind)
    assert PremiumBalanceStrikeEngine(m,settings({})).legs(settings({}))==expected
    past=historical_fly(m,c['hcredit'],c['policy'],rows)
    assert past['stage']==pytest.approx(42824)
    assert past['readiness']['stage_cap']==50000
    assert past['readiness']['side_caps']==dict(PE=15000,CE=15000)
    assert not past['readiness']['excess']
    assert not kite.sent and not repo.active()


@pytest.mark.parametrize("move", [-1, 1])
def test_hcredit_cmp_refresh_and_fill_barrier(hc,move):
    call,kite,repo=hc
    cfg=dict(width=300,method=4,stop=70,cmp=True)
    c=call('scan',settings=cfg)['candidates'][1]
    assert c['eligible'],c['blocks']
    key=call('review',settings=cfg,symbols=c['symbols'],expiry=c['expiry'])['review']
    call('countdown',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.owned(key),reviewed_at=earlier,countdown=earlier))
    buys={l['tradingsymbol']:l['ask'] for l in c['legs'] if l['transaction_type']=='BUY'}
    for leg in kite.master:
        if leg['tradingsymbol'] in buys:
            leg['bid']+=move
    if move>0:
        with pytest.raises(ValueError):
            call('enter',settings=cfg,id=key,ack=True)
        assert not kite.sent
        return
    call('enter',settings=cfg,id=key,ack=True)
    assert [o['transaction_type'] for o in kite.sent]==['BUY','BUY']
    assert all(o['price']==buys[o['tradingsymbol']]-1 for o in kite.sent)
    kite.fill(0,15)
    kite.fill(1)
    call('monitor')
    assert len(kite.sent)==2
    kite.fill(0)
    for i in (2,3):
        result=call('monitor')
        assert len(kite.sent)==i+1,result['active'][0].get('reason')
        assert kite.sent[i]['transaction_type']=='SELL'
        assert kite.sent[i]['price']==180
        kite.fill(i)


def test_cmp_uses_fresh_depth_only_for_standard_entry(hc,monkeypatch):
    call,kite,_=hc
    original=kite.quote
    def quotes(keys):
        book=original(keys)
        for symbol,q in book.items():
            if symbol.endswith(('PE','CE')):
                q['last_trade_time']=NOW-timedelta(minutes=3)
        return book
    monkeypatch.setattr(kite,'quote',quotes)
    cfg=dict(width=300,method=4,stop=70)
    fixed=call('scan',settings=cfg)['candidates'][1]
    assert not fixed['eligible'] and 'Stale spot or option LTP. Refresh prices.' in fixed['blocks']
    fresh=call('scan',settings=dict(cfg,cmp=True))['candidates'][1]
    assert fresh['eligible'],fresh['blocks']
    assert fresh['conservative']['readiness']['capacity']['remaining']>0
    reviewed=call('review',settings=dict(cfg,cmp=True),symbols=fresh['symbols'],expiry=fresh['expiry'])
    assert reviewed['review'],reviewed['selected']['blocks']
    def stale(keys):
        book=quotes(keys)
        for symbol,q in book.items():
            if symbol.endswith(('PE','CE')):
                q['timestamp']=NOW-timedelta(minutes=3)
        return book
    monkeypatch.setattr(kite,'quote',stale)
    assert not call('scan',settings=dict(cfg,cmp=True))['candidates'][1]['eligible']
    assert not kite.sent


def test_hcredit_shared_capacity_shortfall():
    from banknifty.hcredit import explain_capacity,risk_summary
    c=dict(stage_cap=14360,configured_stage_cap=50000,blocks=['Trend conflict or insufficient confirmation'],
           budget=dict(basket_limit=10000,sides={k:dict(limit=14360) for k in ('PE','CE')}))
    report=risk_summary(c,settings({}),8879.5,9120.5,37259,dict(PE=14587,CE=12500),14360,300000,live=True)
    explain_capacity(report,dict(cap=60000,risk=45640,hc_monthly_left=100000,regime='UNSTABLE'),c,37259)
    assert report['capacity']['remaining']==14360
    assert '22,899.00' in report['guidance'][0]
    assert '227.00' in report['excess'][1]
    assert 'UNSTABLE' in report['guidance'][-1]


def test_deep_otm_cmp_buy_without_trade(hc,monkeypatch):
    call,kite,_=hc
    original=kite.quote
    cfg=dict(width=300,method=4,stop=70,cmp=True)
    candidate=call('scan',settings=cfg)['candidates'][1]
    symbol=candidate['legs'][0]['tradingsymbol']
    def book(keys):
        result=original(keys)
        q=result.get('NFO:'+symbol)
        if q:
            q.pop('last_price',None)
            q['depth']['sell'][0]['quantity']=1001
        return result
    monkeypatch.setattr(kite,'quote',book)
    c=call('scan',settings=cfg)['candidates'][1]
    assert c['eligible'],c['blocks']
    assert c['legs'][0]['price']==c['legs'][0]['ask']
    assert c['credit']==sum(l['quantity']*l['price']*(1 if l['transaction_type']=='SELL' else -1) for l in c['legs'])
    reviewed=call('review',settings=cfg,symbols=c['symbols'],expiry=c['expiry'])
    assert reviewed['review'],reviewed['selected']['blocks']
    assert not kite.sent


def test_safe_deep_book_freshness_and_side():
    from banknifty.hcredit import hedge_quote_issue
    leg=dict(age=1,bid=487.5,ask=495.3,bid_qty=5000,ask_qty=1001)
    assert hedge_quote_issue(leg,True) is None
    assert hedge_quote_issue(leg,False)
    assert hedge_quote_issue(dict(leg,ask_qty=1000),True)
    assert hedge_quote_issue(dict(leg,age=16),True)
    assert hedge_quote_issue(dict(leg,bid=500),True)
    assert hedge_quote_issue(dict(leg,ask_qty=0),True)


def test_safe_refresh_only_expired_hedge(hc,monkeypatch):
    call,kite,_=hc
    symbol='BANKNIFTY27JAN48000PE'
    key='NFO:'+symbol
    kite.master.append(dict(kite.master[0],strike=48000,instrument_token=7123,
                            tradingsymbol=symbol,instrument_type='PE'))
    original=kite.quote
    requests=[]
    def quotes(keys):
        result=original(keys)
        if key in keys:
            requests.append(keys)
            if len(requests)==1:
                result[key]['timestamp']=NOW-timedelta(seconds=20)
        return result
    monkeypatch.setattr(kite,'quote',quotes)
    call('scan',settings=dict(method=5,cmp=True))
    assert len(requests)==2 and requests[-1]==[key]
    assert not kite.sent


@pytest.mark.parametrize('delayed',[(0,), (2,), (0,2), (1,), (3,)])
def test_safe_delayed_depth_estimates_only(hc,monkeypatch,delayed):
    call,kite,_=hc
    keys=[]
    for i,(strike,kind) in enumerate([(48000,'PE'),(48500,'PE'),(52000,'CE'),(51500,'CE')]):
        sym=f'BANKNIFTY27JAN{strike}{kind}'
        keys.append('NFO:'+sym)
        kite.master.append(dict(kite.master[0],strike=strike,instrument_token=7710+i,
                                tradingsymbol=sym,instrument_type=kind,bid=40 if i%2==0 else 180))
    original=kite.quote
    def quotes(request):
        result=original(request)
        for i in delayed:
            if keys[i] in result:
                q=result[keys[i]]
                q['depth']['sell'][0]['quantity']=1200
                if i==2:
                    q.pop('timestamp')
                else:
                    q['timestamp']=NOW-timedelta(seconds=90)
        return result
    monkeypatch.setattr(kite,'quote',quotes)
    c=call('scan',settings=dict(method=5,cmp=True))['candidates'][5]
    assert not c['eligible'] and not c.get('order_payloads') and not kite.sent
    if delayed[0]%2:
        assert not c.get('past')
    else:
        assert c.get('past'),c['blocks']
        assert c['past']['prices']==[41,180,41,180]
        assert c['past']['credit']==8340
        assert len(c['past']['delayed'])==len(delayed)


def test_live_safe_delayed_buy_opt_in(hc,monkeypatch):
    call,kite,repo=hc
    add_safe_contracts(kite)
    for leg in kite.master:
        if leg['strike'] in (48000,52000):
            leg['bid']=50
        if leg['strike'] in (48500,51500):
            leg['bid']=230
    original=kite.quote
    qty=1200
    def quotes(keys):
        book=original(keys)
        for key,q in book.items():
            if key.endswith(('48000PE','52000CE')):
                q['timestamp']=NOW-timedelta(seconds=90)
                q['depth']['sell'][0]['quantity']=qty
        return book
    monkeypatch.setattr(kite,'quote',quotes)
    cfg=dict(method=5,cmp=True)
    assert not call('scan',settings=cfg)['candidates'][5]['eligible']
    cfg['deep_buy']=True
    def changed_ask(keys):
        result=quotes(keys)
        if len(keys)==2:
            for q in result.values():
                q['depth']['sell'][0]['price']+=.05
        return result
    monkeypatch.setattr(kite,'quote',changed_ask)
    assert not call('scan',settings=cfg)['candidates'][5]['eligible']
    monkeypatch.setattr(kite,'quote',quotes)
    c=call('scan',settings=cfg)['candidates'][5]
    assert c['eligible'],c['blocks']
    assert [l['age'] for l in c['legs'][::2]]==[90,90]
    def approve():
        key=call('review',settings=cfg,symbols=c['symbols'],expiry=c['expiry'])['review']
        call('countdown',id=key,ack=True)
        earlier=(NOW-timedelta(seconds=11)).isoformat()
        repo.save(dict(repo.owned(key),countdown=earlier,reviewed_at=earlier))
        return key
    key=approve()
    qty=1000
    with pytest.raises(ValueError):
        call('enter',settings=cfg,id=key,ack=True)
    assert not kite.sent
    qty=1200
    call('enter',settings=cfg,id=key,ack=True)
    assert [(o['transaction_type'],o['price']) for o in kite.sent]==[('BUY',51),('BUY',51)]
    kite.fill(0)
    call('monitor')
    assert len(kite.sent)==2
    kite.fill(1)
    for i in (2,3):
        result=call('monitor')
        assert len(kite.sent)==i+1,result['active'][0].get('reason')
        assert kite.sent[i]['transaction_type']=='SELL'
        kite.fill(i)


def test_index_levels_calendar_and_completed_dma():
    from banknifty.hcredit import index_levels
    from banknifty.market import SPOT
    bars=[dict(time=(NOW-timedelta(days=i)).timestamp(),close=50000-i,high=50000+i,low=50000-i)
          for i in range(1,51)]
    m=dict(spot=50000,spot_time=NOW.isoformat(),frames={'day':{'bars':bars}})
    levels=index_levels(m,{SPOT:dict(ohlc=dict(high=50001,low=49998))})
    assert levels['ranges']==dict(Day=dict(low=49998,high=50001),
        Week=dict(low=49996,high=50004),Month=dict(low=49983,high=50017))
    assert levels['dma']=={'10':49994.5,'20':49989.5,'50':49974.5}
    m['frames']['day']['bars']=bars[:10]
    assert index_levels(m,{})==dict(dma={'10':49994.5},ranges={})
