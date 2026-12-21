"""Offline synthetic account. No runtime app import, credentials or network."""
from datetime import datetime,timedelta
from math import sin
from pathlib import Path

import pytest

from ce_income import (coverage, obligations, distribution, rank, sessions, position_state,
                       protect_equity_sale)
from ce_income_service import Portfolio, preferences, verification, paper_review, confirm_paper
from ce_income_ui import page, options
from income_cash_policy import IST
from kite_broker_adapter import KiteBrokerAdapter

NOW = datetime(2026,11,30,11,tzinfo=IST)
EXP = "2026-12-29"
H = dict(exchange="NSE",tradingsymbol="INFY",quantity=500,opening_quantity=500,discrepancy=False,
         collateral_quantity=0,used_quantity=0,last_price=1000)
EQ = dict(exchange="NSE",tradingsymbol="INFY",instrument_type="EQ",instrument_token=9)
CE = dict(exchange="NFO",tradingsymbol="INFY1120CE",name="INFY",instrument_type="CE",
          instrument_token=21,strike=1120,lot_size=100,tick_size=.05,expiry=EXP)
PE = dict(CE,tradingsymbol="INFY880PE",instrument_type="PE",instrument_token=22,strike=880)
FLAGS = dict(adjusted=True,settlement=True,corporate_clear=True,events_clear=True,events_through=EXP)
MODELS = (lambda *a:.35,lambda *a:dict(delta=.19 if a[-1]=="CE" else -.19),lambda c:55)


def facts(m):
    return dict(FLAGS,source="synthetic",timestamp=NOW,contract=m["tradingsymbol"],delta=-.19,
                support=920,stabilization_confirmed=True,breakdown=False,ownership_quality_verified=True,
                valuation_verified=True,fundamentals_healthy=True,fno_allowed=True,sector="IT",
                fundamentals_asof="2026-11-15",financial_type="INDUSTRIAL",growth_pct=10,profit=100,
                operating_cash_flow=90,debt_equity=.2,events_checked_at=NOW)


class Mock:
    def __init__(self):
        self.net,self.book,self.requests = [],[],[]
        self.h = dict(H)
        self.cash = 1_000_000
        self.age = 0
        self.uid = "mock"
    def profile(self): return dict(user_id=self.uid)
    def holdings(self): return [self.h]
    def positions(self): return dict(net=self.net)
    def orders(self): return self.book
    def instruments(self,ex): return [CE,PE] if ex=="NFO" else [EQ]
    def margins(self):
        return dict(equity=dict(enabled=True,net=self.cash,
            available=dict(cash=self.cash,opening_balance=self.cash,live_balance=self.cash),
            utilised=dict(holding_sales=0,option_premium=0)))
    def quote(self,keys):
        self.requests.append(keys)
        return {m["exchange"]+":"+m["tradingsymbol"]:dict(timestamp=NOW-timedelta(seconds=self.age),
            last_price=1000,instrument_token=m["instrument_token"],oi=20000,volume=3000,
            depth=dict(buy=[dict(price=20,quantity=400)],sell=[dict(price=20.1,quantity=400)]))
            for m in (EQ,CE,PE) if m["exchange"]+":"+m["tradingsymbol"] in keys}
    def historical_data(self,token,start,end,interval):
        return [dict(date=NOW.date()-timedelta(days=i),close=995+5*sin(i),high=1008,low=980,volume=10000)
                for i in range(701,2,-1) if (NOW.date()-timedelta(days=i)).weekday()<5]
    def basket_order_margins(self,orders): return dict(initial=dict(total=30000))


def portfolio(kite,path,profile="Shanti"):
    return Portfolio(kite,profile,path,Mock.instruments,NOW,options({}),MODELS,lambda k,f,t:f())


def approve(p):
    p.prefs = preferences(p.repo,p.scope,("INFY","INCOME",True,0))
    p.repo.watch(p.profile,"INFY",True,900,{"INFY"})
    p.watch = p.repo.settings(p.profile)[1]


def test_portfolio_math():
    other = dict(CE,tradingsymbol="INFYJAN1120CE",expiry="2027-01-27")
    positions = [dict(m,quantity=-40) for m in (CE,other)]
    book = [dict(CE,quantity=100,filled_quantity=40,status="OPEN",transaction_type="SELL"),
            dict(EQ,quantity=60,filled_quantity=0,status="OPEN",transaction_type="SELL")]
    exp = obligations({m["tradingsymbol"]:m for m in (CE,other)},positions,book)
    c = coverage(dict(H,collateral_quantity=50,restricted_quantity=10,used_quantity=60),exp,100)
    assert (c["free"],c["available"],c["allowed"])==(180,1,0)
    assert coverage(dict(H,opening_quantity=99,t1_quantity=401),obligations({},[],[]),100)["available"]==0
    assert coverage(dict(H,quantity=440,used_quantity=60),exp,100)["free"]==240
    assert coverage(dict(H,quantity=200),exp,100)["breach"] is False
    assert coverage(dict(H,quantity=199),exp,100)["breach"]


def test_policy_and_calendar():
    assert len(verification({},NOW.date(),EXP))==4
    for days in (-2,0,7):
        assert verification(dict(FLAGS,earnings=str(NOW.date()+timedelta(days=days))),NOW.date(),EXP)
    assert verification(dict(FLAGS,corporate_clear=False),NOW.date(),EXP)
    assert sessions(NOW,NOW.date()+timedelta(days=7))==5
    bars = [dict(close=100,high=130,low=80)]*501
    d = distribution(bars,20,1.2,"CE")
    assert (d["samples"],d["otm"],d["touch"])==(25,1,1)
    assert rank(1,1,1,1.5,0,1.5,1)==(100,"HIGH PRIORITY")
    assert position_state(False,2,10,3,.1,5,"CE")=="CLOSE CE"
    assert position_state(False,4,10,3,.1,5,"PE")=="DELIVERY REVIEW"
    assert position_state(False,8,10,6,.4,5,"CE")=="REVIEW ROLL"


def test_scope_stale_and_cash(tmp_path):
    k = Mock()
    path = tmp_path/"db"
    p = portfolio(k,path)
    approve(p)
    assert not portfolio(k,path,"Other").prefs
    k.uid = "second"
    assert not portfolio(k,path).prefs
    k.uid = "mock"
    assert p.scan("CE")[0][0]["action"]=="BLOCKED"
    k.age = 90
    assert not p.scan("CE",evidence=facts)[0]
    k.age = 0
    k.cash = 80000
    assert portfolio(k,path).scan("PE",evidence=facts)[0][0]["action"]=="BLOCKED"
    k.net = [dict(PE,quantity=-100,average_price=12)]
    assert portfolio(k,path).cash["reserve"]=="88000"


@pytest.mark.parametrize("m",[CE,PE])
def test_paper_lifecycle(tmp_path,m):
    k = Mock()
    path = tmp_path/"paper.db"
    p = portfolio(k,path)
    approve(p)
    side = m["instrument_type"]
    best = p.scan(side,evidence=facts)[0][0]
    assert not best["reasons"] and best["score"]>=75
    selected = best["contract"]
    r = portfolio(k,path).scan(side,selected,facts)[0][0]
    assert k.requests[-1]==["NFO:"+selected] and r["margin"]==30000
    adapter = KiteBrokerAdapter(paper_trading=True)
    token = paper_review(p,r)
    def confirm(ack):
        return confirm_paper(p.repo,p.scope,token,ack,lambda:portfolio(k,path),facts,adapter)
    with pytest.raises(PermissionError):
        confirm(False)
    sent = confirm(True)
    order = adapter.call_log[0]["payload"]
    account = "paper:"+p.account
    with pytest.raises(PermissionError):
        confirm(True)
    with pytest.raises(PermissionError):
        p.repo.reserve_submission(account,{},dict(symbol=selected,quantity=100))
    assert not p.repo.reconcile_pending(account,[],[])
    assert sent["status"]=="OPEN" and not p.monitor()
    k.book = [dict(order,order_id=sent["order_id"],filled_quantity=40,status="OPEN")]
    assert not p.repo.reconcile_pending(account,k.book,[])
    k.net = [dict(order,quantity=-40,average_price=20)]
    partial = portfolio(k,path)
    if side=="CE":
        assert partial.cover("INFY",100)["reserved"]==100
    else:
        assert float(partial.cash["reserve"])==88000
    k.net[0]["quantity"]=-100
    k.book[0].update(filled_quantity=100,status="COMPLETE")
    assert p.repo.reconcile_pending(account,k.book,k.net)
    row = portfolio(k,path).monitor()[0]
    assert row["quantity"]==100 and row["unrealized"]==pytest.approx(-10)
    if side=="CE":
        k.h.update(quantity=50)
        assert portfolio(k,path).monitor()[0]["status"]=="COVERAGE BREACH"
        with pytest.raises(PermissionError):
            protect_equity_sale(k,dict(EQ,product="CNC",transaction_type="SELL",quantity=10))
    exit_order = dict(order,transaction_type="BUY",price=row["market"]["ask"])
    exit_key = p.repo.review(p.scope,exit_order)
    close = adapter.place_order(p.repo.claim(p.scope,exit_key))
    k.book.append(dict(exit_order,order_id=close["order_id"],status="OPEN",filled_quantity=0))
    assert portfolio(k,path).monitor()[0]["closing"]
    k.book[-1].update(status="COMPLETE",filled_quantity=100)
    k.net = []
    assert not portfolio(k,path).monitor()


def render_mock(path,form):
    k = Mock()
    return page("Shanti",[("ce-income","OPT-NCOME")],form,False,path,lambda profile:(k,{}),
                Mock.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch()).decode()


def test_render_and_routes(tmp_path):
    body = render_mock(tmp_path/"test.db",{"scan":["1"]})
    assert "Rejected candidates" in body and "Adjusted history unverified" in body
    assert "Live entries disabled" not in body and "Request blocked" not in body
    source = Path("app.py").read_text(encoding="utf-8-sig")
    for path in ("/ce-income","/income","/income-growth","/execute","/positions","/orders","/trade"):
        assert f'"{path}"' in source
    assert "place: '/'" in source



def test_roll_quote_no_release(tmp_path):
    later = dict(CE,tradingsymbol="INFY1140CE",instrument_token=31,strike=1140,expiry="2026-12-31")
    class Feed(Mock):
        def instruments(self,ex):
            return [CE,later] if ex=="NFO" else [EQ]
        def quote(self,keys):
            quotes = super().quote(keys)
            if "NFO:INFY1140CE" in keys:
                quotes["NFO:INFY1140CE"] = dict(quotes["NFO:INFY1120CE"],instrument_token=31)
            return quotes
    k = Feed()
    k.net = [dict(CE,quantity=-100,average_price=25)]
    p = Portfolio(k,"Shanti",tmp_path/"test.db",Feed.instruments,NOW,options({}),MODELS,lambda k,f,t:f())
    row = p.monitor()[0]
    roll = p.roll_estimate(row,later["tradingsymbol"])
    assert roll["difference"]==pytest.approx(-10)
    assert p.cover("INFY",100)["reserved"]==100
    with pytest.raises(PermissionError):
        p.roll_estimate(dict(row,closing=True),later["tradingsymbol"])


def test_revalidation_and_timeout(tmp_path,monkeypatch):
    k = Mock()
    path = tmp_path/"paper.db"
    p = portfolio(k,path)
    approve(p)
    r = p.scan("CE",CE["tradingsymbol"],facts)[0][0]
    adapter = KiteBrokerAdapter(paper_trading=True)
    def submit(key):
        return confirm_paper(p.repo,p.scope,key,True,lambda:portfolio(k,path),facts,adapter)
    key = paper_review(p,r)
    k.h["quantity"]=10
    with pytest.raises(PermissionError):
        submit(key)
    assert not adapter.call_log
    k.h["quantity"]=500
    def timeout(order):
        raise TimeoutError()
    monkeypatch.setattr(adapter,"place_order",timeout)
    with pytest.raises(TimeoutError):
        submit(paper_review(p,r))
    assert not p.repo.reconcile_pending("paper:"+p.account,[],[])
    with pytest.raises(PermissionError):
        submit(paper_review(p,r))


def test_working_orders_and_rejections():
    book = [dict(CE,quantity=100,filled_quantity=0,status=status,transaction_type="SELL")
            for status in ("CANCELLED","REJECTED","OPEN")]
    k = Mock()
    k.book = book
    sale = dict(EQ,transaction_type="SELL",product="CNC",quantity=400)
    protect_equity_sale(k,sale)
    with pytest.raises(PermissionError):
        protect_equity_sale(k,dict(sale,quantity=401))
    assert position_state(False,10,10,3,.1,8,"CE")=="BOOK PROFIT"
    assert position_state(False,10,10,None,None,None,"PE")=="DATA STALE"


def growth_ranker():
    source = Path("app.py").read_text(encoding="utf-8-sig")
    from typing import Any
    ns = dict(Any=Any,MAX_TOP3_CE_SELL_LOTS=1,DEFAULT_OPTION_SELL_MARKUP_PERCENT=20,
              fmt_number=lambda x,d:round(x,d))
    for start,end in (("DEFAULT_CE_SELL_SETTINGS = {","def load_ce_sell_settings("),
                      ("def classify_ce_iv_metrics(","def classify_ce_iv_percentile("),
                      ("def ce_macro_beta_buffer(","def build_live_ce_sell_rankings(")):
        exec(source[source.index(start):source.index(end)],ns)
    return ns["rank_ce_sell_candidates"]


def test_listed_monthlies_and_selection(tmp_path):
    from ce_income_service import monthly_expiries
    from datetime import date
    rows = [CE,CE,dict(CE,expiry="2026-12-08"),dict(CE,expiry="2027-01-25"),
            dict(CE,expiry="2026-10-27"),dict(CE,name="NIFTY",expiry="2026-12-31"),
            dict(CE,expiry="bad")]
    dates,preferred = monthly_expiries(rows,[EQ],NOW.date(),"CE")
    assert dates==[date(2026,12,29),date(2027,1,25)] and preferred==dates[0]
    html = render_mock(tmp_path/"test.db",{"expiry":["2026-12-08"],"scan":["1"]})
    assert "No substitute" in html and "INFY1120CE" not in html


def test_three_distinct_growth_ideas_on_open(tmp_path):
    symbols = ["AAA","BBB","CCC","DDD"]
    eq = [dict(EQ,tradingsymbol=s,instrument_token=i+100) for i,s in enumerate(symbols)]
    calls = [dict(CE,name=s,tradingsymbol=s+str(strike)+"CE",strike=strike,
                  instrument_token=i+strike) for i,s in enumerate(symbols) for strike in (1120,1140)]
    class Feed(Mock):
        def holdings(self):
            return [dict(H,tradingsymbol=s,average_price=800) for s in symbols]
        def instruments(self,exchange):
            return calls if exchange=="NFO" else eq
        def quote(self,keys):
            quotes=super().quote(["NSE:INFY","NFO:INFY1120CE"])
            return {m["exchange"]+":"+m["tradingsymbol"]:
                    dict(quotes["NSE:INFY" if m["exchange"]=="NSE" else "NFO:INFY1120CE"],
                         instrument_token=m["instrument_token"]) for m in eq+calls}
    k=Feed()
    path=tmp_path/"test.db"
    html=page("Shanti",[],{},False,path,lambda profile:(k,{}),Feed.instruments,
              *MODELS,lambda:NOW,lambda key,fetch,ttl:fetch(),ranker=growth_ranker(),settings=dict).decode()
    assert 'value="" selected>Auto - 29 Dec 2026 (29 DTE)' in html
    assert "Max lots: 1" in html
    assert 'Top 3 CE SELL ideas' in html and 'Request blocked' not in html
    assert html.count('<div><article class="growth-idea">')==3
    for card in html.split('<article class="growth-idea">')[1:]:
        content=card.split("</article>")[0]
        assert all(x in content for x in ("CMP","% OTM","Est. POP","Daily","Weekly","Monthly"))
        assert "Est. POP Unavailable" not in content
    assert all(s in html.split('Rejected candidates')[0] for s in symbols[:3])
    assert "Research only" in html and 'name="review"' not in html


def test_ops_income_cash_and_scope(tmp_path):
    from decimal import Decimal
    k=Mock()
    k.cash=100000
    k.h=dict(H,tradingsymbol="LIQUIDCASE",quantity=100,opening_quantity=100,
             collateral_quantity=10,used_quantity=5,last_price=105.25)
    k.book=[dict(exchange="NSE",tradingsymbol="LIQUIDCASE",quantity=10,filled_quantity=5,
                 transaction_type="SELL",status="OPEN")]
    path=tmp_path/"planning.db"
    p=portfolio(k,path)
    amounts=dict(Vikalp="12000.25",Shanti="25000",Monika="40000")
    manual=p.repo.ops_cash(p.scope,amounts)
    budget=p.planning_cash(manual)
    assert budget["units"]==80 and budget["liquid"]==8420
    assert budget["total"]==Decimal("185420.25")
    assert budget["available"]==Decimal("185420.25")
    assert p.cash["remaining"]=="50000"
    assert not p.holdings and not p.scan("CE")[0]
    approve(p)
    # An approved acquisition can be researched without shares. Manual money cannot fund it.
    puts,_=p.scan("PE",evidence=facts)
    assert puts and puts[0]["action"]=="BLOCKED"
    html=page("Shanti",[],dict(side=["PE"],scan=["1"]),False,path,lambda profile:(k,{}),
              Mock.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch()).decode()
    assert "Fits plan" in html and "38,500.00" in html and "Review Order" not in html
    k.cash=1_000_000
    again=portfolio(k,path)
    assert not again.scan("PE",evidence=facts)[0][0]["reasons"]
    assert again.repo.ops_cash(again.scope)==manual
    again.filters["watch"]=False
    assert not again.scan("PE",evidence=facts)[0]
    for bad in ("-1","1e3","NaN","1.001",""):
        with pytest.raises(ValueError):
            p.repo.ops_cash(p.scope,dict(amounts,Shanti=bad))
    assert p.repo.ops_cash(p.scope)==manual
    assert sum(p.repo.ops_cash(portfolio(k,path,"Other").scope).values())==0
    k.uid="other_kite"
    assert sum(p.repo.ops_cash(portfolio(k,path).scope).values())==0


def test_ops_income_cash_form(tmp_path):
    k=Mock()
    path=tmp_path/"planning.db"
    def render(form,post=False):
        return page("Shanti",[],{name:[v] for name,v in form.items()},post,path,lambda profile:(k,{}),
                    Mock.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch()).decode()
    p=portfolio(k,path)
    payload=dict(side="PE",scope=p.scope,save_cash="yes",cash_Vikalp="10",cash_Shanti="20",cash_Monika="30.50")
    html=render(payload,True)
    assert "OPT-NCOME" in html and "Cash amounts saved" in html
    assert "1,000,060.50" in html and "Available after delivery" in html
    assert 'name="cash_Monika" value="30.50"' in render(dict(side="PE"))
    assert "Previous amounts retained" in render(dict(payload,cash_Shanti="-10"),True)
    assert "Request blocked" in render(dict(payload,scope="Other"),True)
    assert all(keys==['NSE:INFY'] for keys in k.requests)  # Ownership CMP only.
    k.h=dict(H,tradingsymbol="LIQUIDCASE",last_price=0)
    assert portfolio(k,path).planning_cash(p.repo.ops_cash(p.scope))["total"] is None

def test_remaining_capacity_on_idea_cards(tmp_path):
    path=tmp_path/"ideas.db"
    k=Mock()
    p=portfolio(k,path)
    approve(p)
    p.filters.update(lots=4,coverage=100)
    assert p.scan("CE",evidence=facts)[0][0]["max_lots"]==4
    k.net=[dict(CE,quantity=-140)]
    k.book=[dict(CE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40)]
    p=portfolio(k,path)
    p.filters.update(lots=4,coverage=100)
    assert p.scan("CE",evidence=facts)[0][0]["max_lots"]==3
    def render():
        return page("Shanti",[],dict(side=["PE"]),False,path,lambda profile:(k,{}),
                    Mock.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch()).decode()
    html=render()
    assert "Est. POP " in html and "Est. POP Unavailable" not in html
    assert all(label in html for label in ("Daily ","Weekly ","Monthly "))
    assert "Top 3 PE SELL ideas" in html and "Max lots: 1" in html
    assert "Research only" in html and "Review Order" not in html
    k.book.append(dict(PE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40))
    assert "Max lots: 1" not in render()

def test_put_break_even_and_stock_moves(tmp_path):
    from ce_income_service import short_pop, stock_trend
    bars=[{"close":800}]*16+[{"close":1250}]*4+[{"close":1000}]
    assert stock_trend(1000,bars)==pytest.approx(dict(Daily=0,Weekly=-20,Monthly=25))
    market=dict(cmp=1000,strike=980,dte=30,iv=.25)
    assert 0<short_pop(market,10,"PE")<short_pop(market,20,"PE")<1
    assert short_pop(market,None,"PE") is None
    k=Mock()
    k.net=[dict(PE,quantity=-40,average_price=10)]
    k.book=[dict(PE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40,price=20)]
    p=portfolio(k,tmp_path/"trend.db")
    rows=list(p.put_obligations())
    p.option_snapshots(rows)
    assert rows[0]["cmp"]==1000 and rows[0]["otm"]==pytest.approx(12)
    assert rows[0]["pop"]<rows[1]["pop"]
    k.age=100
    stale=list(p.put_obligations())
    p.option_snapshots(stale)
    assert "cmp" not in stale[0] and stale[0]["required"]==35200

def test_call_position_and_pending_trends(tmp_path):
    from ce_income_ui import ce_positions
    from ce_income_service import short_pop
    k=Mock()
    k.net=[dict(CE,quantity=-40,average_price=10)]
    k.book=[dict(CE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40,price=20)]
    p=portfolio(k,tmp_path/"calls.db")
    rows=p.call_rows()[0]["contracts"]
    p.option_snapshots(rows)
    assert rows[0]["cmp"]==1000 and rows[0]["otm"]==pytest.approx(12)
    assert 0.5<rows[0]["pop"]<rows[1]["pop"]<1
    assert short_pop(dict(cmp=1000,strike=990,dte=30,iv=.25),10,"CE")<.5
    html=ce_positions(p)
    for label in ("<td>1,000.00</td>","<td>12.00%</td>"):
        assert html.count(label)==2
    k.age=100
    stale=ce_positions(p)
    assert stale.count("<td>—</td>")==12 and "60 shares" in stale


def test_pe_table_compact_contract_rows():
    from ce_income_ui import pe_table
    row=dict(code="BSE27JAN3950PE",state="Open",expiry="2027-01-25",qty=200,
             strike=3950,required=790000)
    html=pe_table([row,dict(row,state="Pending",cmp=4000,otm=1.25,pop=.71,
                            trend=dict(Daily=0,Weekly=-2,Monthly=3))])
    assert html.count('<th scope="col">')==13 and html.count('<th scope="row">BSE27JAN3950PE')==2
    assert "<td>200</td><td>3,950.00</td><td>790,000.00</td>" in html
    assert html.count("<td>—</td>")==6 and "Unavailable%" not in html
    assert all(f"<td>{v}</td>" in html for v in ("Pending","4,000.00","1.25%","71.0%","+0.00%","-2.00%","+3.00%"))
    assert "No listed" in pe_table([])


def test_combined_investing_coverage(tmp_path):
    from ce_income_service import investing_shares
    from ce_income_ui import ce_positions
    data=[dict(code="NSE:INFY",quantity=350),dict(code="BSE:123",quantity=250),
          dict(code="NSE:BAD",quantity=-2)]
    def source():
        return investing_shares(data,str.upper,{"123":"INFY"})
    assert source()=={"INFY":600}
    k=Mock()
    path=tmp_path/"combined.db"
    approve(portfolio(k,path))
    def load():
        return Portfolio(k,"Shanti",path,Mock.instruments,NOW,dict(options({}),expiry=EXP,coverage=100,lots=4),
                         MODELS,lambda key,fetch,ttl:fetch(),source)
    k.net=[dict(CE,quantity=-40)]
    k.book=[dict(CE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40),
            dict(EQ,transaction_type="SELL",status="OPEN",quantity=150,filled_quantity=50)]
    p=load()
    row=p.call_rows()[0]
    assert row["owned"]==600 and row["free"]==400 and row["delivery_free"]==300
    assert row["available"]==4 and row["allowed"]==3
    assert "Investing shares" in ce_positions(p) and ">600</td>" in ce_positions(p)
    data.clear()
    assert load().call_breaches()==["INFY"] and not load().scan("CE")[0]
    k.net,k.book=[],[]
    data.append(dict(code="NSE:INFY",quantity=600))
    k.h=dict(H,quantity=0,opening_quantity=0)
    p=load()
    idea=p.scan("CE",evidence=facts)[0][0]
    assert idea["max_lots"]==0 and idea["action"]=="BLOCKED"


def test_ce_roll_threshold_and_profile_save(tmp_path):
    from datetime import date
    from ce_income_service import monthly_expiries,ce_roll_days
    dates=[CE,dict(CE,expiry="2027-01-25")]
    def pick(day,threshold=10):
        return monthly_expiries(dates,[EQ],date(2026,12,day),"CE",threshold)[1]
    assert pick(19)==date(2026,12,29)
    assert pick(20)==date(2027,1,25)
    assert pick(20,9)==date(2026,12,29)
    assert pick(30)==date(2027,1,25)
    dates.pop()
    assert pick(20) is None
    path=tmp_path/"roll.db"
    k=Mock()
    p=portfolio(k,path)
    def save(scope,value):
        return page("Shanti",[],dict(scope=[scope],save_roll=["yes"],roll_days=[value]),True,
                    path,lambda profile:(k,{}),Mock.instruments,*MODELS,lambda:NOW,
                    lambda key,fetch,ttl:fetch()).decode()
    assert "Automatic expiry preference saved" in save(p.scope,"14")
    assert 'name="roll_days" min="1" max="31" required value="14"' in render_mock(path,{})
    assert ce_roll_days(p.repo,"other")==10
    assert "whole number" in save(p.scope,"0")
    save("other","18")
    assert ce_roll_days(p.repo,p.scope)==14


def test_bse_put_table_backend(tmp_path):
    from ce_income_ui import pe_table
    eq=dict(EQ,tradingsymbol="BSE")
    put=dict(PE,tradingsymbol="BSE27JAN3950PE",name="BSE",strike=3950,expiry="2027-01-25",lot_size=200)
    class Feed(Mock):
        def instruments(self,ex):
            return [eq] if ex=="NSE" else [put]
        def quote(self,keys):
            if keys==["NSE:BSE"]:
                return {"NSE:BSE":dict(timestamp=NOW,instrument_token=9,last_price=4000,ohlc=dict(close=3950))}
            if self.age:
                raise ValueError("No option quote")
            return {"NFO:BSE27JAN3950PE":dict(timestamp=NOW,instrument_token=22,
                last_trade_time=NOW,last_price=125,depth={})}
        def historical_data(self,*args):
            rows=super().historical_data(*args)
            for b in rows:
                b["close"]=4000
            rows[-1]["close"]=3950
            rows[-5]["close"]=4100
            rows[-21]["close"]=3800
            return rows
    k=Feed()
    k.net=[dict(put,quantity=-200,average_price=120)]
    k.book=[dict(put,transaction_type="SELL",status="OPEN",quantity=200,filled_quantity=100,price=100)]
    p=Portfolio(k,"Shanti",tmp_path/"pe.db",Feed.instruments,NOW,options({}),MODELS,lambda key,fetch,ttl:fetch())
    rows=p.put_position_rows(lambda:NOW)
    assert rows[0]["stock"]=="BSE" and rows[0]["cmp"]==4000
    assert rows[0]["required"]==790000 and rows[1]["required"]==395000
    assert rows[0]["otm"]==pytest.approx(1.25)
    assert 0<rows[1]["pop"]<rows[0]["pop"]<1
    html=pe_table(rows)
    for text in ("NSE BSE","4,000.00","1.25%","+1.27%","-2.44%","+5.26%"):
        assert html.count(text)==2
    after=NOW.replace(hour=17)
    closed=p.put_position_rows(lambda:after)
    assert "Last session prices as of 2026-11-30" in pe_table(closed)
    assert closed[0]["trend"]==rows[0]["trend"]
    k.age=100
    partial=p.put_position_rows(lambda:NOW)
    assert partial[0]["cmp"]==4000 and "pop" not in partial[0]


def test_ce_near_expiry_research_card(tmp_path):
    class Feed(Mock):
        def instruments(self,ex):
            return [dict(CE,expiry="2026-12-15"),dict(CE,expiry="2027-01-25",
                    tradingsymbol="INFYJAN1120CE",instrument_token=50)] if ex=="NFO" else [EQ]
    k=Feed()
    path=tmp_path/"near.db"
    html=page("Shanti",[],dict(expiry=["2026-12-15"]),False,path,lambda profile:(k,{}),
              Feed.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch(),
              ranker=growth_ranker(),settings=dict,investing=lambda:{"INFY":500}).decode()
    assert "Live entries disabled" not in html
    assert html.index('class="growth-idea"')<html.index("CE sell positions and stock holdings")
    assert "15 DTE" in html and "Income Growth entry requires 20 DTE" in html
    assert "Review Order" not in html and 'name="review"' not in html


def test_table_scan_multiple_stocks_and_lots(tmp_path):
    path=tmp_path/"tables.db"
    stocks=["AAA","BBB","CCC"]
    eq=[dict(EQ,tradingsymbol=s,instrument_token=i+30) for i,s in enumerate(stocks)]
    chain=[dict(CE,name=s,tradingsymbol=s+"1120CE",instrument_token=i+40) for i,s in enumerate(stocks)]
    class Feed(Mock):
        def instruments(self,ex):
            return chain if ex=="NFO" else eq
        def holdings(self):
            return [dict(H,tradingsymbol=s,quantity=self.qty,opening_quantity=self.qty) for s in stocks]
        def quote(self,keys):
            self.requests.append(keys)
            base=Mock().quote(["NSE:INFY","NFO:INFY1120CE"])
            return {m["exchange"]+":"+m["tradingsymbol"]:dict(
                    base["NSE:INFY" if m["exchange"]=="NSE" else "NFO:INFY1120CE"],
                    instrument_token=m["instrument_token"]) for m in eq+chain}
    k=Feed()
    k.qty=1000
    p=portfolio(k,path)
    def render(form,post=False):
        return page("Shanti",[],form,post,path,lambda profile:(k,{}),Feed.instruments,
                    *MODELS,lambda:NOW,lambda key,fetch,ttl:fetch(),
                    ranker=growth_ranker(),settings=dict,investing=lambda:dict.fromkeys(stocks,1000)).decode()
    form=dict(scope=[p.scope],scan_picks=["yes"],pick=["AAA","BBB"],lots=["4"],
              size_AAA=["1"],size_BBB=["2"],size_CCC=["3"],expiry=[EXP])
    html=render(form,True)
    assert 'name="pick" value="AAA"  checked' in html and 'name="size_BBB"' in html
    assert "1 lot × 100" in html and "2 lots × 100" in html
    assert ["NSE:AAA","NSE:BBB"] in k.requests
    assert all("NFO:CCC1120CE" not in keys for keys in k.requests)
    assert not preferences(p.repo,p.scope)
    k.qty=100
    assert "Select at least one eligible stock" in render(form,True)
    assert "Select at least one eligible stock" in render(dict(form,pick=[]),True)
    pe=render(dict(side=["PE"]))
    assert '<table aria-label="CE positions and stock holdings">' in pe
    assert '<table aria-label="Holdings and ownership preferences">' in pe
    assert 'name="pick" value="AAA" disabled' in pe
    assert 'form="pref-0"' in pe and 'id="pref-0"' in pe


def test_ownership_shortfall_saved_limits_and_yield(tmp_path):
    path=tmp_path/"allowance.db"
    k=Mock()
    k.h.update(quantity=475,opening_quantity=475)
    p=portfolio(k,path)
    def render(data,post=False):
        return page("Shanti",[],{key:[value] for key,value in data.items()},post,path,lambda profile:(k,{}),
                    Mock.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch(),
                    ranker=growth_ranker(),settings=dict).decode()
    html=render({})
    assert '<td>25</td><td>25.00</td>' in html
    assert 'value="1100.00" readonly' in html
    save=dict(stock="INFY",scope=p.scope,category="INCOME",auto_floor="yes",floor="1",
              allow_lots="2",approved="yes",expiry=EXP)
    assert "Preference saved" in render(save,True)
    html=render(dict(scan="1"))
    assert "2 lots" in html and "100,000.00" in html and "1.50% net yield" in html
    assert 'value="1100.00" readonly' in html
    assert "Previous settings retained" in render(dict(save,allow_lots="5"),True)
    p=portfolio(k,path)
    p.filters.update(coverage=100,lots=4)
    idea=p.scan("CE",evidence=facts)[0][0]
    assert idea["lots"]==2 and idea["exit_floor"]==1100
    assert idea["lot_net"]==1500 and idea["lot_value"]==100000
    p.filters["quantity"]=3
    assert not p.scan("CE",CE["tradingsymbol"],facts)[0]
    k.book=[dict(CE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40)]
    assert portfolio(k,path).call_balance("INFY",100)["allowed"]==1
    k.book=[]
    assert "Preference saved" in render(dict(save,allow_lots="0"),True)
    assert not portfolio(k,path).scan("CE",evidence=facts)[0]
    assert "Preference saved" in render(dict(save,auto_floor="",floor="1150"),True)
    assert not portfolio(k,path).scan("CE",evidence=facts)[0]
    k.h.update(quantity=500,opening_quantity=500)
    assert "<td>0</td><td>0.00</td>" in render({})


def test_net_yield_ranking_same_otm_and_exit_floor(tmp_path):
    from ce_income_service import growth_ideas,exit_floor
    k=Mock()
    p=portfolio(k,tmp_path/"rank.db")
    approve(p)
    r=p.scan("CE",evidence=facts)[0][0]
    better=dict(r,contract="BETTER",net_yield=2.0,bid=25,ask=25.1)
    def ranker(items,settings,limit):
        assert len(items)==2 and all(x["target_exit_price"]==1100 for x in items)
        return [dict(x,final_ce_score=90-i) for i,x in enumerate(items)],[],[]
    picks=growth_ideas(p,[r,better],ranker,{},[])
    assert picks[0][0]["contract"]=="BETTER"
    assert exit_floor(1200)==1320 and exit_floor(1200,1250)==1250


@pytest.mark.parametrize("otm,move,expected",[
    (10,11,"caution"),(10,-11,"caution"),(10,10,""),(10,-5,""),
    (10,4.99,"lower"),(10,-4,"lower"),(10,7,""),(-1,0,"caution"),
    (None,10,""),(10,None,""),(0,0,"")])
def test_pe_monthly_move_colors(otm,move,expected):
    from ce_income_ui import option_movement
    assert option_movement(dict(otm=otm,trend={"Monthly":move}))[0]==expected


def test_pe_cash_summary_separates_delivery_from_order_reserve(tmp_path):
    from ce_income_ui import pe_cash_summary
    from decimal import Decimal
    k=Mock()
    k.cash=103958.20
    k.h=dict(H,tradingsymbol="LIQUIDCASE",quantity=100,opening_quantity=100,last_price=100)
    p=portfolio(k,tmp_path/"combined-pe.db")
    p.config["buffer"]="500000"
    p.cash["reserve"]="3411750"
    budget=p.planning_cash(dict(Shanti=Decimal("1065427.50")))
    assert budget["total"]==Decimal("1179385.70")
    assert budget["deficit"]==Decimal("2232364.30")
    html=pe_cash_summary(budget)
    assert "MANAGE more cash" in html and "65.43%" in html
    assert "2,232,364.30" in html and "500,000.00" not in html
    assert p.pe_funding(budget)["blocked"]
    for required,expected in [("200",True),("199",False),("0",False)]:
        p.cash.update(reserve=required,cash="90")
        p.broker_holdings=[]
        budget=p.planning_cash({"Shanti":Decimal("10")})
        assert ("MANAGE more cash" in pe_cash_summary(budget))==expected
    assert budget["available"]==100 and budget["deficit"]==0
    p.cash["cash"]=None
    assert "Funding unknown" in pe_cash_summary(p.planning_cash({}))


def test_call_pnl_colors_and_partial_fills(tmp_path):
    from ce_income_ui import ce_positions
    other=dict(CE,tradingsymbol="INFYJAN1350CE",strike=1350,expiry="2027-01-25",instrument_token=33)
    class Feed(Mock):
        def instruments(self,ex):
            return [CE,other] if ex=="NFO" else [EQ]
        def historical_data(self,*args):
            rows=super().historical_data(*args)
            rows[-21]["close"]=870  # 14.94% move vs 12% and 35% OTM
            return rows
    k=Feed()
    k.net=[dict(CE,quantity=-40,average_price=20,pnl=1250.50),
           dict(other,quantity=-100,average_price=10,pnl=-320)]
    k.book=[dict(CE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40,
                 price=20,pnl=9999)]
    def render():
        p=Portfolio(k,"Shanti",tmp_path/"calls.db",Feed.instruments,NOW,
                    options({"expiry":[EXP]}),MODELS,lambda key,fetch,ttl:fetch())
        return ce_positions(p)
    html=render()
    assert html.count('data-move="caution"')==2 and html.count('data-move="lower"')==1
    assert "+1,250.50" in html and "-320.00" in html and "+930.50" in html
    assert "Unfilled" in html and "9,999" not in html and "60 shares" in html
    k.net[0]["pnl"]=None
    html=render()
    assert "Partial CE P&amp;L" in html and "1 missing" in html and "Unavailable" in html
    k.net=[]
    assert "+0.00" in render()


def test_bulk_ownership_save_scope_and_rollback(tmp_path):
    import json
    path=tmp_path/"bulk.db"
    class Feed(Mock):
        def instruments(self,ex):
            return ([CE,dict(CE,name="ABC",tradingsymbol="ABC1120CE")] if ex=="NFO"
                    else [EQ,dict(EQ,tradingsymbol="ABC")])
    k=Feed()
    p=portfolio(k,path)
    def save(rows,scope=p.scope):
        return page("Shanti",[],dict(scope=[scope],ownership_rows=[json.dumps(rows)]),True,
                    path,lambda profile:(k,{}),Feed.instruments,*MODELS,lambda:NOW,
                    lambda key,fetch,ttl:fetch(),investing=lambda:{"INFY":500,"ABC":400}).decode()
    first=dict(stock="INFY",category="INCOME",allow_lots="2",floor="1200",approved="yes")
    second=dict(first,stock="ABC",category="CORE",auto_floor="yes",allow_lots="0",approved="")
    html=save([first,second])
    assert "Preferences saved for 2 stocks" in html and "Save all" in html and "Select all" in html
    saved=preferences(p.repo,p.scope)
    assert saved=={"INFY":("INCOME",True,1200,2),"ABC":("CORE",False,0,0)}
    changed=dict(first,allow_lots="1",approved="")
    for invalid in (dict(second,allow_lots="9"),dict(second,stock="UNKNOWN"),first):
        assert "Previous settings retained" in save([changed,invalid])
        assert preferences(p.repo,p.scope)==saved
    assert "Request blocked" in save([changed],"other")
    assert preferences(p.repo,p.scope)==saved
    assert "Preference saved" in save([changed])
    assert preferences(p.repo,p.scope)==dict(saved,INFY=("INCOME",False,1200,1))


def test_pe_contract_and_total_pnl(tmp_path):
    from ce_income_ui import pe_table
    other=dict(PE,tradingsymbol="INFYJAN900PE",expiry="2027-01-25",instrument_token=37,strike=900)
    class Feed(Mock):
        def instruments(self,ex):
            return [PE,other,CE] if ex=="NFO" else [EQ]
    k=Feed()
    k.net=[dict(PE,quantity=-40,pnl="1250.75"),dict(other,quantity=-100,pnl=-300),
           dict(CE,quantity=-100,pnl=98765)]
    k.book=[dict(PE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40,
                 pnl=9999,price=12)]
    def render():
        p=Portfolio(k,"Shanti",tmp_path/"pe-pnl.db",Feed.instruments,NOW,
                    options({}),MODELS,lambda key,fetch,ttl:fetch())
        return pe_table(p.put_position_rows(lambda:NOW))
    html=render()
    assert "Overall PE P&amp;L" in html and "+950.75" in html
    assert "+1,250.75" in html and "-300.00" in html and "Unfilled" in html
    assert "9,999" not in html and "98,765" not in html
    k.net[0]["pnl"]="NaN"
    assert "Partial PE P&amp;L" in render() and "1 missing" in render()
    k.net=[]
    assert "+0.00" in render() and "Unfilled" in render()


def test_combined_header_on_both_sell_tabs(tmp_path):
    from ce_income_ui import sell_pnl_header
    k=Mock()
    k.net=[dict(CE,quantity=-40,average_price=10,pnl="1250.75"),
           dict(PE,quantity=-100,average_price=20,pnl=-300),
           dict(CE,quantity=10,pnl=9999),dict(PE,quantity=0,pnl=8888)]
    k.book=[dict(CE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40,
                 price=12,pnl=7777)]
    path=tmp_path/"header.db"
    for side in ("CE","PE"):
        html=page("Shanti",[],{"side":[side]},False,path,lambda profile:(k,{}),
                  Mock.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch()).decode()
        top=html.split("NSE monthly expiry")[0]
        assert 'class="tile profit"><small>CE SELL P&amp;L</small><b>₹+1,250.75' in top
        assert 'class="tile loss"><small>PE SELL P&amp;L</small><b>₹-300.00' in top
        assert 'class="tile profit"><small>Combined P&amp;L</small><b>₹+950.75' in top
    k.net[1]["pnl"]=None
    partial=sell_pnl_header(portfolio(k,path))
    assert "Partial total" in partial and "Unavailable" in partial and partial.count("tile neutral")==2
    k.net=[]
    assert sell_pnl_header(portfolio(k,path)).count("tile neutral")==3


def test_growth_stream_before_kite_and_after_error(tmp_path):
    path=tmp_path/"progress.db"
    chunks=[]
    k=Mock()
    def client(profile):
        assert b'id="income-progress"' in chunks[0]
        assert b'Loading holdings' in chunks[1]
        return k,{}
    def render():
        return page("Shanti",[],{"refresh_growth":["1"]},False,path,client,Mock.instruments,
                    *MODELS,lambda:NOW,lambda key,fetch,ttl:fetch(),ranker=growth_ranker(),settings=dict,
                    investing=lambda:{"INFY":500},stream=chunks.append).decode()
    p=portfolio(k,path)
    preferences(p.repo,p.scope,("INFY","INCOME",True,0,1))
    k.h.update(quantity=0,opening_quantity=0)
    result=render()
    assert "Calculating CE income and risk for stock 1 of 1" in b"".join(chunks).decode()
    assert "Ranking covered calls" in chunks[-1].decode()
    assert "Refresh Income Growth" in result and "Covered CALL Decision Cards" in result
    assert '<details open id="covered-calls">' in result and 'class="growth-idea"' in result
    assert "Research only" in result and "Review Order" not in result and "Max lots: 0" in result
    assert 'hidden=true' in result
    chunks.clear()
    k.holdings=lambda: (_ for _ in ()).throw(RuntimeError("mock outage"))
    failed=render()
    assert "Request blocked" in failed and 'hidden=true' in failed and "mock outage" not in failed


def test_growth_prioritizes_reviewable_over_research(tmp_path):
    from ce_income_service import growth_ideas
    k=Mock()
    p=portfolio(k,tmp_path/"priority.db")
    approve(p)
    ready=p.scan("CE",evidence=facts)[0][0]
    research=dict(ready,contract="HIGHER",net_yield=3,reasons=["Missing evidence"])
    def ranker(items,settings,limit):
        return [dict(i,final_ce_score=90) for i in items],[],[]
    picks=growth_ideas(p,[research,ready],ranker,{},[])
    assert picks[0][0]["contract"]==ready["contract"]


def test_put_decision_refresh_shared_budget(tmp_path,monkeypatch):
    import ce_income_ui
    symbols=["AAA","BBB","CCC","DDD"]
    eq=[dict(EQ,tradingsymbol=s,instrument_token=i+30) for i,s in enumerate(symbols)]
    chain=[dict(PE,name=s,tradingsymbol=s+"880PE",instrument_token=i+40) for i,s in enumerate(symbols)]
    class Feed(Mock):
        def instruments(self,ex):
            return chain if ex=="NFO" else eq
        def holdings(self):
            return []
        def quote(self,keys):
            base=Mock().quote(["NSE:INFY","NFO:INFY880PE"])
            return {m["exchange"]+":"+m["tradingsymbol"]:dict(
                    base["NSE:INFY" if m["exchange"]=="NSE" else "NFO:INFY880PE"],
                    instrument_token=m["instrument_token"]) for m in eq+chain}
    k=Feed()
    path=tmp_path/"pe-growth.db"
    p=portfolio(k,path)
    for s in symbols:
        p.repo.watch(p.profile,s,True,900,set(symbols))
    monkeypatch.setattr(ce_income_ui,"evidence",lambda p,m,clock:facts(m))
    def render():
        chunks=[]
        html=page("Shanti",[],dict(side=["PE"],refresh_growth=["1"],expiry=[EXP]),False,
                  path,lambda profile:(k,{}),Feed.instruments,*MODELS,lambda:NOW,
                  lambda key,fetch,ttl:fetch(),stream=chunks.append).decode()
        assert b"Ranking cash-secured puts" in b"".join(chunks)
        assert 'formaction="/ce-income#cash-secured-puts">Refresh Income Growth' in html
        assert '<details open id="cash-secured-puts">' in html
        assert html.index("Cash Secured PUT Decision Cards")<html.index("Current short PE positions")
        assert 'hidden=true' in html
        return html
    html=render()
    assert "3 eligible for review of 3 ideas" in html and html.count("Review Order")==3
    assert html.split('class="cards put-picks"')[1].split("Research estimates")[0].count("<article>")==3
    k.cash=1000
    html=render()
    assert "0 eligible for review" in html and "Review Order" not in html


@pytest.mark.parametrize("side",["CE","PE"])
def test_idea_movement_highlights_only_decision_cards(tmp_path,side):
    from ce_income_ui import idea_card,card
    p=portfolio(Mock(),tmp_path/"color.db")
    approve(p)
    r=p.scan(side,evidence=facts)[0][0]
    r.update(growth_score=85,otm=10)
    for move,expected in ((-11,"move-caution"),(4,"move-lower"),(5,None),(10,None),(None,None)):
        r["trend"]={"Monthly":move}
        html=idea_card(r,{}) if side=="CE" else card(r,{},idea=True)
        assert ("move-caution" in html)==(expected=="move-caution")
        assert ("move-lower" in html)==(expected=="move-lower")
        assert "Review Order" in html
        assert "move-" not in card(r,{},True)


def test_pe_approval_table_and_bulk_save(tmp_path):
    path=tmp_path/"approvals.db"
    class Feed(Mock):
        cmp=1000
        def instruments(self,ex):
            return ([PE,dict(PE,name="ABC",tradingsymbol="ABC880PE",instrument_token=23)]
                    if ex=="NFO" else [EQ,dict(EQ,tradingsymbol="ABC",instrument_token=10)])
        def quote(self,keys):
            out=super().quote(keys)
            if "NSE:INFY" in out:
                out["NSE:INFY"]["last_price"]=self.cmp
            if "NSE:ABC" in keys:
                out["NSE:ABC"]=dict(timestamp=NOW,last_price=250,instrument_token=10)
            return out
    k=Feed()
    p=portfolio(k,path)
    def render(form,post=False):
        return page("Shanti",[],dict(side=["PE"],**form),post,path,lambda profile:(k,{}),
                    Feed.instruments,*MODELS,lambda:NOW,lambda key,fetch,ttl:fetch()).decode()
    html=render({})
    assert 'href="#pe-approvals"' in html and '<table aria-label="Manage INCOME approvals">' in html
    assert 'name="pe_price_INFY" value="900.00"' in html and 'name="pe_price_ABC"' not in html
    assert 'name="pe_price_ABC" value="225.00"' in render({"pe_stock":["ABC"]})
    assert not p.repo.settings(p.profile)[1]["INFY"]["approved"]
    data=dict(scope=[p.scope],pe_row=["INFY","ABC"],pe_price_INFY=["900.00"],
              pe_price_ABC=["225.00"],pe_approved=["INFY"],pe_save=["all"])
    assert "Saved 2 INCOME" in render(data,True)
    saved=p.repo.settings(p.profile)[1]
    assert saved["INFY"]==dict(approved=True,ceiling="900.00")
    assert saved["ABC"]==dict(approved=False,ceiling="225.00")
    k.cmp=1100
    html=render({})
    assert 'name="pe_price_INFY" value="900.00"' in html and 'data-price="990.00"' in html
    for invalid in (dict(pe_price_ABC=["-1"]),dict(pe_row=["INFY","INFY"]),
                    dict(pe_row=["BAD"]),dict(pe_price_INFY=[""]),dict(pe_price_ABC=["NaN"])):
        assert "No approvals changed" in render(dict(data,pe_price_INFY=["880"])|invalid,True)
        assert p.repo.settings(p.profile)[1]==saved
    assert "Request blocked" in render(dict(data,scope=["other"]),True)
    assert "Saved 1 INCOME" in render(dict(data,pe_approved=["ABC"],pe_save=["selected"],pe_pick=["ABC"]),True)
    assert p.repo.settings(p.profile)[1]["INFY"]==saved["INFY"]
    assert p.repo.settings(p.profile)[1]["ABC"]["approved"]
    assert "Saved 1 INCOME" in render(dict(data,pe_save=["row:ABC"]),True)
    assert not p.repo.settings(p.profile)[1]["ABC"]["approved"]
    assert "ABC" not in p.repo.settings("Other")[1]
