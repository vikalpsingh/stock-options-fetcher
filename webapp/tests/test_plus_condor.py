"""Synthetic contracts only. No external data or broker writes."""
import pytest
from banknifty.engine import evaluate, margin_check, target_amount
from banknifty.index_spec import PLUS
from banknifty.strategy import configured, validate
from banknifty.condor import annotate, components
from test_banknifty import m, Kite


def market(m, width=200, lot=65, distance=800):
    m.update(chain={},underlying='NIFTY',spot=25750,condor_sessions=19,
             condor_history=dict(windows=[(2,1),(5,6),(2,7),(7,1)],up=5,down=5,joint=25,
                 asof='2026-12-18',start='2024-12-18',end='2026-12-17',horizon=20,percentile=80))
    for kind,sign,prices in [('PE',-1,(87.45,114.4)),('CE',1,(138.35,191.1))]:
        for i,px in enumerate(prices):
            k=m['spot']+sign*(distance+(0 if i else width))
            s=f'fixture{k}{kind}'
            m['chain'][s]=dict(underlying='NIFTY',tradingsymbol=s,instrument_type=kind,
                instrument_token=len(m['chain'])+1,strike=k,expiry=m['expiry'],lot_size=lot,
                tick_size=.05,bid=px if i else px-.05,ask=px+.05 if i else px,
                age=1,iv=16,ask_qty=500,bid_qty=500,delta=sign*(.15 if i else .09),
                gamma=.001,theta_per_day=-2,vega_per_pp=4)
    return m


def policy(lots=1, **risk):
    return dict(lots=lots,basis='EARLY_EXIT_REALIZED_NET_PROFIT',value=6000,
                positional=True,configured=True,risk={'optimizer':'BALANCED',**risk})


def test_screenshot(m):
    market(m)
    c=evaluate(m,list(m['chain']),policy())
    annotate(c,m,m['condor_history'])
    margin_check(Kite(),m,c)
    sides=c['budget']['sides']
    for key,number in dict(credit=5180.50,slippage=26,costs=526,profit=4654.50,loss=8345.50).items():
        assert c[key]==pytest.approx(number)
    assert c['loss']-c['costs']==pytest.approx(7819.50)
    assert c['entry_outlay']==pytest.approx((87.45+138.35)*65+526)
    for k,amount in [('PE',11248.25),('CE',9571.25)]:
        wing=sides[k]
        assert wing['loss']-wing['fees']-wing['slippage']==pytest.approx(amount)
        assert wing['limit']==10000
    assert sides['PE']['excess']>0 and not c['eligible']
    assert any('TARGET NOT FEASIBLE' in b for b in c['blocks'])
    h=c['condor']['history']
    assert (h['put_touch'],h['call_touch'],h['touch'])==(50,50,75)
    assert 0<=sum(components(c,'BALANCED').values())<=100
    assert target_amount(dict(basis='PERCENT_GROSS_CREDIT_CAPTURED',value=50),5180.5,None,526)==2064.25


@pytest.mark.parametrize('distance',range(3,9))
@pytest.mark.parametrize('width',PLUS.gaps)
def test_listed_wings(m,width,distance):
    market(m,width,lot=40,distance=50*int((25750*distance/100+49)//50))
    rows,_=configured(m,policy(otm=distance,gap=width),'BOTH',True)
    c=rows['BOTH'][0]
    assert all(l['quantity']==40 for l in c['legs'])
    assert all(w['width']==width and w['otm']>=distance-1e-8 for w in c['budget']['sides'].values())


@pytest.mark.parametrize('lots',[1,2,3,4])
def test_auto_and_missing_greeks(m,lots):
    market(m,width=300,distance=1500)
    for row in m['chain'].values():
        del row['gamma']
    c=configured(m,policy(lots,width_mode='AUTO',selection='PERCENTILE'),'BOTH',True)[0]['BOTH'][0]
    assert c['credit']==pytest.approx(5180.5*lots)
    assert c['costs']==pytest.approx(526*lots)
    assert 'gamma' not in c['condor']['greeks']
    assert all(l['quantity']==65*lots for l in c['legs'])
    assert not configured(m,policy(gap=200),'BOTH',True)[0]['BOTH']


def test_defaults_and_bad_inputs():
    cfg=validate({'optimizer':'BALANCED'},PLUS)
    assert (cfg['gap'],cfg['otm'],cfg['basket'],cfg['per_lot'])==(200,4,25000,10000)
    for change in [dict(pe_gap=600),dict(high_min=.5),dict(capture=0),dict(width_mode='bad')]:
        with pytest.raises(ValueError):
            validate(dict(cfg,**change),PLUS)


def test_unlisted_hedge_and_direction(m):
    market(m)
    m['regime']='STRONG_BULL'
    rows=configured(m,policy(otm=3),'BOTH',True)[0]['BOTH']
    assert rows and any('direction unconfirmed' in b for b in rows[0]['blocks'])
    del m['chain'][rows[0]['symbols'][0]]
    assert not configured(m,policy(otm=3),'BOTH',True)[0]['BOTH']


def test_unequal_widths_and_portfolio(m):
    market(m,distance=1500)
    hedge=next(iter(m['chain'].values()))
    hedge['strike']-=100
    m['remaining']=3000
    c=configured(m,policy(pe_gap=300),'BOTH',True)[0]['BOTH'][0]
    assert c['loss']==pytest.approx(300*65-c['profit'])
    assert c['budget']['basket_limit']==3000
    assert not margin_check(Kite(),m,c)['eligible']


def test_saved_plus_preferences(tmp_path):
    from banknifty.strategy import preferences
    from banknifty.journal import Journal
    repo=Journal(tmp_path/'temp.db','fixture',PLUS)
    selected=policy(4,optimizer='CONSERVATIVE',width_mode='AUTO')
    preferences(repo,dict(selected,revision=0,side='BOTH',expiry='2027-01-25',holding='INTRADAY'))
    saved=preferences(repo)['settings']
    assert saved['lots']==4 and saved['condor'] and saved['holding']=='INTRADAY'
    assert saved['risk']['width_mode']=='AUTO'
    assert not repo.records()


def test_unavailable_history_and_delta_band(m):
    market(m,distance=1500)
    del m['condor_history']
    assert not configured(m,policy(selection='PERCENTILE'),'BOTH',True)[0]['BOTH']
    assert configured(m,policy(selection='DELTA'),'BOTH',True)[0]['BOTH']
    assert not configured(m,policy(selection='DELTA',optimizer='HIGHER_CREDIT'),'BOTH',True)[0]['BOTH']


def test_exit_cutoffs():
    from banknifty.strategy import exit_limits
    candidate=dict(underlying='NIFTY',policy=policy(exit_minutes=45,exit_days=10))
    assert exit_limits(candidate)==(45,10)
    with pytest.raises(ValueError):
        validate(dict(optimizer='BALANCED',exit_days=1),PLUS)
    assert exit_limits(dict(candidate,underlying='BANKNIFTY'))==(20,7)
