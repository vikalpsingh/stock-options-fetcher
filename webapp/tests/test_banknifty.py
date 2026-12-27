import json
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import pytest
from banknifty.engine import evaluate,margin_check,rank
from banknifty.journal import Journal, start, monitor, history

NOW=datetime(2026,12,18,11,tzinfo=ZoneInfo('Asia/Kolkata'))
class Kite:
    def basket_order_margins(self,payload):
        return {'initial':{'total':80000},'final':{'total':60000}}
    def quote(self,keys):
        return {key:dict(timestamp=NOW,last_price=20,depth={
            'buy':[dict(price=20,quantity=90)],'sell':[dict(price=20.1,quantity=90)]}) for key in keys}

@pytest.fixture
def m():
    chain={}
    for i,(k,bid,kind) in enumerate([(49300,39,'PE'),(49500,80,'PE'),(50800,39,'CE'),(50500,85,'CE')]):
        s='BANKNIFTY27JAN'+str(k)+kind
        chain[s]=dict(strike=k,bid=bid,ask=bid+1,bid_qty=60,ask_qty=60,instrument_token=i+1,
                      tradingsymbol=s,instrument_type=kind,lot_size=30,tick_size=.05,age=0,
                      expiry='2027-01-25',iv=15,delta=.1,asof=NOW.isoformat())
    return dict(chain=chain,expiry='2027-01-25',quality='LIVE',iv=15,spot=50000,remaining=60000,
                blocks=[],fees=500,spread_limit=8,regime='SIDEWAYS',margin=500000,funds=400000,dte=38)

def candidate(m):
    return margin_check(Kite(),m,evaluate(m,list(m['chain']),{'auto':True}))

def test_ranking(m):
    c=candidate(m)
    assert c['eligible'] and c['profit']==2038 and c['loss']==6962
    assert c['margin']==80000 and c['credit']==2550
    assert rank(m,{})['BOTH'][0]['symbols']==list(m['chain'])
    with pytest.raises(ValueError):
        evaluate(m,list(reversed(m['chain'])),{})
    for key,value in [('remaining',6000),('quality','STALE'),('iv',None),('regime','STRONG_BULL'),('margin',100000)]:
        assert not candidate(dict(m,**{key:value}))['eligible']

def test_paper_roundtrip(tmp_path,m):
    db=tmp_path/'paper.db'
    repo=Journal(db,'demo')
    c=candidate(m)
    key=repo.review(c)
    row=repo.get(repo.owner,key)
    row['reviewed_at']=NOW.isoformat()
    repo.save(row)
    with pytest.raises(ValueError):
        start(repo,key,c,NOW)
    row=start(repo,key,c,NOW+timedelta(seconds=11))
    assert row['state']=='OPEN'
    assert [l['payload']['transaction_type'] for l in row['legs']]==['BUY','BUY','SELL','SELL']
    with pytest.raises(ValueError):
        start(repo,key,c,NOW+timedelta(seconds=12))
    assert not Journal(db,'other').active()
    repo=Journal(db,'demo')
    closed=monitor(repo,Kite(),lambda: NOW+timedelta(seconds=12))[0]
    assert closed['state']=='CLOSED',closed
    assert [o['side'] for o in closed['orders'][4:]]==['BUY','BUY','SELL','SELL']
    assert closed['net']==pytest.approx(2032)
    assert not monitor(repo,Kite(),lambda:NOW)
    assert len(history(repo,NOW)['trades'])==1
    json.dumps(history(repo,NOW),allow_nan=False)


from banknifty.service import dispatch
from banknifty.market import SPOT
from nifty_options_engine.config import income_v2_config

class Feed(Kite):
    def __init__(self,m):
        self.master=[dict(r,name='BANKNIFTY',exchange='NFO') for r in m['chain'].values()]
        for i,kind in enumerate(['CE','PE']):
            self.master.append(dict(self.master[0],tradingsymbol='BANKNIFTY27JAN50000'+kind,
                                    instrument_type=kind,strike=50000,bid=850,instrument_token=5+i))
    def positions(self):
        return {'net':[]}
    def orders(self):
        return []
    def margins(self):
        return {'equity':dict(enabled=True,net=500000,available={'live_balance':400000,'cash':400000})}
    def quote(self,keys):
        result=super().quote(keys)
        for r in self.master:
            key='NFO:'+r['tradingsymbol']
            if key in result:
                result[key]['last_price']=r['bid']+.5
                result[key]['depth']['buy'][0]['price']=r['bid']
                result[key]['depth']['sell'][0]['price']=r['bid']+1
        if SPOT in keys:
            result[SPOT].update(last_price=50000,instrument_token=101)
        return result
    def historical_data(self,token,start,end,interval):
        step={'5minute':5,'15minute':15,'60minute':60,'day':1440}[interval]
        end=end.replace(hour=0) if interval=='day' else end
        return [dict(date=end-timedelta(minutes=i*step),open=50000-i,close=50001-i,
                     high=50002-i,low=49999-i,volume=100) for i in range(300,0,-1)]

def scan(path,m):
    kite=Feed(m)
    return dispatch(path,'demo','scan',{},kite,kite.master,income_v2_config({}),
                    lambda key,fetch,ttl:fetch(),lambda:NOW)

def test_snapshot(tmp_path,m):
    data=scan(tmp_path/'mock.db',m)
    json.dumps(data,allow_nan=False)
    assert len(data['ranked']['PE'][0]['stress'])==5
    assert data['market']['iv']>0
    assert data['market']['regime']=='STRONG_BULL'
    assert data['ranked']['PE'][0]['eligible'],data['ranked']['PE'][0]['blocks']
    assert data['decision']=='BULL_PUT_CREDIT_SPREAD'

def test_live_never_available(m,tmp_path):
    with pytest.raises(ValueError,match='locked'):
        dispatch(tmp_path/'none','demo','enter',{'mode':'LIVE'},None,None,None,None,None)


@pytest.mark.parametrize('wing',['PE','CE'])
def test_wing_then_full_close(tmp_path,m,wing):
    repo=Journal(tmp_path/'sample.db','demo')
    c=candidate(m)
    c['policy']['auto']=False
    key=repo.review(c)
    row=repo.get(repo.owner,key)
    row['reviewed_at']=(NOW-timedelta(seconds=12)).isoformat()
    repo.save(row)
    start(repo,key,c,NOW)
    result=monitor(repo,Kite(),lambda:NOW,key,wing)[0]
    assert result['state']=='OPEN' and result['wings']==['PE' if wing=='CE' else 'CE']
    assert [r['side'] for r in result['orders'][4:]]==['BUY','SELL']
    with pytest.raises(ValueError):
        monitor(repo,Kite(),lambda:NOW,key,wing)
    result=monitor(repo,Kite(),lambda:NOW,key)[0]
    assert result['state']=='CLOSED' and result['net']==pytest.approx(2032)


@pytest.mark.parametrize('case',['STOP_LOSS','TIME_EXIT','MANUAL'])
def test_monitor_recovery(tmp_path,m,case):
    from banknifty.journal import run_once
    db=tmp_path/'sample.db'
    repo=Journal(db,'demo')
    c=candidate(m)
    c['policy']['holding']='INTRADAY'
    key=repo.review(c)
    row=repo.get(repo.owner,key)
    row['reviewed_at']=(NOW-timedelta(seconds=12)).isoformat()
    repo.save(row)
    start(repo,key,c,NOW)
    class Offline:
        def quote(self,keys):
            raise TimeoutError()
    result=monitor(repo,Offline(),lambda:NOW,key if case=='MANUAL' else None)[0]
    assert result['net'] is None and result['profile']['loss']==6962
    assert monitor(repo,Kite(),lambda:NOW+timedelta(seconds=30))[0]['net'] is None
    now=NOW.replace(hour=15,minute=21) if case=='TIME_EXIT' else NOW
    class Recovery(Kite):
        def quote(self,keys):
            book=super().quote(keys)
            for k,q in book.items():
                q['timestamp']=now
                if case=='TIME_EXIT' and k.endswith('49500PE'):
                    q['depth']['sell'][0]['price']=70
                if case=='STOP_LOSS' and k.endswith('49500PE'):
                    q['depth']['sell'][0]['price']=250
            return book
    run_once(db,lambda _:Recovery(),lambda:now)
    assert history(repo,now)['trades'][0]['reason']==case

def test_unmatched_short_and_pending_order(m):
    from banknifty.engine import portfolio
    feed=Feed(m)
    p=dict(tradingsymbol=feed.master[1]['tradingsymbol'],quantity=-30,product='NRML',
           exchange='NFO',average_price=80)
    for positions,orders in [([p],[]),([],[dict(p,status='OPEN')])]:
        risk=portfolio(feed.master,positions,orders,{},NOW,'demo',[],income_v2_config({}),0)
        assert risk['remaining'] is None

def test_separate_book_is_index_scoped_and_keeps_shared_cap(m):
    from banknifty.engine import portfolio
    master=[dict(r,name='NIFTY',tradingsymbol=r['tradingsymbol'].replace('BANKNIFTY','NIFTY'))
            for r in Feed(m).master[:2]]
    legs=[dict(tradingsymbol=r['tradingsymbol'],quantity=qty,product='NRML',exchange='NFO',
               average_price=avg) for r,qty,avg in zip(master,(30,-30),(40,80))]
    def check(desk='BANKNIFTY',reserved=0):
        return portfolio(master,legs,[],{},NOW,'demo',[],income_v2_config({}),reserved,desk,separate=True)
    assert check()['risk']==4800
    assert check(reserved=59000)['remaining']==0
    assert check('NIFTY')['remaining'] is None
    master[0]['expiry']='2027-01-28'
    assert check()['remaining'] is None
    master[0]['expiry']=master[1]['expiry']
    legs[0]['average_price']=None
    assert check()['remaining'] is None
    m.update(separate_positions=True,positions=[dict(symbol=next(iter(m['chain'])))])
    assert any('already held' in reason for reason in candidate(m)['blocks'])


def test_live_test_existing_debit_vertical_and_actual_shortfall(m):
    from banknifty.engine import portfolio
    master=Feed(m).master[:2]
    legs=[dict(tradingsymbol=r['tradingsymbol'],quantity=qty,product='NRML',exchange='NFO',
               average_price=avg) for r,qty,avg in zip(master,(-30,30),(40,80))]
    def check(separate):
        return portfolio(master,legs,[],{},NOW,'demo',[],income_v2_config({}),0,separate=separate)
    assert check(False)['remaining'] is None
    assert check(True)['reserve_by_index']=={'BANKNIFTY':1200}
    legs[0]['quantity']=-60
    blocked=check(True)
    assert blocked['remaining'] is None
    assert any('60 short / 30 long · 30 uncovered units' in b for b in blocked['blocks'])
    assert not any('verified hedge 0' in b for b in blocked['blocks'])


def test_600_point_live_test_remains_over_limit_even_with_capacity(m):
    m.update(spot=62700,live_entry=True,remaining=60000,regime='SIDEWAYS')
    rows=list(m['chain'].values())
    m['chain']={}
    for i,(row,strike,price) in enumerate(zip(rows,[59500,60100,65900,65300],[186.8,254.05,220.85,338.45])):
        symbol='BANKNIFTY27JAN'+str(strike)+row['instrument_type']
        m['chain'][symbol]=dict(row,tradingsymbol=symbol,strike=strike,
                                bid=price if i%2 else price-.05,ask=price+.05 if i%2 else price)
    c=evaluate(m,list(m['chain']),dict(lots=1,basis='INR_NET_PROFIT',value=4000))
    assert [c['profit'],c['loss'],c['entry_outlay'],c['stage_loss']]==pytest.approx(
        [5033.5,12966.5,12741.5,23120])
    assert c['stage_cap']==c['configured_stage_cap']==10000
    assert any('Intermediate' in b for b in c['blocks'])
    assert any('Per-lot loss' in b for b in c['blocks'])


def test_january_condor_reference_calendar(monkeypatch):
    from datetime import date
    from banknifty import nse_reference as ref
    from banknifty.condor import sessions
    monkeypatch.setattr(ref.calendar,'_calendar_2027',None)
    monkeypatch.setattr(ref,'_feeds',{'holidays':(None,'2027 absent from NSE F&O feed')})
    today=date(2026,12,23)
    assert sessions(today,'2027-01-25',True)==22
    assert sessions(today,'2027-01-26',True) is None
    assert sessions(today,'2027-02-01',True) is None
    assert sessions(today,'2027-01-25') is None
    assert ref.calendar.get_nse_market_session(NOW.replace(year=2027,month=1,day=4))['status']=='SESSION_UNKNOWN'
    ref._feeds['holidays']=(None,'Incomplete 2027 exchange calendar')
    assert sessions(today,'2027-01-25',True) is None
    rows=[dict(tradingDate=date.fromisoformat(d).strftime('%d-%b-%Y'),description='Closed')
          for d in ref.WEEKDAY_CLOSURES_2027]
    assert set(ref.holidays(dict(FO=rows,CM=rows)))==ref.WEEKDAY_CLOSURES_2027
    with pytest.raises(ValueError):
        ref.holidays(dict(FO=rows[1:],CM=rows[1:]))


def test_gpt_expires_and_cannot_execute():
    from banknifty.research import advise
    facts=dict(positions=[],asof=NOW.isoformat(),candidates=[])
    reply=dict(underlying='BANKNIFTY',recommended_strategy='NO_TRADE',selected_candidate_id=None,
               reasons=[],entry_conditions=[],invalidation_conditions=[],risk_vetoes=[],execution_permitted=False)
    def advisor(*args):
        return json.dumps(reply)
    assert advise(facts,advisor,lambda:NOW)['execution_permitted'] is False
    with pytest.raises(ValueError):
        advise(facts,advisor,lambda:NOW+timedelta(minutes=2))
    reply['execution_permitted']=True
    with pytest.raises(ValueError):
        advise(facts,advisor,lambda:NOW)

def test_replay_requires_observed_depth():
    from banknifty.research import replay
    rows=[]
    for i in range(3):
        at=NOW+timedelta(days=i)
        end=at+timedelta(hours=1)
        legs=[dict(symbol=k,quantity=qty,entry_quote=dict(q,timestamp=at),exit_quote=dict(q,timestamp=end))
              for (k,q),qty in zip(Kite().quote(['a','b']).items(),[-30,30])]
        rows.append(dict(strategy='PE',entry=at,exit=end,decision=at,legs=legs,charges=100,slippage=5))
    assert replay(rows)['PE']['held_out']['net_pnl']==pytest.approx(-111)
    rows[0]['legs'][0]['entry_quote']['depth']={}
    with pytest.raises(ValueError):
        replay(rows)


def test_competing_reviews_and_changed_contract(tmp_path,m):
    repo=Journal(tmp_path/'claims.db','demo')
    c=candidate(m)
    keys=[repo.review(c) for _ in range(2)]
    for key in keys:
        row=repo.get(repo.owner,key)
        row['reviewed_at']=(NOW-timedelta(seconds=12)).isoformat()
        repo.save(row)
    with pytest.raises(ValueError):
        start(repo,keys[0],dict(c,credit=c['credit']-1),NOW)
    start(repo,keys[0],c,NOW)
    with pytest.raises(ValueError):
        start(repo,keys[1],c,NOW)
    assert len(repo.active())==1

def test_strike_expiry_and_risk_limits(m):
    from banknifty.market import universe
    feed=Feed(m)
    assert universe(feed.master,NOW.date())[1]==m['expiry']
    with pytest.raises(ValueError):
        universe(feed.master,NOW.date(),'2026-12-28')
    for field,value in [('bid_qty',0),('age',17)]:
        r=m['chain'][list(m['chain'])[1]]
        old=r[field]
        r[field]=value
        assert not candidate(m)['eligible']
        r[field]=old
    m['chain'][list(m['chain'])[2]]['strike']=51000
    assert not candidate(m)['eligible']
    m['chain'][list(m['chain'])[0]]['expiry']='2027-02-22'
    with pytest.raises(ValueError):
        candidate(m)


def test_page_actions_end_to_end(tmp_path,m):
    path=tmp_path/'actions.db'
    for leg in m['chain'].values():
        leg['strike']+=2000 if leg['instrument_type']=='CE' else -2000
        leg['tradingsymbol']=f"BANKNIFTY27JAN{leg['strike']}{leg['instrument_type']}"
    kite=Feed(m)
    cache={}
    def cached(key,fetch,ttl):
        if key not in cache:
            cache[key]=fetch()
        return cache[key]
    def request(action,**body):
        return dispatch(path,'demo',action,body,kite,kite.master,income_v2_config({}),cached,lambda:NOW)
    scan_data=request('scan')
    pe=scan_data['ranked']['PE'][0]
    params=dict(symbols=pe['symbols'],expiry=m['expiry'],policy={'auto':False})
    assert request('preview',**params)['selected']['eligible']
    key=request('review',**params)['review']
    repo=Journal(path,'demo')
    row=repo.get(repo.owner,key)
    assert request('countdown',id=key,ack=True)['state']=='COUNTDOWN'
    row=repo.get(repo.owner,key)
    row['countdown']=row['reviewed_at']=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(row)
    with pytest.raises(ValueError):
        request('enter',id=key,ack=False)
    assert request('enter',id=key,ack=True)['state']=='OPEN'
    active=request('monitor')['active'][0]
    assert active['wings']==['PE'] and active['net']<0
    assert request('close',id=key,ack=True)['active'][0]['state']=='CLOSED'
    assert request('history')['trades'][0]['net']==pytest.approx(active['net'])


@pytest.mark.parametrize('mode',['PAPER','LIVE'])
def test_weekend_scan_and_manual_preview_without_live_approval(tmp_path,m,mode):
    class Weekend(Feed):
        def quote(self,keys):
            result=super().quote(keys)
            for item in self.master:
                q=result.get('NFO:'+item['tradingsymbol'])
                if q:
                    q.update(depth={'buy':[],'sell':[]},last_price=item['bid'],last_trade_time=NOW)
            return result
        def positions(self):
            raise TimeoutError()
        def basket_order_margins(self,payload):
            assert payload[0]['transaction_type']=='BUY'
            return super().basket_order_margins(payload)
    kite=Weekend(m)
    path=tmp_path/'historical.db'
    def request(action,**kwargs):
        return dispatch(path,'demo',action,dict(mode=mode,**kwargs),kite,kite.master,
                        income_v2_config({}),lambda k,f,t:f(),lambda:NOW+timedelta(days=1),
                        permit=lambda _:pytest.fail('Research requested LIVE permission'))
    scan_result=request('scan')
    assert scan_result['market']['research'] and scan_result['market']['risk'] is None
    assert scan_result['best'] and scan_result['decision'].startswith('RESEARCH')
    pick=next(c for group in scan_result['ranked'].values() for c in group if c['id']==scan_result['best'])
    assert pick['margin']==80000 and pick['pop'] is None
    for side in ('PE','CE'):
        assert scan_result['ranked'][side][0]['margin']==80000
    for group in scan_result['ranked'].values():
        assert group
        for c in group:
            assert not c['eligible'] and not c['order_payloads']
            assert all(l['source']=='LTP' and not l.get('bid') for l in c['legs'])
    result=request('preview',symbols=list(m['chain']))
    assert not result['review'] and result['selected']['credit']==2610
    assert not Journal(path,'demo').records()


def test_weekend_snapshot_is_profile_and_session_bound(tmp_path,m):
    path=tmp_path/'snapshot.db'
    scan(path,m)
    def offline(days,account='demo'):
        return dispatch(path,account,'scan',{},None,[],income_v2_config({}),
                        lambda k,f,t:f(),lambda:NOW+timedelta(days=days))
    result=offline(1)
    assert result['best'] and result['market']['cached'] and result['market']['research']
    assert result['market']['risk'] is None and result['market']['funds'] is None
    pick=next(c for group in result['ranked'].values() for c in group if c['id']==result['best'])
    assert pick['saved_margin'] and pick['margin']==80000
    with pytest.raises(ValueError,match='No saved'):
        offline(1,'other')
    with pytest.raises(ValueError,match='No saved'):
        offline(8)
    with pytest.raises(ValueError):
        offline(0)

@pytest.mark.parametrize('lots',[1,2,3,4])
def test_selected_lots(m,lots):
    symbols=list(m['chain'])
    base=evaluate(m,symbols,{})
    c=evaluate(m,symbols,{'lots':lots})
    for k in ('profit','loss','credit','stage_loss'):
        assert c[k]==pytest.approx(base[k]*lots)
    assert all(l['quantity']==30*lots for l in c['legs']+c['order_payloads'])
    assert c['stage_cap']==min(10000*lots,25000)
    if lots==3:
        assert not c['liquid']

@pytest.mark.parametrize('lots',[0,5,1.5,True,'2'])
def test_reject_invalid_lots(m,lots):
    with pytest.raises(ValueError):
        evaluate(m,list(m['chain']),{'lots':lots})

