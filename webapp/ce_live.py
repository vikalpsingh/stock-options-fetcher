"""Trusted evidence, coverage watchdog and confirmed, single-attempt Kite entries."""
import json
import logging
import os
import secrets
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from app_time import parse_kite_timestamp
from ce_income import pending, sessions
from ce_income_service import Portfolio, ticket, verification
from ce_reservation import barrier, identity, pending_record, reconcile
from income_cash_policy import dec, fresh
from income_cash_repository import Repository
from nifty_options_engine.market_session import get_nse_market_session
from risk_engine import RiskVetoEngine

LOG = logging.getLogger(__name__)


def profiles():
    return {p.strip() for p in os.getenv("CE_INCOME_PROFILES","").split(",") if p.strip()}


def evidence(p, m, clock):
    """External verified feed is operator-owned. No browser-controlled file or facts."""
    if p.profile not in profiles() or not os.getenv("CE_INCOME_FEED"):
        return {}
    try:
        source = Path(os.environ["CE_INCOME_FEED"])
        if not source.is_absolute():
            return {}
        data = json.loads(source.read_text(encoding="utf-8"))
        f = data[p.scope][m["tradingsymbol"]]
        now = clock()
        if (not f["source"] or not fresh(f,now,120) or f["contract"]!=m["tradingsymbol"]
                or f["token"]!=m["instrument_token"] or f["lot"]!=m["lot_size"]
                or f["expiry"]!=str(m["expiry"])[:10] or dec(f["strike"])!=dec(m["strike"])
                or f["side"]!=m["instrument_type"] or f["stock"]!=m["name"]
                or not fresh({"timestamp":f["events_checked_at"]},now,86400)
                or not fresh({"timestamp":f["broker_checked_at"]},now,300)
                or f["fno_allowed"] is not True or f["concentration_clear"] is not True
                or f["emergency"] is not False or not f["sector"] or f["sector"]=="UNKNOWN"
                or not 0 < dec(f["delivery_margin"]) or not 0 < int(f["max_quantity"])
                or parse_kite_timestamp(f["exit_by"]).date()>date.fromisoformat(f["expiry"])
                or parse_kite_timestamp(f["exit_by"])<=now):
            return {}
        for key in ("india_vix","nifty_close","nifty_ema20","nifty_ema50","nifty_rsi"):
            if dec(f["market"][key])<=0:
                return {}
        dec(f["market"]["vix_5d_change_pct"])
        return f
    except (KeyError,ValueError,TypeError,OSError,ArithmeticError):
        return {}


def heartbeat(path, scope, now, alerts=None, status=None):
    with closing(Repository(path).connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS ce_watch(
            scope TEXT PRIMARY KEY, stamp TEXT, alerts TEXT, status TEXT)""")
        if alerts is not None:
            db.execute("INSERT OR REPLACE INTO ce_watch VALUES(?,?,?,?)",
                       (scope,now.isoformat(),json.dumps(alerts),status))
        row = db.execute("SELECT stamp,alerts,status FROM ce_watch WHERE scope=?",(scope,)).fetchone()
    if not row or not fresh({"timestamp":row[0]},now,90):
        return ["Coverage monitor unavailable or stale"], "UNKNOWN"
    return json.loads(row[1]),row[2]


def coverage_alerts(p,clock):
    alerts = []
    if p.cash.get("remaining") is None or dec(p.cash["shortfall"])>0:
        alerts.append("PE cash shortfall or unverified balance")
    # An unresolved cross-exchange share sale could consume the same DEMAT balance.
    if any(o["exchange"]=="BSE" and o["transaction_type"]=="SELL" and pending(o) for o in p.orders):
        alerts.append("Resolve pending BSE sales before allocating NSE stock")
    alerts.extend(stock+" COVERAGE BREACH" for stock in p.call_breaches())
    rows = list(p.open)+[o for o in p.working if o["transaction_type"]=="SELL"]
    margin = 0
    committed = {}
    for row in rows:
        m = p.master[row["tradingsymbol"]]
        if m["name"] not in p.chain:
            continue
        code = m["tradingsymbol"]
        expiry = str(m["expiry"])[:10]
        left = sessions(clock(),date.fromisoformat(expiry))
        f = evidence(p,m,clock)
        if not f or verification(f,clock().date(),expiry):
            alerts.append(code+" delivery or event evidence unavailable")
        else:
            # The feed specifies total margin for the certified maximum size.
            qty = pending(row) if "status" in row else abs(int(row["quantity"]))
            if code not in committed:
                margin += dec(f["delivery_margin"])
            committed[code] = committed.get(code,0)+qty
            if committed[code]>int(f["max_quantity"]):
                alerts.append(code+" exceeds certified delivery quantity")
            if parse_kite_timestamp(f["exit_by"]) <= clock()+timedelta(days=1):
                alerts.append(code+" broker exit deadline")
        if left <= 5:
            alerts.append(code+(" CLOSE / expiry risk" if left<=2 else " DELIVERY REVIEW"))
    if margin and (p.cash.get("margin") is None or margin>dec(p.cash["margin"])):
        alerts.append("Delivery margin shortfall")
    return list(dict.fromkeys(alerts)),margin


def tick(p,path,clock):
    status = "CLEAR"
    if pending_record(p.repo,p.account):
        status = reconcile(p.repo,p.account,p.orders,p.positions)
        if status=="INCOME PENDING" and p.repo.reconcile_pending(p.account,p.orders,p.positions):
            status = "CLEAR"
    alerts,_ = coverage_alerts(p,clock)
    if not fresh({"timestamp":p.now},clock(),60):
        alerts.append("Stale broker coverage read")
    if status not in ("CLEAR","COMPLETE","REJECTED","CANCELLED","PREPARING"):
        alerts.append("Unresolved order: "+status)
    if identity(p.kite)!=p.account:
        alerts.append("Broker identity changed")
    heartbeat(path,p.scope,clock(),alerts,status)
    if alerts:
        LOG.warning("OPT-NCOME coverage review required count=%d",len(alerts))
    return alerts


def watch(stop,path,client,instruments,clock,cache):
    """Observation only, independent of entry authorization and routine jobs."""
    while not stop.is_set():
        for profile in profiles():
            if stop.is_set():
                return
            scope = None
            try:
                kite,_ = client(profile)
                scope = "Kite:"+profile+":"+identity(kite)
                p = Portfolio(kite,profile,path,instruments,clock(),
                              dict(coverage=50,lots=4),(),cache)
                tick(p,path,clock)
            except Exception as exc:
                LOG.warning("OPT-NCOME monitor unavailable type=%s",type(exc).__name__)
                if scope:
                    try:
                        heartbeat(path,scope,clock(),["Broker coverage read failed"],"UNKNOWN")
                    except Exception:
                        LOG.warning("OPT-NCOME heartbeat unavailable")
        stop.wait(30)


def validate(p,r,path,clock):
    if r["side"]=="CE":
        balance = p.call_balance(r["stock"],r["lot"])
        if (balance["free"] is None or r["quantity"]>balance["free"]
                or r["lots"]>balance["allowed"]):
            raise PermissionError("Insufficient eligible shares for the reviewed call")
    if r["side"]=="PE":
        budget = p.planning_cash(p.repo.ops_cash(p.scope))
        if p.pe_funding(budget,r["strike"],r["quantity"])["blocked"]:
            raise PermissionError("PE delivery funds unavailable")
    terms = ticket(r)
    now = clock()
    alerts,_ = heartbeat(path,p.scope,now)
    current_alerts,reserved_margin = coverage_alerts(p,clock)
    if alerts or current_alerts or not fresh({"timestamp":p.now},now,30) or not get_nse_market_session(now)["new_entries_allowed"]:
        raise PermissionError("Coverage or trading session blocked")
    m = p.master[r["contract"]]
    f = evidence(p,m,clock)
    if not f or verification(f,now.date(),r["expiry"]) or parse_kite_timestamp(f["exit_by"])<=now+timedelta(days=1):
        raise PermissionError("Delivery evidence unavailable")
    if (not r.get("price_checked") or not fresh(r,now,30) or not fresh({"timestamp":r["spot_timestamp"]},now,30)
            or not 0 < r["quantity"] <= int(f["max_quantity"])
            or not 1 <= r["lots"] <= 4 or r["quantity"]!=r["lot"]*r["lots"]
            or r["margin"]<=0 or p.cash["remaining"] is None
            or dec(p.cash["margin"]) < reserved_margin+dec(r["margin"])+dec(f["delivery_margin"])
            or not 0 < r["net"] < r["backing"]):
        raise PermissionError("Prices, quantity or margin changed")
    if any(o["tradingsymbol"]==r["contract"] for o in p.working):
        raise PermissionError("Working order on contract")
    if any(row["tradingsymbol"]==r["contract"] and row["quantity"] for row in p.positions):
        raise PermissionError("Contract already held")
    trade = dict(symbol=r["stock"],tradingsymbol=r["contract"],option_type=r["side"],
                 transaction_type="SELL",quantity=r["quantity"],lot_size=r["lot"],
                 price=r["bid"],underlying_spot=r["cmp"],strike=r["strike"],
                 delta=r["delta"],expiry=r["expiry"],as_of_date=now.date(),
                 technical_data=r["technical"],market_data=f["market"],
                 cash_data=dict(available_cash_for_assignment=p.cash["remaining"]),
                 open_positions=[dict(symbol=p.master[x["tradingsymbol"]]["name"],
                                      tradingsymbol=x["tradingsymbol"],status="OPEN") for x in p.open])
    decision = RiskVetoEngine().evaluate(trade)
    if decision["decision"]!="APPROVED" or decision["recommended_quantity"]!=r["quantity"]:
        raise PermissionError("Risk engine blocked or resized the order")
    terms.update(delivery_margin=str(f["delivery_margin"]),deadline=f["exit_by"],
                 stop=decision["stop_loss"],fees=r["gross"]-r["net"])
    return terms


def review(p,r,path,clock):
    terms = validate(p,r,path,clock)
    if pending_record(p.repo,p.account):
        raise PermissionError("Pending submission")
    key = p.repo.review("live:"+p.scope,dict(terms=terms,filters=p.filters,at=clock().isoformat()))
    return key,terms


def confirm(profile,path,key,ack,client,models,clock,cache,adapter_factory,entry_enabled,investing=None):
    if ack!="CONFIRM LIVE" or profile not in profiles() or not entry_enabled():
        raise PermissionError("Explicit live confirmation required")
    kite,saved = client(profile)
    if saved.get("KITE_CONFIRM_LIVE_ORDER")!="YES":
        raise PermissionError("Profile live gate disabled")
    account = identity(kite)
    scope = "Kite:"+profile+":"+account
    payload = Repository(path).claim("live:"+scope,key)
    terms = payload["terms"]
    order = dict(exchange="NFO",product="NRML",variety="regular",validity="DAY",
                 order_type="LIMIT",transaction_type="SELL",tradingsymbol=terms["contract"],
                 quantity=terms["quantity"],price=terms["bid"],tag="CEI"+secrets.token_hex(8))

    def final_check():
        if not 10 <= (clock()-parse_kite_timestamp(payload["at"])).total_seconds() <= 120:
            raise PermissionError("Review expired or countdown incomplete")
        p = Portfolio(kite,profile,path,lambda k,ex:k.instruments(ex),clock(),
                      payload["filters"],models,cache,investing if terms["side"]=="CE" else None)
        if p.scope!=scope:
            raise PermissionError("Account changed")
        rows,_ = p.scan(terms["side"],terms["contract"],lambda m:evidence(p,m,clock))
        if len(rows)!=1 or validate(p,rows[0],path,clock)!=terms:
            raise PermissionError("New review required")
        current,config = client(profile)
        if not entry_enabled() or config.get("KITE_CONFIRM_LIVE_ORDER")!="YES" or identity(current)!=account:
            raise PermissionError("Live approval or profile changed")
        if (clock()-parse_kite_timestamp(payload["at"])).total_seconds()>120:
            raise PermissionError("Review expired")

    broker = adapter_factory(kite,profile)
    if broker.paper_trading or broker.dry_run:
        raise PermissionError("Adapter mode mismatch")
    return broker.place_order(order, entry_check=final_check, expected_account=account)
