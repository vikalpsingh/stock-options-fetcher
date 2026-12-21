"""Only mock Kite clients. All account state is in temporary databases."""
import json
import re
from pathlib import Path
from typing import Any
from datetime import timedelta
from types import SimpleNamespace

import pytest
import kite_broker_adapter
from ce_live import evidence, heartbeat, tick
from ce_reservation import pending_record, barrier
from ce_income_ui import page
from test_ce_income import Mock, NOW, MODELS, CE, PE, facts, approve, portfolio


class Kite(Mock):
    def __init__(self):
        super().__init__()
        self.sent = []
        self.timeout = False

    def quote(self,keys):
        out = super().quote(keys)
        for code,q in out.items():
            if code.startswith("NFO:"):
                q["last_price"]=getattr(self,"ltp",20)
        return out

    def place_order(self,**order):
        self.sent.append(order)
        if self.timeout:
            raise TimeoutError()
        self.book.append(dict(order,order_id="mock1",status="OPEN",filled_quantity=0))
        return "mock1"


@pytest.fixture
def desk(tmp_path,monkeypatch):
    source = Path("app.py").read_text(encoding="utf-8-sig")
    helpers = dict(Any=Any,fmt_number=lambda n,d:round(n,d))
    exec(source[source.index("def quote_ltp("):source.index("def quote_oi(")],helpers)
    path = tmp_path/"tmp.db"
    feed = tmp_path/"feed.json"
    monkeypatch.setenv("CE_INCOME_PROFILES","Shanti")
    monkeypatch.setenv("CE_INCOME_FEED",str(feed))
    k = Kite()
    clock = [NOW]
    p = portfolio(k,path)
    approve(p)
    feed.write_text(json.dumps({p.scope:{m["tradingsymbol"]:dict(facts(m),
        token=m["instrument_token"],strike=m["strike"],expiry=m["expiry"],lot=100,
        side=m["instrument_type"],stock=m["name"],exit_by="2026-12-24T10:00:00+05:30",
        broker_checked_at=NOW,concentration_clear=True,emergency=False,max_quantity=100,
        delivery_margin=50000,market=dict(nifty_close=22000,nifty_ema20=22000,nifty_ema50=22000,
                                         nifty_rsi=55,india_vix=12,vix_5d_change_pct=0))
        for m in (CE,PE)}},default=str))
    def now(): return clock[0]
    def render(form,post=False):
        return page("Shanti",[],{key:[str(v)] for key,v in form.items()},post,path,
                    lambda name:(k,dict(KITE_CONFIRM_LIVE_ORDER="YES")),Mock.instruments,
                    *MODELS,now,lambda key,fetch,ttl:fetch(),helpers["validateOrderPriceWithinRange"],lambda:getattr(k,"enabled",True),investing=getattr(k,"investing",None)).decode()
    def review(m):
        html = render(dict(scan=1,contract=m["tradingsymbol"],token=m["instrument_token"],
                           expiry=m["expiry"],bid="20.0",lot=100,side=m["instrument_type"]))
        token = re.search('name="review" value="([^"]+)"',html)
        assert token, html[-1600:]
        return dict(review=token.group(1),ack="CONFIRM LIVE")
    def poll():
        current=portfolio(k,path)
        current.now=now()
        return tick(current,path,now)
    poll()
    return SimpleNamespace(**locals())


@pytest.mark.parametrize("m",[CE,PE])
def test_live_pipeline_mock_only(desk,m):
    d = desk
    payload = d.review(m)
    assert not d.k.sent
    d.clock[0]+=timedelta(seconds=11)
    assert "Fill not confirmed" in d.render(payload,True)
    assert "Submission not confirmed" in d.render(payload,True)
    assert len(d.k.sent)==1
    order = d.k.sent[0]
    assert order["tradingsymbol"]==m["tradingsymbol"] and order["quantity"]==100
    assert order["price"]==20 and order["order_type"]=="LIMIT"
    assert d.poll() and pending_record(d.p.repo,d.p.account)
    d.k.book[0]["filled_quantity"]=40
    d.k.net=[dict(order,quantity=-40,average_price=20)]
    assert "PARTIAL" in str(d.poll())
    d.k.book[0].update(status="COMPLETE",filled_quantity=100)
    assert "AWAITING POSITION" in str(d.poll())
    d.k.net[0]["quantity"]=-100
    assert not d.poll()
    assert pending_record(d.p.repo,d.p.account) is None
    assert m["tradingsymbol"] in d.render(dict(side="Positions"))
    if m==CE:
        d.k.h["quantity"]=10
        assert "COVERAGE BREACH" in str(d.poll())
    else:
        d.k.cash=100
        assert "shortfall" in str(d.poll())


@pytest.mark.parametrize("change",["account","capacity","deadline","stale","ack","timeout","risk","lpp","disabled"])
def test_fail_closed(desk,change,monkeypatch):
    d=desk
    payload=d.review(CE)
    d.clock[0]+=timedelta(seconds=11)
    if change=="disabled": d.k.enabled=False
    if change=="account": d.k.uid="other"
    if change=="capacity": d.k.h["quantity"]=0
    if change=="deadline": d.feed.write_text("{}")
    if change=="stale": d.k.age=100
    if change=="ack": payload["ack"]=""
    if change=="lpp": d.k.ltp=1000
    if change=="risk":
        monkeypatch.setattr(kite_broker_adapter,"pre_order_risk_check",
                            lambda *a,**kw:SimpleNamespace(allowed=False,reason="mock veto",booked_pnl=0,remaining_loss_budget=0))
    if change=="timeout": d.k.timeout=True
    assert "Submission not confirmed" in d.render(payload,True)
    if change=="timeout":
        assert "UNKNOWN" in str(d.poll())
        with pytest.raises(PermissionError):
            d.p.repo.reserve_submission(d.p.account,{},dict(symbol="TEST",quantity=1))
        with pytest.raises(PermissionError):
            barrier(d.path,d.k,d.k.sent[0],lambda:pytest.fail("duplicate"))
        assert len(d.k.sent)==1
    else:
        assert not d.k.sent



@pytest.mark.parametrize("status",["REJECTED","CANCELLED"])
def test_terminal_no_fill_releases_without_opening(desk,status):
    d=desk
    payload=d.review(CE)
    d.clock[0]+=timedelta(seconds=11)
    d.render(payload,True)
    d.k.book[0]["status"]=status
    assert not d.poll()
    assert pending_record(d.p.repo,d.p.account) is None
    assert not d.k.net


def test_duplicate_concurrent_reviews_and_trade_adapter(desk):
    from concurrent.futures import ThreadPoolExecutor
    d=desk
    a,b=d.review(CE),d.review(CE)
    d.clock[0]+=timedelta(seconds=11)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda payload:d.render(payload,True),[a,b]))
    assert sum("Fill not confirmed" in r for r in results)==1
    adapter=kite_broker_adapter.KiteBrokerAdapter(kite=d.k,paper_trading=False,
        account_id="Shanti",reservation_path=d.path)
    with pytest.raises(kite_broker_adapter.KiteBrokerError):
        adapter.place_order(dict(d.k.sent[0],tag="TRADE"))
    assert len(d.k.sent)==1


def test_staff_feed_cannot_be_replaced_by_form(desk):
    d=desk
    payload=d.review(PE)
    d.clock[0]+=timedelta(seconds=11)
    data=json.loads(d.feed.read_text())
    data[d.p.scope][PE["tradingsymbol"]]["exit_by"]="2026-11-30T10:00:00+05:30"
    d.feed.write_text(json.dumps(data))
    d.render(dict(payload,settlement=True,exit_by="2026-12-20",max_quantity=200),True)
    assert not d.k.sent


def test_expired_monitor_and_offline_loop(desk):
    from ce_live import watch
    from threading import Event
    d=desk
    d.clock[0]+=timedelta(seconds=91)
    assert "stale" in str(heartbeat(d.path,d.p.scope,d.now()))
    stop=Event()
    def client(profile):
        stop.set()
        return d.k,{}
    watch(stop,d.path,client,Mock.instruments,d.now,lambda key,fetch,ttl:fetch())
    assert heartbeat(d.path,d.p.scope,d.now())==([],"CLEAR")
    assert not d.k.sent


def test_lost_response_recovered_by_tag(desk):
    d=desk
    payload=d.review(CE)
    d.clock[0]+=timedelta(seconds=11)
    d.k.timeout=True
    d.render(payload,True)
    d.k.book=[dict(d.k.sent[0],order_id="lost",filled_quantity=100,status="COMPLETE")]
    assert "AWAITING POSITION" in str(d.poll())
    d.k.net=[dict(d.k.sent[0],quantity=-100)]
    assert not d.poll()
    assert pending_record(d.p.repo,d.p.account) is None
    assert len(d.k.sent)==1



@pytest.mark.parametrize("m",[CE,PE])
def test_entry_then_existing_position_close_with_mock_kite(desk,m):
    d=desk
    form=d.review(m)
    d.clock[0]+=timedelta(seconds=11)
    assert "Fill not confirmed" in d.render(form,True)
    d.k.book[0].update(status="COMPLETE",filled_quantity=100)
    d.k.net=[dict(d.k.sent[0],quantity=-100,average_price=20,ltp=12)]
    assert not d.poll()
    assert "Close Position" in d.render(dict(side="Positions"))
    source=Path("app.py").read_text(encoding="utf-8-sig")
    scope=dict(Any=Any,kite_orders=SimpleNamespace(kite_client=lambda:d.k),
        os=SimpleNamespace(getenv=lambda key:"YES"),
        open_option_positions=lambda:d.k.net,
        open_option_buy_orders_by_symbol=lambda *_:{o["tradingsymbol"]:o for o in d.k.book
                                                  if o["transaction_type"]=="BUY" and o["status"]=="OPEN"},
        option_symbol_parts=lambda _:dict(underlying="INFY",strike=m["strike"]),
        clear_app_cache=lambda *_:None,cached_kite_quote=lambda k,keys:k.quote(keys),
        quote_ltp=lambda q:q["last_price"],kite_available_cash=lambda k:k.cash,
        evaluate_sell_pe_exit=lambda *_:{},floor_to_tick=lambda amount,tick:round(amount,2),
        invalidate_kite_trade_cache=lambda:None,
        place_order_allowing_autoslice=lambda k,o:k.place_order(**o))
    exec(source[source.index("def build_position_close_buy_order("):source.index("def positions_research(")],scope)
    quote=scope["build_position_close_buy_order"](m["tradingsymbol"])
    assert quote["transaction_type"]=="BUY" and len(d.k.sent)==1
    scope["place_position_close_buy_order"](m["tradingsymbol"])
    assert d.k.sent[-1]==quote
    with pytest.raises(ValueError):
        scope["place_position_close_buy_order"](m["tradingsymbol"])
    d.k.book[-1].update(status="COMPLETE",filled_quantity=100)
    d.k.net=[]
    assert not d.poll()
    assert "No listed short stock options" in d.render(dict(side="Positions"))
    assert len(d.k.sent)==2


def test_income_reservation_blocks_live_submission(desk):
    d=desk
    form=d.review(PE)
    d.clock[0]+=timedelta(seconds=11)
    d.p.repo.reserve_submission(d.p.account,{},dict(symbol="INFY880PE",quantity=100))
    assert "Submission not confirmed" in d.render(form,True)
    assert not d.k.sent


def test_put_obligations_and_configured_balances(desk):
    d=desk
    d.k.cash=100000
    d.k.net=[dict(PE,quantity=-40,average_price=10)]
    d.k.book=[dict(PE,transaction_type="SELL",status="OPEN",quantity=100,filled_quantity=40),
              dict(PE,transaction_type="BUY",status="OPEN",quantity=40,filled_quantity=0)]
    d.p.repo.ops_cash(d.p.scope)
    with d.p.repo.connect() as db:
        db.execute("INSERT OR REPLACE INTO ops_cash(scope,vikalp,mom,monika) VALUES(?,?,?,?)",
                   (d.p.scope,1100,2200,3300))
    html=d.render(dict(side="PE"))
    assert 'name="cash_Shanti" value="22.00"' in html
    assert 'name="cash_Vikalp" value="11.00"' in html
    assert 'name="cash_Monika" value="33.00"' in html
    assert html.index('cash_Shanti')<html.index('cash_Vikalp')<html.index('cash_Monika')
    assert html.count('class="pe-row"')==2
    assert "35,200.00" in html and "52,800.00" in html
    assert '88,000.00' in html and '12,066.00' in html and 'Combined funds cover current delivery' in html
    assert '138,000.00 required' not in html and 'Settlement buffer' not in html
    assert 'class="deficit" role="alert"' in html and "Manage positions" in html
    d.k.cash=138000
    assert "PE SELL BLOCKED" not in d.render(dict(side="PE"))
    assert not d.k.sent


def test_cash_drop_after_review_blocks_even_with_large_plan(desk):
    d=desk
    form=d.review(PE)
    d.p.repo.ops_cash(d.p.scope,dict(Vikalp="500000",Shanti="500000",Monika="500000"))
    d.k.cash=138499
    d.clock[0]+=timedelta(seconds=11)
    html=d.render(dict(side="PE",scan="1"))
    assert "PE SELL BLOCKED" in html and "verified cash gap ₹1.00" in html
    assert 'name="review"' not in html and 'Review Order' not in html
    assert "Submission not confirmed" in d.render(form,True)
    assert not d.k.sent and pending_record(d.p.repo,d.p.account) is None


def test_call_display_includes_other_expiries_and_unfilled_remainder(desk):
    d=desk
    other=dict(CE,expiry="2027-01-25",lot_size=50,tradingsymbol="INFYJAN1120CE")
    k=d.k
    k.net=[dict(CE,quantity=-40),dict(other,quantity=-100)]
    k.book=[dict(CE,quantity=100,filled_quantity=40,status="OPEN",transaction_type="SELL"),
            dict(CE,quantity=40,filled_quantity=0,status="OPEN",transaction_type="BUY")]
    k.h.update(collateral_quantity=50)
    from ce_income_service import Portfolio
    from ce_income_ui import ce_positions,options
    def load(k,ex):
        return [CE,other] if ex=="NFO" else k.instruments(ex)
    def snapshot(expiry):
        return Portfolio(k,"Shanti",d.path,load,NOW,options({"expiry":[expiry]}),MODELS,lambda key,f,t:f())
    p=snapshot(CE["expiry"])
    row=p.call_rows()[0]
    assert row["reserved"]==200 and row["free"]==250
    assert row["available"]==2 and snapshot(other["expiry"]).call_rows()[0]["available"]==5
    html=ce_positions(p)
    assert "INFYJAN1120CE" in html and "Pending · 60 shares" in html
    assert "Shares required" in html and ">200</td>" in html and "Remaining lots" in html and ">2</td>" in html
    assert "deficit" not in html
    k.h.update(quantity=200)
    html=ce_positions(snapshot(CE["expiry"]))
    assert "deficit" in html and "short by 50 shares" in html
    assert not k.sent


def test_uncovered_call_with_no_holding_blocks_review(desk):
    d=desk
    d.k.net=[dict(CE,quantity=-100,average_price=20)]
    d.k.holdings=lambda:[]
    html=d.render(dict(side="CE",scan="1",contract=CE["tradingsymbol"],expiry=CE["expiry"]))
    assert "CE SELL BLOCKED" in html and "short by 100 shares" in html
    assert "Manage positions" in html and "Modify / Cancel" in html
    assert 'name="review"' not in html and not d.k.sent
    assert "COVERAGE BREACH" in str(d.poll())


def test_one_share_short_after_review_blocks_submit(desk):
    d=desk
    form=d.review(CE)
    d.clock[0]+=timedelta(seconds=11)
    d.k.h.update(quantity=99)
    html=d.render(dict(side="CE",expiry=CE["expiry"]))
    assert "Short by 1 share." in html and 'role="alert"' in html
    assert "Submission not confirmed" in d.render(form,True)
    assert not d.k.sent and pending_record(d.p.repo,d.p.account) is None


def test_investing_rechecked_before_call_submission(desk):
    d=desk
    d.k.investing=lambda: {"INFY":500}
    form=d.review(CE)
    d.k.investing=lambda: {"INFY":99}
    d.clock[0]+=timedelta(seconds=11)
    assert "Submission not confirmed" in d.render(form,True)
    assert not d.k.sent


def test_saved_allowance_rechecked_at_confirmation(desk):
    from ce_income_service import preferences
    d=desk
    form=d.review(CE)
    preferences(d.p.repo,d.p.scope,("INFY","INCOME",True,0,0))
    d.clock[0]+=timedelta(seconds=11)
    assert "Submission not confirmed" in d.render(form,True)
    assert not d.k.sent
