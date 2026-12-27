from datetime import timedelta
import json
import pytest

from banknifty.bank_evidence import breadth, mood, weights
from banknifty.index_spec import PLUS
from banknifty.risk_decision import decide
from banknifty.ui import render
from test_banknifty import NOW, Feed, dispatch, income_v2_config, m


def evidence(direction='BULL'):
    frames = {k:dict(bias=direction) for k in ('60minute','15minute','5minute')}
    bull = direction=='BULL'
    d = dict(market_regime='STRONG '+direction, plus_di=30 if bull else 10, minus_di=10 if bull else 30,
             pe_status='ALLOW' if bull else 'BLOCK',ce_status='BLOCK' if bull else 'ALLOW',
             adx14=30,er10=.7,realized=14,return_5d=.03)
    return (dict(frames=frames,daily=d,volatility='STABLE',levels={'Previous day':[98,102],'Opening 15m':[99,101]}),
            dict(up=70 if bull else 30,down=30 if bull else 70),
            dict(spot=100,iv=16,regime='STRONG_'+direction,quality='LIVE',
                 future=101 if bull else 99,futures_metrics=dict(vwap=100)))


@pytest.mark.parametrize('direction,side,other',[('BULL','PE','ce'),('BEAR','CE','pe')])
def test_direction_is_not_execution(direction,side,other):
    t,b,mkt = evidence(direction)
    d = decide(t,b,mkt)
    assert d['primary']=='SELL_'+side+'_SPREAD' and d[other]=='DIRECTIONALLY_UNFAVOURABLE'
    assert decide(t,b,dict(mkt,quality='HISTORICAL',future=None))['primary']==d['primary']
    assert decide(t,b,dict(mkt,quality='STALE'))['primary']=='NO_TRADE'
    assert decide(t,b,dict(mkt,iv=None))['primary']=='NO_TRADE'
    assert decide(t,b,dict(mkt,regime='UNSTABLE'))['primary']=='NO_TRADE'
    assert decide(t,{},mkt)['primary']=='NO_TRADE'
    t['frames']['5minute']['bias']='MIXED'
    assert decide(t,b,mkt)['primary']=='NO_TRADE'


def test_range_waits_for_economics_and_volatility():
    t,b,mkt = evidence('MIXED')
    t['daily'].update(market_regime='SIDEWAYS',adx14=13,er10=.2,pe_status='ALLOW')
    b.update(up=50,down=50)
    mkt['regime']='SIDEWAYS'
    assert decide(t,b,mkt)['primary']=='NO_TRADE'
    assert decide(t,b,mkt,True)['primary']=='SELL_IRON_CONDOR'
    t['volatility']='EXPANDING'
    assert decide(t,b,mkt,True)['primary']=='NO_TRADE'


def test_weight_integrity_coverage_and_mood():
    t,_,market = evidence()
    session = dict(last_trading_date='2026-12-17',regular_session_open=True)
    rows = {s:dict(weight=w,sector='Private' if s=='A' else 'PSU') for s,w in zip('ABCDE',[40,15,15,15,15])}
    source = dict(index='NIFTY BANK',source='test',verified=True,asof='2026-12-17',constituents=rows)
    assert weights(source,session)==rows
    for bad in (None,dict(source,index='NIFTY 50'),dict(source,asof='2026-12-16'),dict(source,verified=False),
                dict(source,constituents=dict(rows,A=dict(weight=12,sector='PSU')))):
        assert weights(bad,session)=={}
    q = {'NSE:'+s:dict(timestamp=NOW,last_price=99 if s=='A' else 101,ohlc=dict(close=100),
                       average_price=100,volume=55) for s in rows}
    b = breadth(rows,q,dict.fromkeys(rows,100),session,NOW)
    assert b['up']==b['above']==b['vwap']==60 and b['down']==40
    assert b['sectors']['Private']==pytest.approx(-.4)
    score = mood(t,b,market)
    assert 0<=score['value']<=100 and score['coverage']==90
    assert mood(dict(daily={}),{},{})['value'] is None
    assert 'error' in breadth(rows,q,{},session,NOW+timedelta(seconds=16))


def test_risk_snapshot(tmp_path,m,monkeypatch):
    monkeypatch.delenv('BANKNIFTY_WEIGHTS_FILE',raising=False)
    feed = Feed(m)
    path = tmp_path/'mock.db'
    config = income_v2_config({})
    config['max_total_nifty_defined_loss_inr']=42000
    def read(**body):
        return dispatch(path,'demo','market-risk',body,feed,feed.master,config,lambda k,f,t:f(),lambda:NOW)
    data = read()
    json.dumps(data,allow_nan=False)
    assert data['market']['spot']==50000 and data['market']['iv']>0
    assert data['account']['cap']==42000 and data['account']['hard']==10000
    assert data['account']['remaining'] is None
    assert data['decision']['primary']=='NO_TRADE'
    assert 'error' in data['breadth']
    assert all(k in data['trend']['daily'] for k in ('er5','er10','adx14','ema50','ema200','atr14','rsi'))
    assert len(data['trend']['frames'])==4
    assert 'BANKNIFTY Trend' in data['chart'] and '1 year' in data['chart']
    from monthly_risk_control import MonthlyRiskRepository
    repo = MonthlyRiskRepository(path)
    repo.ensure_schema()
    repo.upsert_snapshot('demo',NOW.date())
    with repo.connect() as conn:
        conn.execute("UPDATE monthly_risk_ledger SET data_status='KITE_PNL_IMPORT|OPEN',booked_pnl=-50,remaining_loss_budget=8000")
    account = read()['account']
    assert account['month']['booked_pnl']==-50 and account['permitted']=={'pe':8000,'ce':8000}
    assert account['requested']['pe']==15000
    tab=b'<button id="bankMarketTab"'
    assert tab in render([], 'demo') and tab not in render([], 'demo',PLUS)


def test_closed_session_and_stale_atm(tmp_path,m,monkeypatch):
    monkeypatch.delenv('BANKNIFTY_WEIGHTS_FILE',raising=False)
    feed = Feed(m)
    def read(now):
        return dispatch(tmp_path/'offline.db','demo','market-risk',{},feed,feed.master,
                        income_v2_config({}),lambda k,f,t:f(),lambda:now)
    closed = read(NOW+timedelta(days=1))
    assert closed['market']['quality']=='HISTORICAL'
    assert 'MARKET_CLOSED' in closed['market']['execution']
    assert closed['trend']['daily']['date']==NOW.date().isoformat()
    stale = read(NOW+timedelta(seconds=25))
    assert stale['market']['quality']=='STALE' and stale['market']['iv'] is None
    assert stale['market']['execution'].startswith('BLOCKED')
    assert stale['decision']['primary']=='NO_TRADE'
