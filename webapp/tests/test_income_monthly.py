from datetime import timedelta
from unittest.mock import Mock
import pytest
from test_income_cash import NOW, fixture, funds
from income_cash_repository import Repository
from income_cash_policy import DEFAULTS, cash_state
from income.monthly import research, MASTER, handle
from income.monthly_score import score, correction_points, CORE, MOAT, FUTURE, price_metrics
from income.monthly_pe import evaluate_put, contracts, fund, observation, exposures
from income.monthly_store import ranking, save, latest, expectancy, unit
from income.monthly_ui import render


def facts():
    return {**dict.fromkeys(CORE,1),**MOAT,**FUTURE,**dict(
        market_cap_cr=5000,sales_5y=20,earnings_5y=25,roe_5y=20,roce_5y=21,pledge=0,hard_risk=0,
        thesis=0,adjusted_history=1,lender=0,normalized_eps=100,sustainable_growth=20,
        median_pe=15,peer_pe=12,bear_pe=8,base_pe=12,bull_pe=15,base_growth=16,bull_growth=22,
        debt_equity=.2,cfo_pat=90,operating_cash_flow=100,events_clear=1,events_through=20270228,
        fno_allowed=1,sector_breakdown=0)}


def candidate():
    p=dict(cmp=1000,correction=31,month_pct=5,year_pct=15,return_63=-5,stable=True,support=950,worst20=-9,regime='BULL',sessions=[])
    f=facts()
    return dict(score(f,p),price=p,facts=f,sector='IT',exposure=0,
                sources={k:dict(at=NOW.isoformat(),period='2026-11-01') for k in f})


@pytest.mark.parametrize('drop,expected',[(9.99,0),(10,5),(15,10),(20,15),(25,20),(30,25),(50,25)])
def test_correction(drop,expected):
    assert correction_points(drop)==expected


def test_quality_and_structural_risk():
    p=candidate()['price']
    f=facts()
    assert score(f,p)['score']==100
    assert score(dict(f,correction_reason=3),dict(p,correction=50))['blocked']
    with pytest.raises(ValueError):score(dict(f,adjusted_history=0),p)
    with pytest.raises(ValueError):score({},p)
    f.update(lender=1,roa=2,gnpa_pct=1,nnpa_pct=.4,capital_adequacy_pct=17,credit_cost_pct=1,
             alm_clear=1,funding_stable=1,loan_growth=15,debt_equity=8,cfo_pat=-2)
    assert score(f,p)['strict']
    assert not score(dict(f,gnpa_pct=6),p)['strict']


def test_month_and_observation():
    today=NOW.date().replace(day=1)
    m=fixture()[0]
    chain={i:dict(m,expiry=today+timedelta(days=i)) for i in (24,25,35,64)}
    assert contracts(chain,'INFY',today,1000)==[chain[25],chain[35]]
    p=dict(sessions=['2026-11-'+str(i) for i in range(20,25)])
    assert not observation('HBLENGINE',{},p,NOW.date())
    assert not observation('TDPOWERSYS',dict(activation=20261121),p,NOW.date())
    assert observation('TDPOWERSYS',dict(activation=20261120),p,NOW.date())


def put(name='INFY',approved=True,ceiling=925,depth=100):
    m,q,s,_,_=fixture(name=name)
    q['depth']['buy'][0]['quantity']=depth
    return evaluate_put(m,q,s,candidate(),dict(approved=approved,ceiling=ceiling),NOW,DEFAULTS,
                        lambda *a:(.25,-.15),[])


def test_ownership_and_liquidity():
    for r in (put(approved=False),put(ceiling=None),put(ceiling=880),put(depth=1)):
        assert not r['eligible']
    r=put()
    assert r['eligible'],r['reasons']
    assert float(r['effective_entry'])==895 and float(r['assignment'])==90000
    assert r['sample']==0 and r['expectancy'] is None


def test_simultaneous_cash_and_sector():
    kite=Mock(spec=['basket_order_margins'])
    kite.basket_order_margins.return_value=dict(initial=dict(total=9000),final=dict(total=9000))
    config=dict(DEFAULTS,stock_cap_pct=100,sector_cap_pct=100)
    cash=cash_state(funds(200000),[],[],{},config)
    portfolio=exposures([],{},cash)
    assert len(fund(kite,[put(),put('ITC')],cash,config,portfolio))==1
    assert not fund(kite,[put()],dict(cash,remaining='100'),config,portfolio)
    large=exposures([dict(tradingsymbol='INFY',quantity=500,last_price=1000)],{'INFY':'IT'},cash)
    assert not fund(kite,[put()],cash,DEFAULTS,large)


def test_rotation_and_profile(tmp_path):
    path=tmp_path/'tmp.db'
    before=dict(rows=[dict(symbol='A',score=79,monthly_rank=3)],action='generate',at='2026-11-01')
    save(path,'demo',before)
    rows=ranking([dict(symbol=chr(65+i),score=100-i,blocked=i==1) for i in range(14)],before)
    assert len([r for r in rows if r.get('monthly_rank')])==10
    assert rows[0]['change']==2 and not rows[1].get('monthly_rank')
    save(path,'demo',dict(rows=rows,action='generate',at='2026-12-01'))
    assert latest(path,'demo','2026-11')==before and not latest(path,'other')
    assert expectancy([dict(bucket=[],economic=-10)]*30,[])['expectancy']==-10


def candles():
    return [dict(date=NOW-timedelta(days=i),open=1000-i*.1,close=1000-i*.1,
                 high=1500 if i==160 else 1002-i*.1,low=995-i*.1,volume=1000) for i in range(380,0,-1)]


def test_prices():
    assert price_metrics(candles(),NOW,1000)['correction']==pytest.approx(100/3)


def test_calendar_movement_and_score():
    from income.monthly_score import calendar_returns
    from datetime import datetime, date
    bars=[dict(date=datetime(2025,3,31),close=100),
          dict(date=datetime(2026,2,27),close=120),
          dict(date=datetime(2026,3,2),close=500)]
    p=calendar_returns(bars,date(2026,3,31),110)
    assert p['month_date']=='2026-02-27' and p['month_pct']==pytest.approx(-100/12)
    assert p['year_pct']==pytest.approx(10)
    price=candidate()['price']
    for month,year,points in [(-4,-9,0),(2.5,7.5,2.5),(12,30,5)]:
        r=score(facts(),dict(price,month_pct=month,year_pct=year))
        assert r['parts']['movement']==points and r['parts']['correction']==20
        assert r['score']==95+points
    with pytest.raises(ValueError,match='Missing calendar'):
        score(facts(),dict(price,year_pct=None))


def test_stock_card_movement():
    from income_cash_ui import card
    r=put()
    p=dict(price_date='2026-12-07',month_pct=-3,year_pct=10,correction=24)
    html=card(r,[],investment=dict(price=p,parts=dict(movement=2)))
    for label in ('1 month','1 year','Below 52W high','-3.00%','+10.00%','24.00%','Movement 2.00/5'):
        assert label in html
    assert 'Evaluate Master Watchlist' in card(r,[])


def test_end_to_end_read_only(tmp_path):
    path=tmp_path/'test.db'
    repo=Repository(path)
    repo.watch('demo','INFY',True,925,{'INFY'})
    repo.watch('demo','EXTRA',False,None,{'EXTRA'})
    before=repo.settings('demo')
    assert len(MASTER)==19
    header='symbol,isin,exchange,sector,metric,value,unit,period_end,filing_date,source,fetched_at,confidence,status'
    csv=header+'\n'+'\n'.join(f'INFY,INE009A01021,NSE,IT,{k},{v},{unit(k)},2026-11-01,2026-11-10,Verified research,{NOW.isoformat()},99,VERIFIED' for k,v in facts().items())
    handle(path,'demo','import',dict(kite_profile=['demo'],monthly_verified=['yes'],monthly_input=[csv]),NOW,None)
    m,q,s,_,_=fixture(30)
    kite=Mock(spec=['profile','quote','historical_data','positions','margins','orders','holdings','basket_order_margins'])
    kite.profile.return_value=dict(user_id='mock')
    kite.positions.return_value=dict(net=[])
    kite.margins.return_value=funds()
    kite.holdings.return_value=[]
    kite.orders.return_value=[]
    kite.quote.side_effect=lambda keys:{k:q if k.startswith('NFO:') else s for k in keys}
    kite.historical_data.return_value=candles()
    kite.basket_order_margins.return_value=dict(initial=dict(total=9000),final=dict(total=9000))
    nse=[dict(tradingsymbol=k,exchange='NSE',instrument_type='EQ',instrument_token=1) for k in ('INFY','NIFTY 50')]
    def run(action):
        return research(kite,'demo',path,[m],nse,action,lambda:NOW,lambda *a:(.25,-.15),lambda _:None)
    result=run('generate')
    assert result['top']==['INFY'],result['rows'][0].get('error')
    pe=run('evaluate')
    assert pe['opportunities'],(pe['warnings'],pe['rows'][0].get('choice'))
    assert run('refresh')['opportunities']
    assert kite.historical_data.call_count==2
    assert repo.settings('demo')==before
    page=render(path,'demo',before[1],before[0],NOW)
    assert 'Top 3 Cash Covered' in page and 'PE SELL — ELIGIBLE' in page
    assert 'place_order' not in page
    assert 'PE SELL — ELIGIBLE' not in render(path,'demo',before[1],before[0],NOW+timedelta(minutes=3))
    kite.margins.side_effect=RuntimeError('Unavailable')
    report=run('refresh')
    assert report['warnings'] and not report['opportunities']
    assert 'PE SELL — ELIGIBLE' not in render(path,'demo',before[1],before[0],NOW)



def test_due_once_and_explicit_enablement(tmp_path,monkeypatch):
    from income.monthly import schedule
    path=tmp_path/'demo.db'
    jobs=[]
    class Inline:
        def __init__(self,target,**kwargs):self.target=target
        def start(self):self.target()
    monkeypatch.setattr('income.monthly.threading.Thread',Inline)
    first=NOW.replace(day=1)
    run=lambda p,a:jobs.append((p,a))
    schedule(path,first,run)
    assert not jobs
    handle(path,'demo','schedule',{'kite_profile':['demo'],'monthly_auto':['yes']},first,run)
    schedule(path,NOW,run)
    assert not jobs
    schedule(path,first,run)
    schedule(path,first,run)
    assert jobs==[('demo','generate')]


def test_assignment_can_lose_and_import_is_atomic(tmp_path):
    from income.monthly_store import import_results,performance
    import json
    path=tmp_path/'outcomes.db'
    event=dict(reference='R',symbol='INFY',source='verified ledger',premium=800,fees=50,
        exit_cost=0,slippage=50,cash=90000,drawdown_pct=20,assigned=True,equity_pnl=-2000,
        delta=-.18,dte=28,regime='BEAR',correction=25,closed='2026-11-01',marked='2026-12-01')
    with pytest.raises(ValueError):
        import_results(path,'demo',json.dumps([event,dict(event,reference='R2',marked='2026-12-02')]),NOW)
    assert not performance(path,'demo',NOW)
    import_results(path,'demo',json.dumps([event]),NOW)
    row=performance(path,'demo',NOW)[0]
    assert row['net']==700 and row['economic']==-1300
    assert not performance(path,'other',NOW)


def test_stale_prices_event_and_unresolved_reservations():
    m,q,s,_,_=fixture()
    r=candidate()
    r['facts']['events_through']=20261208
    q['timestamp']=NOW-timedelta(minutes=5)
    checked=evaluate_put(m,q,s,r,dict(approved=True,ceiling=920),NOW,DEFAULTS,lambda *a:(.2,-.18),[])
    assert not checked['eligible']
    assert any('coverage' in x for x in checked['reasons'])
    assert any('Fresh spot' in x for x in checked['reasons'])
    short=dict(tradingsymbol=m['tradingsymbol'],quantity=-100,exchange='NFO')
    order=dict(short,quantity=200,filled_quantity=100,transaction_type='SELL',status='OPEN')
    cash=cash_state(funds(500000),[short],[order],{m['tradingsymbol']:m},DEFAULTS)
    assert float(cash['reserve'])==180000
    assert short['quantity']==-100 and order['status']=='OPEN'

