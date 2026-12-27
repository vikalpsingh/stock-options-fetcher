from datetime import datetime, timedelta
import pytest
from banknifty import strategy_action_recommendation_service as risk

NOW=datetime(2026,12,23,9,15,tzinfo=risk.IST)


def test_rank():
    def candidate(net,loss,pop,margin,eligible=True):
        return dict(conservative=dict(net=net,risk=loss),pop=pop,margin=margin,eligible=eligible)
    items=dict(a=candidate(12,4,55,90),b=candidate(10,5,65,100),
               blocked=candidate(99,1,99,10,False),missing=candidate(99,1,None,10))
    assert risk.rank(items)==['a','b']
    items['a']['eligible']=False
    assert risk.rank(items)==['b']


def test_gap_distribution_excludes_current():
    bars=[dict(date=NOW-timedelta(days=i),open=101 if i else 120,close=100) for i in range(230,-1,-1)]
    result=risk.gaps(bars,NOW.date(),1)
    assert result['count']==229 and result['levels'][90]==1
    assert not risk.gaps(bars,NOW.date(),2)


def test_completed_only():
    bars=[dict(time=(NOW+timedelta(minutes=i*5)).timestamp(),high=104,low=99,close=101) for i in range(9)]
    for r in bars[6:8]:
        r.update(high=109,close=108)
    def at(minutes):
        return risk.opening(bars,NOW+timedelta(minutes=minutes),NOW,30,0,100)['status']
    assert at(29)=='Forming'
    assert at(34)=='Inside range'
    assert at(35)=='Unconfirmed'
    assert at(40)=='Bullish breakout'
    assert at(45)=='Returned to range'
    bars.pop(2)
    assert at(45)=='Unavailable'


def test_iv_isolated():
    key=('TEST','2099-01-01')
    assert risk.iv_changes(key,NOW,15,None)['m15'] is None
    assert risk.iv_changes(key,NOW+timedelta(minutes=15),14.5,None)['m15']==-.5
    assert risk.iv_changes(('TEST','2099-02-01'),NOW+timedelta(minutes=15),17,None)['m15'] is None


@pytest.mark.parametrize('status,rank,absorption,iv,worst,alt,action',[
 ('Inside range',40,10,0,-20,[],'TRADE'),('Forming',30,50,None,-20,[],'WAIT'),
 ('Inside range',98,-10,0,-20,[],'NO TRADE'),('Bullish breakout',40,30,0,-20,[],'NO TRADE'),
 ('Bearish breakout',40,30,0,-20,[],'NO TRADE'),('Inside range',40,20,.8,-20,[],'NO TRADE'),
 ('Inside range',40,20,.3,-20,[],'WAIT'),('Inside range',40,50,0,-100,['1'],'CHANGE STRIKE'),
 ('Inside range',40,50,0,-100,[],'NO TRADE'),('Inside range',40,50,None,-10,[],'INSUFFICIENT DATA'),
 ('Inside range',40,50,0,None,[],'INSUFFICIENT DATA'),('Inside range',85,55,0,-20,[],'WAIT')])
def test_recommendations(status,rank,absorption,iv,worst,alt,action):
    info=dict(range=dict(status=status),rank=rank,absorbed=absorption,iv=dict(current=15,m15=iv),
              live=True,config=risk.settings({}))
    c=dict(eligible=True,margin=100,conservative=dict(net=50))
    assert risk.decide(info,c,dict(worst=worst,stop=80,breach=False),alt)['action']==action


def test_theoretical_stress():
    c=dict(legs=[dict(strike=k,quantity=30,transaction_type=t,option_type=kind,iv=15)
                 for k,t,kind in [(49400,'BUY','PE'),(50000,'SELL','PE'),(50600,'BUY','CE'),(50000,'SELL','CE')]],
           conservative=dict(width=600,risk=6000,net=12000,stop=4200,lower=49600,upper=50400))
    m=dict(spot=50000,forward=dict(price=50100),expiry='2027-01-25',dte=33,session=dict(next_trading_date='2026-12-24'))
    t=risk.stress(c,m,650,2)
    assert t['breach'] and len(t['rows'])==5
    assert t['worst']==min(r['mtm'] for r in t['rows'][1:])
    assert t['rows'][1]['expiry']==-6000
    c['legs'][0]['iv']=None
    assert risk.stress(c,m,650,2)['worst'] is None


def test_cached_card_snapshot_and_recalculation(monkeypatch):
    calls=[]
    def history(*args):
        calls.append(True)
        return [dict(date=NOW-timedelta(days=i),open=101,close=100) for i in range(500,0,-1)]
    monkeypatch.setattr(risk,'daily_history',history)
    monkeypatch.setattr(risk,'_history',{})
    monkeypatch.setattr(risk,'_iv',{})
    now=NOW+timedelta(minutes=45)
    bars=[dict(time=(NOW+timedelta(minutes=i*5)).timestamp(),high=103,low=98,close=100) for i in range(9)]
    m=dict(underlying='BANKNIFTY',spot=100,iv=15,expiry='2027-01-25',asof=now.isoformat(),
           quality='LIVE',frames={'5minute':dict(bars=bars)},session=dict(status='MARKET_OPEN',
           regular_session_open=True,open_time='09:15',close_time='15:30',next_trading_date='2026-12-24'))
    book={risk.SPOT:dict(instrument_token=1001,ohlc=dict(open=102,close=100))}
    report=dict(candidates=[{}]*5,alternatives={})
    def run(force=False):
        return risk.assess(m,report,dict(method=4),dict(recalculate=force),None,book,None,now,[])
    info=run()
    assert info['rank']==100 and info['absorbed']==100 and info['points']==1
    assert info['range']['status']=='Inside range' and info['range']['touched']
    assert info['action']=='INSUFFICIENT DATA' and not info['best']
    m['spot']=104
    assert run()['range']['status']=='Unconfirmed' and len(calls)==1
    book[risk.SPOT]['ohlc']['open']=100
    assert run(True)['absorbed'] is None and len(calls)==2


@pytest.mark.parametrize('net,expected',[(200,'BOOK PROFIT'),(-700,'CLOSE BASKET'),(0,'REVIEW RISK')])
def test_active_guidance(monkeypatch,net,expected):
    from banknifty import journal
    def mark(*args):
        return dict(state='OPEN',asof='fresh',exiting=False,incomplete=False,expiry='2027-02-22',
                    loss_trigger=700,net=net,reached=net>=200,action='Hold')
    monkeypatch.setattr(journal,'mark',mark)
    result=risk.active_assessment({}, {},dict(expiry='2027-01-25'),NOW,None,2)
    assert result['action']==expected
