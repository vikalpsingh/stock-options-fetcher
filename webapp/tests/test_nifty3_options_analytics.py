from datetime import datetime,timedelta
from types import SimpleNamespace
import sqlite3
import pytest
from nifty3.options_analytics import price,solve,analytics,combine
from nifty3.market_analytics import IST,midpoint,futures_metrics,iv_history


@pytest.mark.parametrize('kind',['CE','PE'])
def test_solver_and_finite_difference_greeks(kind):
    f,k,t,r,s=25000,25100,30/365,.065,.18
    p=price(f,k,t,r,s,kind)
    assert solve(f,k,t,r,p,kind)==pytest.approx(s)
    a=analytics(f,k,t,r,p-.01,p+.01,kind)
    h=.1
    assert a['forward_delta']==pytest.approx((price(f+h,k,t,r,s,kind)-price(f-h,k,t,r,s,kind))/(2*h),abs=1e-7)
    assert a['gamma']==pytest.approx((price(f+h,k,t,r,s,kind)-2*p+price(f-h,k,t,r,s,kind))/h**2,abs=1e-7)
    assert a['vega_per_pp']==pytest.approx((price(f,k,t,r,s+1e-5,kind)-price(f,k,t,r,s-1e-5,kind))/2e-5/100,rel=1e-6)
    assert a['theta_per_day']==pytest.approx(-(price(f,k,t+1e-6,r,s,kind)-price(f,k,t-1e-6,r,s,kind))/2e-6/365,rel=1e-6)


def test_parity_bounds_and_combined_units():
    from math import exp
    f,k,t,r,s=25000,25100,.1,.065,.18
    assert price(f,k,t,r,s,'CE')-price(f,k,t,r,s,'PE')==pytest.approx(exp(-r*t)*(f-k))
    with pytest.raises(ValueError):solve(f,k,t,r,-1,'CE')
    p=price(f,k,t,r,s,'CE');a=analytics(f,k,t,r,p-.01,p+.01,'CE')
    legs=[dict(expiry='2026-12-29',quantity=130,remaining_quantity=q,side=side,strike=k,option_type='CE',analytics=a) for q,side in [(65,'BUY'),(65,'SELL')]]
    result=combine(legs,f,t,r)
    assert result['forward_delta']==0 and result['worst_loss']==0
    legs.pop()
    assert combine(legs,f,t,r)['forward_delta']==pytest.approx(65*a['forward_delta'])


def test_depth_and_session_opening_range():
    now=datetime(2026,11,27,10,tzinfo=IST)
    quote=dict(timestamp=now,depth={'buy':[dict(price=10,quantity=0)],'sell':[dict(price=11,quantity=5)]})
    with pytest.raises(ValueError):midpoint(quote,now,True)
    quote['depth']['buy'][0]['quantity']=5
    with pytest.raises(ValueError):midpoint(quote,now+timedelta(seconds=16),True)
    assert midpoint(quote,now+timedelta(days=2),False)[3]=='LAST_COMPLETED'
    bars=[dict(date=now.replace(hour=9,minute=15)+timedelta(minutes=5*i),high=25100,low=24900,close=25000,volume=100) for i in range(9)]
    quote.update(last_price=25000,average_price=25001,volume=900)
    assert futures_metrics(quote,bars,now,True)['regime']=='INSIDE_RANGE'
    with pytest.raises(ValueError):futures_metrics(quote,bars[1:],now,True)


def test_history_requires_same_strike_session_and_expiry(tmp_path):
    repo=SimpleNamespace(connect=lambda:sqlite3.connect(tmp_path/'history.db'))
    now=datetime(2026,11,27,10,tzinfo=IST)
    def observation(at,strike,iv):return dict(asof=at.isoformat(),atm_strike=strike,atm_iv=iv)
    assert iv_history(repo,'A','2026-12-29',observation(now,25000,18))['change_15m'] is None
    assert iv_history(repo,'A','2026-12-29',observation(now+timedelta(minutes=15),25000,18.2))['change_15m']==pytest.approx(.2)
    assert iv_history(repo,'A','2026-12-29',observation(now+timedelta(minutes=30),25100,19))['change_15m'] is None
    assert iv_history(repo,'A','2027-01-26',observation(now+timedelta(minutes=15),25000,20))['change_15m'] is None

@pytest.mark.parametrize('kind',['CE','PE'])
@pytest.mark.parametrize('sigma',[.08,.18,.8,2.0])
def test_portable_solver_roundtrip(kind,sigma):
    premium=price(25000,25100,30/365,.06,sigma,kind)
    assert solve(25000,25100,30/365,.06,premium,kind)==pytest.approx(sigma,abs=1e-10)


def test_analytics_loads_without_site_packages():
    import subprocess,sys
    from pathlib import Path
    module=Path(__file__).resolve().parents[1]/'nifty3'/'options_analytics.py'
    code="import runpy; m=runpy.run_path(__import__('sys').argv[1]); p=m['price'](25000,25100,.1,.06,.18,'CE'); assert abs(m['solve'](25000,25100,.1,.06,p,'CE')-.18)<1e-10"
    subprocess.run([sys.executable,'-S','-c',code,str(module)],check=True,capture_output=True)
