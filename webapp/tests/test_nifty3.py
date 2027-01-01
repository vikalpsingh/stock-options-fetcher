from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import pytest
from nifty3.domain import configuration,generate,expiries,preview
from nifty3.repository import Repository
from nifty3.service import dispatch

NOW=datetime(2026,11,27,10,30,tzinfo=ZoneInfo('Asia/Kolkata'))
EXPIRY='2026-12-29'


def master():
    return [dict(name='NIFTY',exchange='NFO',tradingsymbol=f'N{strike}{side}',
        instrument_type=side,strike=strike,expiry=EXPIRY,lot_size=75,
        instrument_token=strike+(1 if side=='PE' else 2),tick_size=.05)
        for side in ('PE','CE') for strike in range(23000,28501,100)]


@pytest.mark.parametrize('strategy,count',[('IRON_CONDOR',4),('BULL_PUT_SPREAD',2),('BEAR_CALL_SPREAD',2)])
@pytest.mark.parametrize('lots',[1,2,4,6])
def test_listed_selection_and_quantities(strategy,count,lots):
    b=generate(dict(expiry=EXPIRY,strategy=strategy,lots=lots),master(),26000,NOW)
    assert len(b['legs'])==count
    assert all(l['quantity']==75*lots for l in b['legs'])
    assert b['distance']==520 and b['target']==1200
    short={l['option_type']:l['strike'] for l in b['legs'] if l['side']=='SELL'}
    assert all(abs(s-26000)>=520 for s in short.values())
    assert all(l['expiry']==EXPIRY for l in b['legs'])


def test_scaling_and_policy_boundaries():
    b=generate(dict(expiry=EXPIRY,lots=6,scaling='PER_LOT'),master(),26000,NOW)
    assert b['target']==7200 and b['loss_trigger']==14700
    for raw in ({'lots':3},{'lots':True},{'otm_points':499},{'min_otm_pct':1.9},{'loss_trigger':float('nan')},{'execution_mode':'INVALID'}):
        with pytest.raises(ValueError):configuration(raw)
    with pytest.raises(ValueError):generate(dict(expiry='2026-12-01'),master(),26000,NOW)
    rows=master();rows[0]['lot_size']=65
    assert expiries(rows,NOW)[0]['lot_sizes']==[65,75]
    b=generate(dict(expiry=EXPIRY),master(),26000,NOW)
    rows=master()
    next(r for r in rows if r['tradingsymbol']==b['legs'][0]['symbol'])['lot_size']=65
    with pytest.raises(ValueError,match='lot sizes'):generate(dict(expiry=EXPIRY),rows,26000,NOW)


@pytest.mark.parametrize('points,pct,distance',[(500,2,520),(900,2,900),(500,3,780),(1000,4,1040)])
def test_strategy_config_controls_otm_distance(points,pct,distance):
    b=generate(dict(expiry=EXPIRY,otm_points=points,min_otm_pct=pct),master(),26000,NOW)
    assert b['distance']==distance
    shorts={l['option_type']:l['strike'] for l in b['legs'] if l['side']=='SELL'}
    assert 26000-shorts['PE']>=distance and shorts['CE']-26000>=distance
    assert 26000-shorts['PE']<distance+100 and shorts['CE']-26000<distance+100
    for side in ('PE','CE'):
        hedge=next(l['strike'] for l in b['legs'] if l['option_type']==side and l['side']=='BUY')
        assert hedge==shorts[side]+(-300 if side=='PE' else 300)


def test_persistence_isolation_csrf_expiry_and_no_execution(tmp_path):
    r=Repository(tmp_path/'app.db');r.initialize('a');r.initialize('b')
    with pytest.raises(PermissionError):r.authorize('a',r.state('b')['csrf'])
    r.save_config('a',dict(expiry=EXPIRY,lots=4))
    assert Repository(r.path).state('a')['config']['lots']==4
    assert r.state('b')['config']['lots']==1
    p=r.save_preview('a',{'test':1},NOW)
    with pytest.raises(PermissionError):r.get_preview('b',p['preview_id'],NOW)
    with pytest.raises(ValueError):r.get_preview('a',p['preview_id'],NOW+timedelta(seconds=30))
    def forbidden(*a):pytest.fail('No broker access permitted')
    for action in ('place','close'):
        with pytest.raises(PermissionError):
            dispatch(r,'a',action,{'csrf':r.state('a')['csrf']},NOW,forbidden,forbidden,forbidden,{})


def test_strict_preview_enforces_depth_margin_and_net_loss(monkeypatch):
    monkeypatch.setattr('nifty3.domain.build_ticket',lambda *a:dict(checks=[],estimated_fees=100,risk={'current_defined_max_loss':0}))
    b=generate(dict(expiry=EXPIRY,max_loss_per_lot=20000),master(),26000,NOW)
    quotes={}
    for l in b['legs']:
        price=100 if l['side']=='SELL' else 60
        quotes['NFO:'+l['symbol']]=dict(timestamp=NOW,depth={'buy':[dict(price=price,quantity=1000)],'sell':[dict(price=price,quantity=1000)]})
    context=dict(now=NOW,quotes=quotes,margin=30000,funds=50000,broker_available_margin=100000,broker_available_funds=50000,market_session={'new_entries_allowed':True})
    result=preview(b,context,{'max_total_nifty_defined_loss_inr':100000})
    assert result['gross_credit']==6000 and result['maximum_loss']==16600
    assert result['risk_eligible'] and result['execution_enabled'] is False
    context['funds']=1
    quotes['NFO:'+b['legs'][0]['symbol']]['timestamp']=NOW-timedelta(seconds=16)
    result=preview(b,context,{'max_total_nifty_defined_loss_inr':100000})
    assert not result['risk_eligible']
    assert any('margin' in s for s in result['reasons'])
    assert any('15 seconds' in s for s in result['reasons'])


def test_ui_has_no_enabled_execution_controls():
    from nifty3.ui import render
    html=render([('nifty3','NIFTY-Research')]).decode()
    assert '<title>NIFTY-Research</title>' in html
    assert '<h1>NIFTY-Research · Basket execution</h1>' in html
    assert 'id="place-basket" disabled' in html and 'Start 10-second countdown' in html
    assert 'textContent' in html and 'csrf:state.csrf' in html


def test_closed_market_test_never_calls_kite(tmp_path,monkeypatch):
    repo=Repository(tmp_path/'simulation.db');repo.initialize('a')
    b=generate(dict(expiry=EXPIRY),master(),26000,NOW)
    p=repo.save_preview('a',{**b,'market_session':{'status':'MARKET_CLOSED'}},NOW)
    monkeypatch.setattr('nifty3.service.get_nse_market_session',lambda now:{'status':'MARKET_CLOSED'})
    body=dict(csrf=repo.state('a')['csrf'],confirmation=True,preview_id=p['preview_id'])
    def forbidden(*args):pytest.fail('Simulation must never call any Kite method')
    with pytest.raises(PermissionError):dispatch(repo,'a','test-rejection',body,NOW,forbidden,forbidden,forbidden,{})
    result=dispatch(repo,'a','test-rejection',body,NOW+timedelta(seconds=11),forbidden,forbidden,forbidden,{})
    assert result['state']=='TEST_REJECTED' and not result['all_filled']
    assert [l['status'] for l in result['legs']].count('SIMULATED_REJECTION')==1
    assert all(l['filled']==0 and l['order_id'] is None for l in result['legs'])
    assert dispatch(repo,'a','test-rejection',body,NOW+timedelta(seconds=12),forbidden,forbidden,forbidden,{})==result


def test_closed_market_indicative_prices_and_combined_pop(monkeypatch):
    monkeypatch.setattr('nifty3.domain.build_ticket',lambda *a:dict(checks=[],estimated_fees=100,risk={'current_defined_max_loss':0}))
    b=generate(dict(expiry=EXPIRY),master(),26000,NOW)
    quotes={'NFO:'+l['symbol']:dict(last_price=100 if l['side']=='SELL' else 60,timestamp=NOW-timedelta(days=1)) for l in b['legs']}
    context=dict(now=NOW,quotes=quotes,vix=18,margin=30000,funds=50000,broker_available_margin=100000,broker_available_funds=50000,market_session={'status':'MARKET_CLOSED','new_entries_allowed':False})
    result=preview(b,context,{'max_total_nifty_defined_loss_inr':100000})
    assert result['maximum_profit']==5900 and result['maximum_loss']==16600
    assert 0<result['pop_pct']<100
    assert set(result['breakevens'])=={'PE','CE'}
    assert all(l['limit'] is None and l['valuation_price'] for l in result['legs'])
    assert not any('15 seconds' in s for s in result['reasons'])
    assert not result['risk_eligible'] and not result['execution_enabled']
    # A missing leg is UNKNOWN, not zero cost or a fabricated large credit.
    quotes.pop(next(iter(quotes)))
    result=preview(b,context,{'max_total_nifty_defined_loss_inr':100000})
    assert result['maximum_profit'] is None and result['maximum_loss'] is None and result['pop_pct'] is None


def test_generate_loads_combined_preview_after_hours_but_blocks_stale_open_spot(tmp_path,monkeypatch):
    repo=Repository(tmp_path/'closed.db');repo.initialize('a')
    body=dict(csrf=repo.state('a')['csrf'],config=dict(expiry=EXPIRY))
    class ReadOnly:
        def quote(self,keys):return {'NSE:NIFTY 50':dict(last_price=26000,timestamp=NOW-timedelta(days=1))}
    called=[]
    def context_loader(selection,rows):
        called.append(selection)
        return dict(spot=26000,now=NOW)
    monkeypatch.setattr('nifty3.service.preview',lambda b,c,r:{**b,'maximum_profit':123,'maximum_loss':456})
    monkeypatch.setattr('nifty3.service.get_nse_market_session',lambda n:dict(status='MARKET_OPEN'))
    with pytest.raises(ValueError,match='15 seconds'):
        dispatch(repo,'a','generate',body,NOW,ReadOnly,master,context_loader,{})
    assert not called
    monkeypatch.setattr('nifty3.service.get_nse_market_session',lambda n:dict(status='MARKET_CLOSED'))
    result=dispatch(repo,'a','generate',body,NOW,ReadOnly,master,context_loader,{})
    assert len(called)==1 and result['maximum_profit']==123 and result['preview_id']

@pytest.mark.parametrize('session',['MARKET_CLOSED','MARKET_OPEN'])
def test_preview_refresh_has_new_id_and_exact_30_second_lifetime(tmp_path,session):
    from nifty3.repository import Repository
    from datetime import timedelta,datetime
    repo=Repository(tmp_path/'refresh.db');repo.initialize('a')
    payload={'market_session':{'status':session}}
    first=repo.save_preview('a',payload,NOW)
    fresh=repo.save_preview('a',payload,NOW+timedelta(seconds=31))
    assert first['preview_id']!=fresh['preview_id']
    assert datetime.fromisoformat(fresh['expires_at'])-datetime.fromisoformat(fresh['created_at'])==timedelta(seconds=30)
    with pytest.raises(ValueError,match='expired'):
        repo.get_preview('a',first['preview_id'],NOW+timedelta(seconds=30))
    assert repo.get_preview('a',fresh['preview_id'],NOW+timedelta(seconds=32))['preview_id']==fresh['preview_id']


def test_nifty3_exchange_clock_skew(monkeypatch):
    from nifty3.spot import receipt_time
    from app_time import is_quote_fresh
    times = iter([NOW, NOW+timedelta(milliseconds=35)])
    waits = []
    monkeypatch.setattr('time.sleep', waits.append)
    quotes = {'leg': dict(timestamp=NOW+timedelta(milliseconds=28))}
    actual = receipt_time(quotes, ['leg'], lambda: next(times))
    assert len(waits)==1 and is_quote_fresh(quotes['leg'], 15, actual)
    quotes['leg']['timestamp'] = NOW+timedelta(seconds=5)
    assert receipt_time(quotes, ['leg'], lambda: NOW)==NOW and len(waits)==1
