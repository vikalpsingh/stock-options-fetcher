from datetime import timedelta
import pytest
from banknifty.movement import study,levels,percentile,calculate
from banknifty.summary import distribution
from banknifty.engine import target_amount
from banknifty.journal import Journal
from test_banknifty import NOW,m,Feed


def test_excursions():
    bars=[dict(close=100,high=999 if i==0 else 101+i,low=93+i) for i in range(13)]
    r=study(bars,10,80)
    assert r['count']==3 and r['up']==pytest.approx(12.6) and r['down']==pytest.approx(5.6)
    assert r['joint']==pytest.approx(100/3)
    assert percentile([1,2,3],95)==2.9
    assert study(bars,10,95)['up']>r['up']


def test_reference_rounding():
    # Reconciliation example only, never used in runtime.
    contracts=[dict(strike=k,instrument_type=side,tradingsymbol='test')
               for k,side in [(61200,'PE'),(61300,'PE'),(67500,'CE'),(67600,'CE')]]
    r=levels(dict(up=5.70,down=4.23),63909.60,contracts)
    assert (r['PE']['strike'],r['CE']['strike'])==(61200,67600)
    assert levels(dict(up=5,down=5),100,[])['CE']['strike'] is None


def test_versioned_history(tmp_path,m):
    class Daily(Feed):
        def historical_data(self,token,start,end,interval):
            assert interval=='day'
            return [dict(date=end-timedelta(days=i),open=99,close=100,low=98,high=100+i%12)
                    for i in range(738) if (end-timedelta(days=i)).weekday()<5]
    client=Daily(m)
    repo=Journal(tmp_path/'movement.db','demo')
    a=calculate(repo,{},client,client.master,lambda:NOW)
    assert a['count']==a['sessions']-20 and a['end']=='2026-12-17'
    b=calculate(repo,dict(years=1,sessions=10,percentile=95),None,[],lambda:NOW)
    assert b['version']>a['version'] and b['count']==b['sessions']-10
    assert repo.records()==[]
    with pytest.raises(ValueError,match='DATA INCOMPLETE'):
        calculate(Journal(tmp_path/'movement.db','other'),{},None,[],lambda:NOW)


def test_holding_and_expiry_statistics(tmp_path,m,monkeypatch):
    class History(Feed):
        def historical_data(self,token,start,end,interval):
            return [dict(date=end-timedelta(days=i),open=99,close=100,low=98,high=105)
                    for i in range(1840) if (end-timedelta(days=i)).weekday()<5]
    client=History(m)
    repo=Journal(tmp_path/'windows.db','demo')
    monkeypatch.setattr('banknifty.condor.sessions',lambda *args:24)
    r=calculate(repo,dict(years=5,sessions=15,percentile=85),client,client.master,lambda:NOW)
    assert r['horizon']==15 and len(r['settlements'])==r['sessions']-24
    assert r['worst_up']==pytest.approx(5)
    cached=calculate(repo,dict(years=3,sessions=0,percentile=90),None,client.master,lambda:NOW)
    assert cached['expiry_mode'] and cached['horizon']==24 and not any(cached['settlements'])
    monkeypatch.setattr('banknifty.condor.sessions',lambda *args:None)
    with pytest.raises(ValueError,match='Expiry sessions unavailable'):
        calculate(repo,dict(sessions=0),None,client.master,lambda:NOW)


def test_model_evidence_and_target():
    market=dict(quality='LIVE',iv=15,dte=30,forward=dict(price=50000))
    assert distribution(market)
    assert not distribution(dict(market,iv=None))
    assert not distribution(dict(market,quality='STALE'))
    assert target_amount({'value':35},1383,None)==pytest.approx(484.05)

def test_manual_direction_keeps_hard_blocks(m):
    from banknifty.engine import evaluate
    m.update(regime='STRONG_BEAR')
    symbols=list(m['chain'])[:2]
    assert evaluate(m,symbols,{})['blocks']
    m.update(remaining=0)
    result=evaluate(m,symbols,{'manual_trend':True})
    assert result['warnings'] and any('portfolio' in b for b in result['blocks'])
    m.update(regime='UNCERTAIN')
    assert any('Trend' in b for b in evaluate(m,symbols,{'manual_trend':True})['blocks'])


def test_no_lookahead_or_invalid_ohlc():
    from banknifty.movement import validated
    end=NOW.date()
    bars=[dict(date=NOW-timedelta(days=i),open=100,high=101,low=99,close=100)
          for i in range(-1,365) if (NOW-timedelta(days=i)).weekday()<5]
    bars.append(dict(date=NOW+timedelta(days=3),open=0,high=0,low=0,close=0))
    assert validated(bars,end-timedelta(days=365),end,1)[-1]['date']==end.isoformat()
    bars[1]['high']=98
    with pytest.raises(ValueError,match='DATA INCOMPLETE'):
        validated(bars,end-timedelta(days=365),end,1)

def test_apply_watch_preview(tmp_path,m):
    from banknifty.movement import watch_basket
    from test_banknifty import dispatch,income_v2_config

    class Quotes(Feed):
        def historical_data(self,token,start,end,interval):
            if interval=='day' and (end-start).days>700:
                return [dict(date=end-timedelta(days=i),open=50000,high=50400,low=49600,close=50000)
                        for i in range(738) if (end-timedelta(days=i)).weekday()<5]
            return super().historical_data(token,start,end,interval)
        def basket_order_margins(self,payload):
            assert len(payload) in (2,4) and all(o['quantity']==60 for o in payload)
            return super().basket_order_margins(payload)

    path=tmp_path/'watch.db'
    kite=Quotes(m)
    repo=Journal(path,'demo')
    study=calculate(repo,{},kite,kite.master,lambda:NOW)
    body=dict(watch_version=study['version'],expiry=m['expiry'],policy={'lots':2})
    result=dispatch(path,'demo','preview',body,kite,kite.master,income_v2_config({}),lambda k,f,t:f(),lambda:NOW)
    c=result['selected']
    assert [l['strike'] for l in c['legs']]==[49300,49500,50800,50500]
    assert c['credit']==5100 and c['profit']==c['credit']-c['costs']
    assert c['loss']==pytest.approx(300*60-c['profit'])
    assert c['margin']==80000 and 0<c['pop']<100 and c['pop_source']=='BANKNIFTY ATM IV'
    assert result['review'] is None and not repo.records()
    version=study['version']
    for side,strikes,credit,width in [('PE',[49300,49500],2400,200),('CE',[50800,50500],2700,300)]:
        preview=dispatch(path,'demo','preview',dict(body,watch_side=side),kite,kite.master,
                         income_v2_config({}),lambda k,f,t:f(),lambda:NOW)
        pair=preview['selected']
        assert pair['side']==side and [l['strike'] for l in pair['legs']]==strikes
        assert [l['transaction_type'] for l in pair['legs']]==['BUY','SELL']
        assert pair['credit']==credit and pair['profit']==credit-pair['costs']
        assert pair['loss']==pytest.approx(width*60-pair['profit'])
        assert pair['margin']==80000 and 0<pair['pop']<100
        assert preview['review'] is None and not repo.records()
    data=result['market']
    for other in (dict(data,expiry='2027-02-25'),dict(data,session={'last_trading_date':'2026-12-16'})):
        with pytest.raises(ValueError,match='Historical study'):
            watch_basket(repo,version,other,{})
    with pytest.raises(ValueError,match='Historical study'):
        watch_basket(Journal(path,'another'),version,data,{})
    with pytest.raises(ValueError,match='Choose PE'):
        watch_basket(repo,version,data,{},'UNKNOWN')
    del data['chain'][c['symbols'][0]]
    assert watch_basket(repo,version,data,{},'CE')['side']=='CE'
    with pytest.raises(ValueError,match='protective PE'):
        watch_basket(repo,version,data,{})


@pytest.mark.parametrize('trend,side',[('STRONG_BULL','PE'),('MODERATE_BULL','PE'),
    ('STRONG_BEAR','CE'),('MODERATE_BEAR','CE'),('SIDEWAYS','BOTH'),
    ('UNSTABLE',None),('VOLATILITY_EXPANSION',None),('UNCERTAIN',None)])
def test_directional_watch_suggestion(trend,side):
    from banknifty.engine import directional_side
    assert directional_side(trend)==side
