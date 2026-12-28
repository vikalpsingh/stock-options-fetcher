from datetime import datetime, timedelta
import pytest
from banknifty.hcredit_regime import IST, classify, config

NOW=datetime(2026,12,23,13,0,tzinfo=IST)


def snapshot(direction=1):
    def bars(seconds,count):
        return [dict(time=(NOW-timedelta(seconds=seconds*i)).timestamp(),
                     close=50000-i*direction,high=50020-i*direction,low=49980-i*direction,
                     e20=50000-i*direction,e50=50000-i*direction) for i in range(count,0,-1)]
    m=dict(spot=50000,iv=15,dte=25,asof=NOW.isoformat(),spot_time=NOW.isoformat(),quality='LIVE',
           future_fly=dict(price=50000,at=NOW.isoformat()),futures_metrics=dict(vwap=50000-direction),
           frames={'day':dict(bars=bars(86400,100)),'5minute':dict(bars=bars(300,30)),
                   '15minute':dict(bars=bars(900,30),values=dict(adx14=28 if direction else 15,
                            plus_di=20+direction,minus_di=20-direction,RSI14=52))})
    info=dict(live=True,percent=.1,history=dict(levels={90:1,95:1.5}),config=dict(absorption=70,
              expansion=.25,minutes=30,shock=2),iv=dict(m15=0),range=dict(status='Inside range',high=50100,low=49900))
    return m,info,config(dict(event='CLEAR'))


@pytest.mark.parametrize('direction,regime',[(1,'STRONG_BULLISH'),(-1,'STRONG_BEARISH'),(0,'RANGE_BOUND')])
def test_confirmation(direction,regime):
    m,i,p=snapshot(direction)
    assert classify(m,i,p,NOW)['regime']==regime
    del m['futures_metrics']['vwap']
    assert classify(m,i,p,NOW)['regime']=='UNCERTAIN'


def test_vetoes():
    m,i,p=snapshot()
    assert classify(m,i,dict(p,event='MAJOR'),NOW)['regime']=='EVENT_RISK'
    assert classify(m,i,p,NOW+timedelta(seconds=16))['action']=='NO_TRADE'
    assert classify(m,dict(i,percent=2),p,NOW)['action']=='WAIT'
    assert classify(m,dict(i,iv=dict(m15=.5)),p,NOW)['action']=='WAIT'
    m['frames']['5minute']['bars'][-1]['low']-=4
    assert classify(m,i,p,NOW)['action']=='NO_TRADE'

from banknifty.hcredit_dynamic import choices, edge


@pytest.mark.parametrize('direction,side,count',[(1,'PE',2),(-1,'CE',2),(0,'BOTH',4)])
def test_strikes(direction,side,count):
    m,i,p=snapshot(direction)
    m.update(chain={},expiry='2027-01-25')
    state=classify(m,i,p,NOW)
    rows=list(choices(m,state,p))
    assert len(rows)==28 and rows[0]['width']==600 and rows[0]['offset']==600
    assert all(r['side']==side and len(r['strikes'])==count for r in rows)
    assert next(choices(m,dict(regime='NARROW_RANGE'),p))['offset']==300
    assert min(r['offset'] for r in choices(m,dict(regime='VOLATILE'),p))==1200


def test_edge():
    r=dict(fit=1,peak=500,cap=10000,offset=600,expected=300,net=5000,loss=4000,spread=1,
           spread_limit=10,costs=500,gross=5500,blocks=[])
    edge(r,None,config({}))
    assert r['label']=='EDGE UNVALIDATED' and r['score'] is None
    edge(r,dict(validated=True,expectancy=-300,expectancy_r=-.01,drawdown_r=1,es_r=.5),config({}))
    assert r['blocks'] and 0<=r['score']<=100

from test_banknifty import m
from banknifty.hcredit import settings
from banknifty.hcredit_dynamic import screen


def test_stage_cap(m,monkeypatch):
    import banknifty.hcredit_dynamic as d
    monkeypatch.setattr(d,'stress_path',lambda *args:[dict(gap90=0,gap95=0)])
    m.update(hcredit=True,quick=True)
    for l in m['chain'].values():
        l['last_price']=l['bid']
    row=dict(name='Test',side='BOTH',symbols=list(m['chain']),width=300,offset=500,blocks=[],
             strikes=[dict(kind=l['instrument_type'],strike=l['strike'],side='SELL' if i%2 else 'BUY')
                      for i,l in enumerate(m['chain'].values())])
    m['chain'][row['symbols'][0]]['strike']=49200
    for i,s in enumerate(row['symbols']):
        m['chain'][s].update(bid=400 if i%2==0 else 540,ask=401 if i%2==0 else 541)
    screen(m,row,dict(expected=500,gap95=100,regime='RANGE_BOUND'),config({}),settings(dict(stage=10000)),{},dict(config=dict(shock=2)),1)
    assert row['peak']>10000 and any('Peak' in b for b in row['blocks'])
    assert len(row['plan']['paths'])==6


from test_bnf_hcredit import hc
from test_hcredit_optimizer import prices
from test_banknifty import NOW as BROKER_NOW
from banknifty.hcredit_history import stats, split, historical_trade
from banknifty.journal import Journal


def test_walks_and_costs():
    rows=[dict(net=100 if i%2 else -50,margin=1000,budget=500,start=NOW+timedelta(days=i*20),
               end=NOW+timedelta(days=i*20,hours=1)) for i in range(120)]
    assert stats(rows)['expectancy']==25
    a=split(rows)
    assert a['validated']
    rows[-1]['net']=-500
    b=split(rows)
    assert a['expectancy']==b['expectancy'] and b['holdout']['expectancy']<a['holdout']['expectancy']
    sample=dict(decision=NOW.isoformat(),expiry='2027-01-25',holding='INTRADAY',calendar_verified=True,
                regime='STRONG_BULLISH',regime_asof=(NOW+timedelta(minutes=1)).isoformat())
    with pytest.raises(ValueError,match='decision evidence'):
        historical_trade(sample,settings({}),NOW+timedelta(days=1))


@pytest.mark.parametrize('regime',['STRONG_BULLISH','STRONG_BEARISH','RANGE_BOUND'])
def test_auto_paper(hc,monkeypatch,tmp_path,regime):
    from banknifty import hcredit_dynamic as d
    call,kite,_=hc
    prices(kite)
    monkeypatch.setattr(d,'classify',lambda *args:dict(regime=regime,action='EVALUATE',
                       reasons=[],expected=200,gap90=50,gap95=100))
    monkeypatch.setattr(d,'stress_path',lambda *args:[dict(gap90=0,gap95=0)])
    def req(action,**kw):
        return call(action,mode='PAPER',settings={},**kw)
    report=req('scan',dynamic=dict(event='CLEAR'))['dynamic']
    assert not kite.sent
    assert report['top'],(report['reasons'],[r['blocks'] for r in report['rows'] if len(r['symbols'])==len(r['strikes'])])
    r=report['rows'][report['selected']]
    sel=dict(symbols=r['symbols'],lots=r['lots'],regime=regime,options=dict(event='CLEAR'),
             day=BROKER_NOW.date().isoformat(),gap={})
    with pytest.raises(ValueError,match='PAPER'):
        call('review',mode='LIVE',settings={},symbols=r['symbols'],selection=sel,expiry=report['expiry'])
    key=req('review',symbols=r['symbols'],selection=sel,expiry=report['expiry'])['review']
    repo=Journal(tmp_path/'isolated.db','demo')
    req('countdown',id=key,ack=True)
    earlier=(BROKER_NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.get(repo.owner,key),reviewed_at=earlier,countdown=earlier))
    assert req('enter',id=key,ack=True,serial_ack=True)['state']=='OPEN'
    assert req('monitor')['active'][0]['covered']
    req('close',id=key,ack=True,expiry=report['expiry'])
    assert repo.get(repo.owner,key)['state']=='CLOSED' and not kite.sent

def test_archive_cache_and_net_liquidation(tmp_path):
    from banknifty.hcredit_history import archive_cache
    day=NOW-timedelta(days=5)
    end=day+timedelta(minutes=15)
    context=dict(decision=day.isoformat(),regime_asof=day.isoformat(),holding='INTRADAY',regime='STRONG_BULLISH',
                 expiry='2027-01-25',calendar_verified=True,charges=500,slippage=10,margin=40000,funds=200000,
                 future=dict(price=50000,expiry='2027-01-25',asof=day.isoformat()),lots=1,
                 cutoff=day.replace(hour=15).isoformat(),chain={},symbols=[],observations=[])
    quotes={}
    for k,bid,mark in [(48800,15,10),(49400,320,200)]:
        s=f'BANKNIFTY27JAN{k}PE'
        context['symbols'].append(s)
        context['chain'][s]=dict(expiry='2027-01-25',strike=k,instrument_type='PE',lot_size=30,
            tradingsymbol=s,asof=day.isoformat(),bid=bid,ask=bid+1,bid_qty=30,ask_qty=30)
        quotes[s]=dict(timestamp=end.isoformat(),depth=dict(buy=[dict(price=mark,quantity=30)],
                       sell=[dict(price=mark+1,quantity=30)]))
    context['observations'].append(dict(asof=end.isoformat(),quotes=quotes))
    hc=settings({})
    key,row=historical_trade(context,hc,NOW)
    assert row['net']==(320-16+10-201)*30-510
    repo=Journal(tmp_path/'hc.db','demo')
    cache=archive_cache(repo,[context],NOW,hc)
    assert archive_cache(repo,None,NOW,hc)==cache
    assert not archive_cache(Journal(tmp_path/'hc.db','other'),None,NOW,hc)['scores']
    quotes[s]['timestamp']=NOW.isoformat()
    with pytest.raises(ValueError,match='Future'):
        historical_trade(context,hc,NOW)


def test_positional_delta_and_narrow():
    m,i,p=snapshot(0)
    base=NOW.replace(hour=9,minute=15)
    m['frames']['5minute']['week']=[dict(time=(base-timedelta(days=d)+timedelta(minutes=j*5)).timestamp(),
            high=50300,low=49900) for d in range(1,7) for j in range(6)]
    assert classify(m,i,p,NOW)['regime']=='NARROW_RANGE'
    p.update(holding='POSITIONAL')
    m.update(expiry='2027-01-25',chain={})
    for kind,k,delta in [('PE',49000,-.15),('CE',51000,.13),('CE',50300,.45)]:
        m['chain'][k]=dict(instrument_type=kind,strike=k,iv=15,expiry=m['expiry'],delta=delta,tradingsymbol=str(k))
    rows=list(choices(m,classify(m,i,p,NOW),p))
    assert len(rows)==7 and rows[0]['offset']==1000


def test_margin_memo_per_snapshot():
    from banknifty.hcredit_dynamic import MarginSnapshot
    calls=[]
    class Mock:
        def basket_order_margins(self,orders):
            calls.append(orders)
            return len(calls)
    snap=MarginSnapshot(Mock())
    assert snap.basket_order_margins([dict(price=5)])==snap.basket_order_margins([dict(price=5)])
    assert snap.basket_order_margins([dict(price=6)])==2
    assert MarginSnapshot(Mock()).basket_order_margins([dict(price=5)])==3
