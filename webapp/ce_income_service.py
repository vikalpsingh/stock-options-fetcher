"""On-demand, profile-bound OPT-NCOME reads and eligibility checks."""
from ce_reservation import identity
from app_time import parse_kite_timestamp
from collections import defaultdict
from datetime import date, timedelta
from dataclasses import replace
from contextlib import closing
from math import log, sqrt, isfinite
from statistics import NormalDist

from ce_income import (coverage, call_capacity, obligations, pending, position_state, prices,
                       sessions, study, get_nse_market_session)
from income_cash_policy import assess, cash_state, dec, plan, stock_master, fresh
from income_cash_repository import Repository
from income.covered_call.config import COVERED_CALL_CONFIG, classify_income_symbol_category
from income.covered_call.models import CoveredCallInput
from income.covered_call.service import build_covered_call_recommendation
from income.covered_call.expiry_selector import select_monthly_expiry


def ce_roll_days(repo,scope,value=None):
    """Store the automatic research expiry preference per Kite account and profile."""
    if value is not None:
        if not value.isdecimal() or len(value)>2 or not 1<=int(value)<=31:
            raise ValueError("Choose a whole number from 1 to 31 days.")
        value = int(value)
    with closing(repo.connect()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS ce_roll_days(scope TEXT PRIMARY KEY, days INTEGER NOT NULL)")
        if value is not None:
            db.execute("INSERT OR REPLACE INTO ce_roll_days VALUES(?,?)",(scope,value))
        row = db.execute("SELECT days FROM ce_roll_days WHERE scope=?",(scope,)).fetchone()
        return row[0] if row else 10


def monthly_expiries(nfo, nse, today, side, roll_days=10):
    """Use the last listed stock expiry per month, including holiday shifts."""
    equities = {m["tradingsymbol"] for m in nse
                if m.get("exchange")=="NSE" and m.get("instrument_type")=="EQ"}
    months = {}
    for m in nfo:
        if (m.get("exchange")!="NFO" or m.get("name") not in equities
                or m.get("instrument_type") not in (("CE","PE") if side=="Positions" else (side,))):
            continue
        try:
            day = date.fromisoformat(str(m["expiry"])[:10])
        except (KeyError,ValueError):
            continue
        if day >= today:
            key = (day.year,day.month)
            months[key] = max(day,months.get(key,day))
    dates = sorted(months.values())
    if side=="CE":
        month = today.year*12+today.month
        current = months.get((today.year,today.month))
        if not current or (current-today).days < roll_days:
            month += 1
        return dates,next((d for d in dates if d.year*12+d.month==month),None)
    preferred = select_monthly_expiry([dict(expiry=d) for d in dates],as_of=today).expiry
    return dates,preferred


def reviewable_call(row):
    return not row["reasons"] and row["score"]>=75 and 0<row["lots"]<=row["max_lots"]


def growth_ideas(p, results, ranker, settings, rejected):
    """Use the selected research expiry while retaining the entry floor in scan."""
    research_config = replace(COVERED_CALL_CONFIG,min_opening_dte=1)
    active = {p.master[row["tradingsymbol"]]["name"] for row in p.positions+p.working
              if row["tradingsymbol"] in p.master and row["quantity"]}
    inputs = []
    by_code = {}
    for r in results:
        stock = r["stock"]
        c = r["cover"]
        changes = r["changes"]
        if not r["growth_candidate"]:
            continue
        core = r["category"]=="CORE"
        # Income Growth scores one lot. The desk separately checks the full selected
        # quantity against depth, both share balances and the configured coverage cap.
        recommendation = build_covered_call_recommendation(CoveredCallInput(
            symbol=stock, holding_qty=c["free"]+c["reserved"], existing_short_ce_qty=c["reserved"],
            lot_size=r["lot"], spot_price=r["cmp"], strike=r["strike"],
            expiry=date.fromisoformat(r["expiry"]), premium=r["bid"], user_max_lots=1,
            category=classify_income_symbol_category(stock,core=core),
            today_change_pct=changes[0],week_change_pct=changes[1],month_change_pct=changes[2]),
            as_of=p.now.date(),config=research_config)
        if recommendation.decision!="SELL_NOW" or recommendation.recommended_lots!=1:
            rejected.append((r["contract"],recommendation.explanation))
            continue
        by_code[r["contract"]] = r
        inputs.append(dict(stock=stock,holding_qty=c["free"],active_lot_size=r["lot"],
            requested_lots=1,cmp=r["cmp"],selected_ce_strike=r["strike"],expiry=r["expiry"],
            option_symbol=r["contract"],premium=r["bid"],sell_limit_price=r["bid"],
            delta=abs(r["delta"]),sell_pop=100*r["history"]["otm"],iv=100*r["iv"],
            oi=r["oi"],volume=r["volume"],bid_ask_spread_percent=100*(r["ask"]/r["bid"]-1),
            contract_valid=True,has_active_position=stock in active,core="Y" if core else "N",
            event_risk="GREEN" if r["events_verified"] else "AMBER",
            corporate_action_risk="GREEN" if r["events_verified"] else "CHECK",
            dte=r["dte"],average_buy_price=p.holdings.get(stock,{}).get("average_price"),
            week_return=changes[1],one_year_return=changes[3],
            target_exit_price=r["exit_floor"]))
    # Rank all strikes before limiting distinct underlyings to three.
    ranked, below, vetoed = ranker(inputs,settings,limit=len(inputs))
    for item in below+vetoed:
        rejected.append((item["option_symbol"],item.get("reject_reason") or "Below Top 3 score floor"))
    groups = {}
    # Keep Income Growth vetoes. Show reviewable candidates ahead of research,
    # then rank by net yield on one lot and break ties with the Growth score.
    for item in sorted(ranked,key=lambda item: (
            not reviewable_call(by_code[item["option_symbol"]]),
            -by_code[item["option_symbol"]]["net_yield"],-item["final_ce_score"])):
        row = by_code[item["option_symbol"]]
        row["growth_score"] = item["final_ce_score"]
        groups.setdefault(row["stock"],[]).append(row)
    return list(groups.values())[:3]



def position_pnl(row,state):
    """Kite net positions already include fills. Never count a working order again."""
    if state=="Open" and row.get("pnl") is not None:
        try:
            return dec(row["pnl"])
        except (ValueError,ArithmeticError,TypeError):
            return None
    return None


def exit_floor(cmp, fixed=0):
    return dec(fixed) if fixed else dec(cmp)*dec("1.10")


def preferences(repo, scope, change=None, *, changes=()):
    with closing(repo.connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS ce_ownership(
            scope TEXT, stock TEXT, category TEXT, approved INTEGER, floor TEXT,
            PRIMARY KEY(scope,stock))""")
        db.execute("""CREATE TABLE IF NOT EXISTS ce_lot_limits(
            scope TEXT, stock TEXT, lots INTEGER NOT NULL CHECK(lots BETWEEN 0 AND 4),
            PRIMARY KEY(scope,stock))""")
        for item in ([change] if change else changes):
            stock, category, approved, floor, *limits = item
            if category not in ("CORE","INCOME","EXIT READY") or dec(floor)<0:
                raise ValueError("Invalid preference")
            if limits:
                if str(limits[0]) not in ("0","1","2","3","4"):
                    raise ValueError("Invalid lot limit")
                db.execute("INSERT OR REPLACE INTO ce_lot_limits VALUES(?,?,?)",
                           (scope,stock,int(limits[0])))
            elif category=="EXIT READY" and not dec(floor):
                raise ValueError("Specify an exit floor")
            db.execute("INSERT OR REPLACE INTO ce_ownership VALUES(?,?,?,?,?)",
                       (scope,stock,category,int(approved),str(floor)))
        return {s:(c,bool(a),float(f),limit) for s,c,a,f,limit in db.execute(
            """SELECT stock,category,approved,floor,lots FROM ce_ownership
               LEFT JOIN ce_lot_limits USING(scope,stock) WHERE scope=?""",(scope,))}


def verification(facts, today, expiry):
    reasons = []
    if facts.get("adjusted") is not True:
        reasons.append("Adjusted history unverified")
    if facts.get("settlement") is not True:
        reasons.append("Broker delivery restrictions and deadline unverified")
    if facts.get("corporate_clear") is not True:
        reasons.append("Corporate actions unverified or restricted")
    if facts.get("events_clear") is not True or str(facts.get("events_through","")) < expiry:
        reasons.append("Event coverage incomplete")
    if facts.get("earnings"):
        days = (date.fromisoformat(facts["earnings"])-today).days
        if -2 <= days <= 7:
            reasons.append("Earnings veto")
    return reasons


def stock_trend(cmp, bars):
    changes = {}
    for label, n in (("Daily",1),("Weekly",5),("Monthly",21)):
        try:
            close = float(dec(bars[-n]["close"]))
            if close>0 and isfinite(close):
                changes[label] = (cmp/close-1)*100
        except (KeyError,IndexError,TypeError,ValueError,ArithmeticError):
            continue
    return changes


def short_pop(market, premium, side):
    """Risk-neutral probability of option seller profit at expiry, before costs."""
    try:
        premium = float(dec(premium))
        years = market["dte"]/365
        iv = market["iv"]
        if side not in ("CE","PE") or not 0<premium<market["strike"] or years<=0 or not 0<iv<5:
            return None
        direction = 1 if side=="CE" else -1
        d2 = (log(market["cmp"]/(market["strike"]+direction*premium))+(.065-iv*iv/2)*years)/(iv*sqrt(years))
        return NormalDist().cdf(-direction*d2) if isfinite(d2) else None
    except (KeyError,ValueError,ArithmeticError,TypeError):
        return None


def batch(kite, keys):
    keys = sorted(set(keys))
    out = {}
    for i in range(0,len(keys),200):
        out.update(kite.quote(keys[i:i+200]))
    return out


def investing_shares(rows, quote_key, aliases):
    """Read the Investing tab's combined inventory without fetching another account."""
    quantities = defaultdict(int)
    invalid = set()
    for row in rows:
        exchange, symbol = quote_key(str(row.get("code") or "")).split(":",1)
        if exchange=="BSE" and symbol.isdigit():
            symbol = aliases.get(symbol)
        if not symbol or exchange not in ("NSE","BSE"):
            continue
        try:
            qty = dec(row["quantity"])
            if qty < 0 or qty != int(qty):
                raise ValueError("Invalid share count")
            quantities[symbol] += int(qty)
        except (ValueError,ArithmeticError,KeyError,TypeError):
            invalid.add(symbol)
    return {s:q for s,q in quantities.items() if s not in invalid and q>0}


class Portfolio:
    def __init__(self, kite, profile, path, instruments, now, filters, models, cache, investing=None):
        self.kite, self.profile, self.now = kite, profile, now
        self.filters, self.models, self.cache = filters, models, cache
        self.account = identity(kite)
        self.scope = "Kite:"+profile+":"+self.account
        self.repo = Repository(path)
        self.config, self.watch, _ = self.repo.settings(profile)
        self.prefs = preferences(self.repo,self.scope)
        nfo, nse = (instruments(kite,ex) for ex in ("NFO","NSE"))
        self.eq = {m["tradingsymbol"]:m for m in nse if m["instrument_type"]=="EQ"}
        self.master = {m["tradingsymbol"]:m for m in nfo if m["exchange"]=="NFO"
                       and m["instrument_type"] in ("CE","PE")}
        self.chain = defaultdict(list)
        for m in self.master.values():
            if m["name"] in self.eq:
                self.chain[m["name"]].append(m)
        self.holdings = {}
        self.broker_holdings = list(kite.holdings())
        for h in self.broker_holdings:
            stock = h["tradingsymbol"]
            if stock in self.chain and h["exchange"]=="NSE":
                if stock in self.holdings:
                    raise ValueError("Ambiguous holding")
                self.holdings[stock] = h
        self.set_call_inventory(investing)
        self.orders = kite.orders()
        self.positions = kite.positions()["net"]
        self.cash = cash_state(kite.margins(),self.positions,self.orders,stock_master(nfo,nse),self.config)
        self.exposure = obligations(self.master,self.positions,self.orders)
        self.open = [p for p in self.positions if p["exchange"]=="NFO" and p["quantity"] < 0
                     and self.master.get(p["tradingsymbol"],{}).get("name") in self.chain]
        self.working = [o for o in self.orders if o["exchange"]=="NFO" and pending(o)
                        and o["tradingsymbol"] in self.master]

    def set_call_inventory(self, investing):
        self.combined = ({s:q for s,q in investing().items() if s in self.chain}
                         if investing is not None else None)
        self.call_stocks = set(self.holdings if self.combined is None else self.combined)

    def planning_cash(self, manual):
        """Never pass these planning assets into cash_state, plan or order validation."""
        liquid = [h for h in self.broker_holdings if h.get("tradingsymbol")=="LIQUIDCASE"
                  and h.get("exchange") in ("NSE","BSE")]
        units, value = 0, dec(0)
        try:
            if len(liquid)>1:
                raise ValueError("Ambiguous LIQUIDCASE balance")
            if liquid:
                h = liquid[0]
                units = coverage(h,self.exposure,1)["free"]
                if units:
                    price = dec(h["last_price"])
                    if price<=0:
                        raise ValueError("Unknown LIQUIDCASE price")
                    value = (units*price).quantize(dec("0.01"))
        except (ValueError,KeyError,TypeError,ArithmeticError):
            value = None
        external = sum(manual.values(),dec(0))
        broker = dec(self.cash["cash"]) if self.cash.get("cash") is not None else None
        # Delivery planning compares actual obligations with all three resources.
        # Execution still checks the broker-only reserve separately in pe_funding.
        required = dec(self.cash["reserve"]) if self.cash.get("reserve") is not None else None
        total = external+broker+value if broker is not None and value is not None else None
        available = deficit = deficit_pct = None
        if total is not None and required is not None:
            available = max(dec(0),total-required)
            deficit = max(dec(0),required-total)
            deficit_pct = 100*deficit/required if required else dec(0)
        return dict(manual=external,units=units,liquid=value,broker=broker,total=total,
                    available=available,delivery=required,deficit=deficit,deficit_pct=deficit_pct)

    def pe_funding(self, budget, strike=None, quantity=0):
        """Compare the full delivery requirement with both planning and verified cash."""
        reserve = self.cash.get("reserve")
        if reserve is None or budget["broker"] is None:
            return dict(required=None,cash_gap=None,planning_balance=None,blocked=True)
        delivery = dec(reserve)
        if strike is not None:
            if dec(strike)<=0 or quantity<=0:
                raise ValueError("Invalid delivery obligation")
            delivery += dec(strike)*quantity+dec(self.config["charges"])
        required = delivery+dec(self.config["buffer"])
        gap = max(dec(0),required-budget["broker"])
        balance = budget["total"]-delivery if budget["total"] is not None else None
        return dict(required=required,cash_gap=gap,planning_balance=balance,
                    blocked=balance is None or balance<0 or gap>0)

    def put_obligations(self):
        """Every expiry, including unfilled shares remaining on partial sales."""
        for label,rows in (("Open",self.open),("Pending",self.working)):
            for row in rows:
                code = row["tradingsymbol"]
                m = self.master[code]
                if m["instrument_type"]!="PE" or m["name"] not in self.chain:
                    continue
                if label=="Pending" and row["transaction_type"]!="SELL":
                    continue
                qty = -int(row["quantity"]) if label=="Open" else pending(row)
                yield dict(code=code,expiry=str(m["expiry"])[:10],strike=m["strike"],
                           pnl=position_pnl(row,label),
                           premium=row.get("average_price" if label=="Open" else "price"),
                           state=label,qty=qty,stock=m["name"],required=dec(m["strike"])*qty)

    def put_position_rows(self, clock):
        rows = list(self.put_obligations())
        self.option_snapshots(rows,clock)
        return rows

    def option_snapshots(self, rows, clock=None):
        """Display data only. Never feed closing prices or LTP into order validation."""
        if not rows:
            return
        stocks = {self.master[r["code"]]["name"] for r in rows}
        quotes = {}
        for keys in (["NSE:"+s for s in stocks],["NFO:"+r["code"] for r in rows]):
            try:
                quotes.update(batch(self.kite,keys))
            except Exception:
                # An option quote outage must not suppress underlying prices or cash obligations.
                continue
        now = clock() if clock else self.now
        session = get_nse_market_session(now)
        closed = session["status"]=="MARKET_CLOSED"
        expected = session["last_trading_date"] if closed else now.date().isoformat()
        if not expected:
            return

        def matching(q,instrument):
            if int(q["instrument_token"])!=int(instrument["instrument_token"]):
                return False
            if not closed:
                return fresh(q,now,30)
            stamp = parse_kite_timestamp(q["timestamp"])
            return stamp<=now and stamp.date().isoformat()==expected

        snapshots = {}
        for stock in stocks:
            try:
                spot = quotes["NSE:"+stock]
                if not matching(spot,self.eq[stock]):
                    continue
                cmp = float(dec(spot["last_price"]))
                if not isfinite(cmp) or cmp<=0:
                    continue
            except (KeyError,TypeError,ValueError,ArithmeticError):
                continue
            asof = date.fromisoformat(expected)
            try:
                bars = self.history(stock,asof)
                trend = stock_trend(cmp,bars)
            except Exception:
                trend = {}
            if "Daily" not in trend:
                trend.update(stock_trend(cmp,[spot.get("ohlc",{})]))
            snapshots[stock] = dict(cmp=cmp,trend=trend,stock=stock,
                                    asof=expected,closed=closed)
        for r in rows:
            m = self.master[r["code"]]
            stock = m["name"]
            if stock not in snapshots:
                continue
            r.update(snapshots[stock])
            side = m["instrument_type"]
            strike = float(m["strike"])
            r["otm"] = 100*(strike/r["cmp"]-1)*(1 if side=="CE" else -1)
            try:
                option = quotes["NFO:"+r["code"]]
                if not matching(option,m):
                    continue
                days = (date.fromisoformat(r["expiry"])-date.fromisoformat(expected)).days
                if days<=0:
                    continue
                depth = option.get("depth") or {}
                bid = (depth.get("buy") or [{}])[0].get("price") or 0
                ask = (depth.get("sell") or [{}])[0].get("price") or 0
                if 0<bid<=ask:
                    price = (bid+ask)/2
                    source = "mid"
                else:
                    trade = parse_kite_timestamp(option["last_trade_time"])
                    if trade>now or trade.date().isoformat()!=expected:
                        continue
                    price = float(dec(option["last_price"]))
                    if price<=0:
                        continue
                    source = "last trade"
                iv = self.models[0](price,r["cmp"],strike,days/365,.065,side)
                market = dict(cmp=r["cmp"],strike=strike,dte=days,iv=iv)
                r.update(pop=short_pop(market,r["premium"],side),iv_source=source)
            except Exception:
                # Missing volatility affects POP alone.
                continue

    def listed_put_stocks(self):
        today = self.now.date().isoformat()
        return {s for s,contracts in self.chain.items() if any(
            m["instrument_type"]=="PE" and str(m.get("expiry") or "")[:10]>=today
            for m in contracts)}

    def save_put_approvals(self, form):
        listed = self.listed_put_stocks()
        displayed = form.get("pe_row",[])
        action = form["pe_save"][0]
        stocks = (displayed if action=="all" else form.get("pe_pick",[]) if action=="selected"
                  else [action.removeprefix("row:")] if action.startswith("row:") else [])
        if not stocks or not set(stocks)<=set(displayed)<=listed:
            raise ValueError("Invalid stock selection")
        approved = set(form.get("pe_approved",[]))
        changes = []
        for stock in stocks:
            values = form.get("pe_price_"+stock,[""])
            price = values[0].strip()
            if len(values)!=1 or (not price and stock in approved):
                raise ValueError("A purchase ceiling is required for approval")
            changes.append((stock,stock in approved,price))
        self.repo.watch_many(self.profile,changes,listed)
        self.watch = self.repo.settings(self.profile)[1]
        return len(changes)

    def stock_prices(self, clock, stocks=None):
        """Display quotes for listed stocks, including stocks absent from Kite holdings."""
        stocks = self.call_stocks if stocks is None else stocks
        try:
            quotes = batch(self.kite,["NSE:"+s for s in stocks])
        except Exception:
            return {}
        now = clock() if clock else self.now
        session = get_nse_market_session(now)
        out = {}
        for stock in stocks:
            try:
                q = quotes["NSE:"+stock]
                if int(q["instrument_token"])!=int(self.eq[stock]["instrument_token"]):
                    continue
                if not fresh(q,now,30):
                    stamp = parse_kite_timestamp(q["timestamp"])
                    if (session["status"]!="MARKET_CLOSED" or stamp>now or
                            stamp.date().isoformat()!=session["last_trading_date"]):
                        continue
                value = dec(q["last_price"])
                if value>0:
                    out[stock] = value
            except (ValueError,ArithmeticError,KeyError,TypeError):
                continue
        return out

    def lot_limit(self, stock):
        return self.prefs.get(stock,(None,None,None,None))[3]

    def order_cap(self, stock):
        if self.filters.get("auto_cap"):
            return self.lot_limit(stock) or self.filters["quantity"]
        return self.filters["lots"]

    def cover(self, stock, lot):
        category = self.prefs.get(stock,("CORE",))[0]
        return coverage(self.holdings[stock], self.exposure, lot,
                        min(self.filters["coverage"],25 if category=="CORE" else 100),
                        self.order_cap(stock))

    def delivery_balance(self, stock, lot):
        """Report obligations even when the last share was sold externally."""
        short,calls,_ = self.exposure
        required = short[stock] + calls[stock]
        holding = self.holdings.get(stock)
        if holding is None:
            return dict(owned=0,eligible=0,reserved=required,free=0,available=0,allowed=0,
                        breach=required>0)
        try:
            return self.cover(stock,lot)
        except (ValueError,KeyError,TypeError,ArithmeticError):
            return dict(owned=holding.get("quantity"),eligible=None,reserved=required,free=None,
                        available=0,allowed=0,breach=required>0)

    def call_balance(self, stock, lot):
        balance = self._call_balance(stock,lot)
        limit = self.lot_limit(stock)
        if limit is not None:
            # Count open and unfilled calls across expiries in shares, including partial lots.
            remaining = max(0,limit*lot-balance["reserved"])//lot
            balance["allowed"] = min(balance["allowed"],remaining)
            if "planned" in balance:
                balance["planned"] = min(balance["planned"],remaining)
        return balance

    def _call_balance(self, stock, lot):
        delivery = self.delivery_balance(stock,lot)
        if self.combined is None:
            return delivery
        # Investing already includes the active account. Never add Kite quantity to it.
        owned = self.combined.get(stock,0)
        eligible = max(0,owned-self.exposure[2][stock])
        reserved = delivery["reserved"]
        category = self.prefs.get(stock,("CORE",))[0]
        free, planned = call_capacity(stock,eligible,reserved,lot,
            min(self.filters["coverage"],25 if category=="CORE" else 100),self.order_cap(stock))
        return dict(owned=owned,eligible=eligible,reserved=reserved,free=free,available=free//lot,
                    planned=planned,delivery=delivery["eligible"],delivery_free=delivery["free"],
                    allowed=min(planned,delivery["allowed"]),breach=reserved>eligible or delivery["breach"])

    def call_breaches(self):
        short,calls,_ = self.exposure
        return [stock for stock in sorted(set(short)|set(calls))
                if stock in self.chain and self.call_balance(stock,1)["breach"]]

    def call_rows(self):
        contracts = defaultdict(list)
        for state,rows in (("Open",self.open),("Pending",self.working)):
            for row in rows:
                code = row["tradingsymbol"]
                m = self.master[code]
                if m["instrument_type"]!="CE" or m["name"] not in self.chain:
                    continue
                if state=="Pending" and row["transaction_type"]!="SELL":
                    continue
                qty = -int(row["quantity"]) if state=="Open" else pending(row)
                contracts[m["name"]].append(dict(code=code,state=state,qty=qty,pnl=position_pnl(row,state),
                    premium=row.get("average_price" if state=="Open" else "price"),
                    strike=m["strike"],expiry=str(m["expiry"])[:10]))
        rows = []
        for stock in sorted(self.call_stocks|set(contracts)):
            # Combine obligations in shares. New lots use only the selected expiry.
            sizes = {int(m["lot_size"]) for m in self.chain[stock]
                     if m["instrument_type"]=="CE" and str(m["expiry"])[:10]==self.filters["expiry"]
                     and m.get("lot_size")}
            lot = next(iter(sizes)) if len(sizes)==1 and min(sizes)>0 else None
            balance = self.call_balance(stock,lot or 1)
            if not lot:
                balance.update(available=None,allowed=0)
            rows.append(dict(stock=stock,contracts=contracts[stock],lot=lot,**balance))
        return sorted(rows,key=lambda r:(not r["breach"],not r["reserved"],r["stock"]))

    def monitor(self):
        rows = []
        keys = []
        for p in self.open:
            code = p["tradingsymbol"]
            keys.extend(("NFO:"+code,"NSE:"+self.master[code]["name"]))
        try:
            quotes = batch(self.kite,keys)
        except Exception:
            quotes = {}
        for p in self.open:
            code = p["tradingsymbol"]
            m = self.master[code]
            stock, side = m["name"],m["instrument_type"]
            qty, entry = -p["quantity"],p["average_price"]
            expiry = str(m["expiry"])[:10]
            if self.filters["expiry"] and expiry != self.filters["expiry"]:
                continue
            breach = None
            market, remaining = {}, None
            try:
                if side=="CE":
                    breach = self.cover(stock,m["lot_size"])["breach"]
                elif self.cash["remaining"] is not None:
                    breach = dec(self.cash["shortfall"]) > 0
            except (KeyError,ValueError,TypeError):
                pass
            try:
                remaining = sessions(self.now,date.fromisoformat(expiry))
                market = prices(m,quotes["NFO:"+code],quotes["NSE:"+stock],self.now,*self.models[:2],qty)
            except (ValueError,KeyError,TypeError,IndexError,ArithmeticError):
                pass
            ask = market.get("ask")
            status = position_state(breach,remaining,entry,ask,market.get("delta"),market.get("otm"),
                                    side,self.filters["delta"])
            if breach is None:
                status = "DATA STALE"
            closing = any(o["tradingsymbol"]==code and o["transaction_type"]=="BUY" for o in self.working)
            rows.append(dict(contract=code,stock=stock,expiry=expiry,side=side,quantity=qty,
                             lots=qty/m["lot_size"],strike=m["strike"],entry=entry,market=market,
                             capture=100*(1-ask/entry) if ask and entry else None,
                             realized=p.get("realised"),unrealized=(entry-ask)*qty if ask else None,
                             remaining=remaining,breach=breach,status=status,closing=closing))
        return rows

    def roll_choices(self, row):
        return sorted((m for m in self.chain[row["stock"]]
                       if m["instrument_type"] == row["side"]
                       and str(m["expiry"])[:10] > row["expiry"]
                       and int(m["lot_size"]) > 0 and row["quantity"] % int(m["lot_size"]) == 0),
                      key=lambda m:(str(m["expiry"]),abs(float(m["strike"])-float(row["strike"]))))

    def roll_estimate(self, row, target):
        """Read-only comparison for equal share quantities. No release of old backing."""
        if row["closing"] or row["breach"] is not False or not row["market"]:
            raise PermissionError("Reconcile or restore coverage first")
        m = next(m for m in self.roll_choices(row) if m["tradingsymbol"] == target)
        stock = "NSE:"+row["stock"]
        old, new = "NFO:"+row["contract"], "NFO:"+target
        quotes = batch(self.kite,[stock,old,new])
        qty = row["quantity"]
        close, replacement = [prices(self.master[key[4:]],quotes[key],quotes[stock],self.now,
                                     *self.models[:2],qty) for key in (old,new)]
        debit, credit = close["ask"]*qty, replacement["bid"]*qty
        return dict(close=debit, premium=credit, difference=credit-debit, expiry=replacement["expiry"],
                    strike=replacement["strike"], delta_change=abs(replacement["delta"])-abs(close["delta"]),
                    delivery=qty if row["side"]=="CE" else qty*replacement["strike"])

    def history(self, stock, asof=None):
        token = self.eq[stock]["instrument_token"]
        today = asof or self.now.date()
        rows = self.cache(f"ce:{self.scope}:{stock}:{token}:day:{today}",
            lambda:self.kite.historical_data(token,today-timedelta(days=731),today-timedelta(days=1),"day"),3600)
        dates = [str(b["date"])[:10] for b in rows]
        reference = self.now.replace(year=today.year,month=today.month,day=today.day,hour=11) if asof else self.now
        if not dates or dates != sorted(set(dates)) or dates[-1] != get_nse_market_session(reference)["last_trading_date"]:
            raise ValueError("History stale")
        return rows

    def scan(self, side, selected="", evidence=None, *, sizes=None, progress=None):
        """Evidence is a trusted server dependency, never populated from form fields."""
        f = self.filters
        stocks = set(self.holdings)
        breaches = []
        if side=="CE":
            stocks = self.call_stocks
            if sizes is not None and not selected:
                stocks = stocks.intersection(sizes)
            breaches = self.call_breaches()
            if breaches and selected:
                return [],[(stock,"CE SELL blocked until existing call coverage is restored") for stock in breaches]
        if side=="PE":
            approved = {s for s,a in self.watch.items() if a.get("approved") and a.get("ceiling")}
            stocks = approved if f["watch"] else stocks & approved
            if not selected:
                # One lot per underlying. Existing or working puts already use that slot.
                stocks -= set(self.cash["blocked"])
        if selected:
            m = self.master[selected]
            if m["instrument_type"] != side or m["name"] not in stocks:
                raise PermissionError("Selection changed")
            stocks = {m["name"]}
        spots = batch(self.kite,["NSE:"+s for s in stocks])
        rejected, chosen, results, puts = [], [], [], []
        for stock in sorted(stocks):
            if stock in breaches:
                rejected.append((stock,"Insufficient coverage for existing calls"))
                continue
            try:
                spot = float(dec(spots["NSE:"+stock]["last_price"]))
                floor = exit_floor(spot,self.prefs.get(stock,("CORE",False,0,None))[2]) if side=="CE" else None
                group = []
                capacities = {}
                for m in self.chain[stock]:
                    expiry = str(m["expiry"])[:10]
                    days = (date.fromisoformat(expiry)-self.now.date()).days
                    if m["instrument_type"] != side or (selected and m["tradingsymbol"]!=selected):
                        continue
                    if (f["expiry"] and expiry!=f["expiry"]) or not (1 <= days <= 90):
                        continue
                    if not f["expiry"] and not 21 <= days <= 35:
                        continue
                    if side=="PE" and days < 25:
                        continue
                    if side=="CE" and not selected:
                        lot = int(m["lot_size"])
                        if lot not in capacities:
                            capacities[lot] = self.call_balance(stock,lot)
                        capacity = capacities[lot]
                        if not capacity.get("planned",capacity["allowed"]):
                            continue
                    if floor is not None and dec(m["strike"])<floor:
                        continue
                    distance = (float(m["strike"])/spot-1)*100*(1 if side=="CE" else -1)
                    if distance+1e-9 >= max(f["otm"],5 if days<=14 else 10):
                        group.append((abs(days-28),distance,m))
                if not group:
                    rejected.append((stock,"No covered lot or qualifying strike at this expiry, floor and OTM" if side=="CE" else "No listed strike meets expiry and distance filters"))
                    continue
                chosen.extend(x[2] for x in sorted(group,key=lambda x:x[:2])[:8 if side=="PE" else None])
            except (KeyError,TypeError,ArithmeticError,ValueError):
                rejected.append((stock,"Missing spot or contract data"))
        if progress and chosen:
            progress(f"Loading quotes for {len(chosen)} {side} contracts")
        quotes = batch(self.kite,["NFO:"+m["tradingsymbol"] for m in chosen])
        stock_count = len({m["name"] for m in chosen})
        histories = {}
        for m in chosen:
            code, stock = m["tradingsymbol"], m["name"]
            lot = int(m["lot_size"])
            category, approved, fixed, limit = self.prefs.get(stock,("CORE",False,0,None))
            try:
                cover = self.call_balance(stock,lot) if side=="CE" else None
                lots = f["quantity"]
                if side=="CE" and limit is not None and sizes is None and not selected:
                    # A combined portfolio can support a research estimate even when
                    # the active account cannot deliver. Never use this for a review.
                    lots = cover["allowed"] or cover.get("planned",0)
                    if not lots:
                        rejected.append((code,"No full lots within the saved allowance and delivery limits"))
                        continue
                if side=="CE" and sizes is not None and not selected:
                    lots = sizes[stock]
                    if not 1<=lots<=cover["allowed"] or breaches:
                        rejected.append((code,"Selected lot count no longer covered"))
                        continue
                if cover and (lots > cover.get("planned",cover["allowed"]) or cover["free"] is None or lot*lots > cover["free"]):
                    rejected.append((code,"Insufficient eligible shares under coverage cap"))
                    continue
                if side=="PE" and lots!=1:
                    rejected.append((code,"INCOME supports one funded lot per stock"))
                    continue
                q, spot = quotes["NFO:"+code], spots["NSE:"+stock]
                if int(spot["instrument_token"]) != int(self.eq[stock]["instrument_token"]):
                    raise ValueError("Underlying changed")
                market = prices(m,q,spot,self.now,*self.models[:2],lot*lots)
                horizon = sessions(self.now,date.fromisoformat(market["expiry"]))
                if stock not in histories:
                    if progress:
                        progress(f"Calculating {side} income and risk for stock {len(histories)+1} of {stock_count}")
                    histories[stock] = self.history(stock)
                bars = histories[stock]
                r = study(m,market,q,bars,horizon,self.models[2],self.config,f,category,lots)
                r.update(spot_timestamp=str(spot["timestamp"]),contract=code,token=m["instrument_token"],stock=stock,category=category,
                         cover=cover,side=side,lot=lot,lots=lots,sessions=horizon)
                r.update(trend=stock_trend(r["cmp"],bars),pop=short_pop(r,r["bid"],side))
                depth = min(int(q["depth"][k][0]["quantity"]) for k in ("buy","sell"))
                r["max_lots"] = min(cover["allowed"],cover["free"]//lot,depth//lot) if cover else 0
                reasons = r["reasons"]
                technical_ok = not reasons and r["score"]>=75
                facts = evidence(m) if evidence else {}
                checks = verification(facts,self.now.date(),market["expiry"])
                if side=="CE":
                    # Missing evidence permits research display only. Explicit vetoes stay excluded.
                    floor = exit_floor(market["cmp"],fixed)
                    r.update(exit_floor=float(floor),lot_value=lot*market["cmp"],lot_net=r["net"]/lots,
                             oi=q["oi"],volume=q["volume"],events_verified=not checks,
                             changes=[100*(market["cmp"]/float(bars[-n]["close"])-1) for n in (1,5,21,250)],
                             growth_candidate=not reasons and dec(market["strike"])>=floor and (not facts or not checks))
                    if breaches:
                        r["max_lots"] = 0
                        reasons.append("Research only until existing call coverage is restored")
                    if r["dte"] < COVERED_CALL_CONFIG.min_opening_dte:
                        reasons.append(f"Income Growth entry requires {COVERED_CALL_CONFIG.min_opening_dte} DTE")
                    if lots > cover["allowed"]:
                        reasons.append("Active account lacks eligible shares under its delivery limits")
                reasons.extend(checks)
                if not get_nse_market_session(self.now)["new_entries_allowed"]:
                    reasons.append("Exchange session closed")
                if side=="CE":
                    if not approved or dec(market["strike"]) < floor:
                        reasons.append("Delivery approval or exit floor")
                else:

                    put = assess(m,q,spot,self.watch[stock],facts,self.now,self.config)
                    reasons.extend(put["reasons"])
                    put["eligible"] = not reasons
                    if not selected and technical_ok and not facts:
                        # Research only. Keep every verification failure on the order result.
                        research = assess(m,q,spot,self.watch[stock],facts,self.now,self.config,manual_review=True)
                        if research["eligible"]:
                            put = dict(research, research_only=True)
                    if selected or technical_ok:
                        puts.append(put)
                if selected:
                    order = dict(exchange="NFO",tradingsymbol=code,transaction_type="SELL",
                                 variety="regular",product="NRML",order_type="LIMIT",
                                 quantity=lot*lots,price=r["bid"])
                    if len(self.models)>3 and self.models[3]:
                        price_check = self.models[3](dict(order,tick_size=m["tick_size"]),q)
                        r["price_checked"] = (price_check.get("ok") is True
                            and dec(price_check["price"]) == dec(r["bid"])
                            and not price_check.get("auto_adjusted"))
                        if not r["price_checked"]:
                            reasons.append("Limit price outside safe range")
                    margin = self.kite.basket_order_margins([order])["initial"]["total"]
                    r["margin"] = margin
                    if self.cash.get("margin") is None or not 0 < dec(margin) <= dec(self.cash["margin"]):
                        reasons.append("Margin unavailable or insufficient")
                results.append(r)
            except (KeyError,TypeError,ValueError,IndexError,ArithmeticError):
                rejected.append((code,"Coverage, calendar, history, depth, identity or fresh prices unavailable"))
        if side=="PE" and progress and not selected:
            progress("Ranking cash-secured puts and checking shared cash and concentration limits")
        # Prioritize fully verified contracts before research, sharing one cash budget.
        for put in puts:
            if put["eligible"]:
                put["rank"] = [not put.get("research_only")] + list(put["rank"])
        funded = {item["contract"]:item for item in plan(puts,self.cash,self.config,idea_limit=3)[1]}
        if side=="PE":
            budget = self.planning_cash(self.repo.ops_cash(self.scope))
        for r in results:
            if side=="PE":
                funding = self.pe_funding(budget,r["strike"],r["quantity"])
                r.update(funding)
                if funding["blocked"]:
                    r["reasons"].append("PE SELL blocked: insufficient or unverified delivery funds")
                if not funding["blocked"] and r["contract"] in funded:
                    r["max_lots"] = 1  # INCOME permits one funded lot per stock.
            if side=="PE" and r["contract"] not in funded:
                r["reasons"].append("INCOME funding or concentration checks incomplete")
            if r["reasons"]:
                r["action"] = "BLOCKED"
                rejected.append((r["contract"],", ".join(dict.fromkeys(r["reasons"]))))
        results.sort(key=lambda r:(bool(r["reasons"]),-r["score"],r["contract"]))
        return results,rejected


def ticket(result):
    """Freeze only server-calculated fields. A quote or contract change needs a new review."""
    if result["reasons"] or result["score"] < 75 or not result.get("margin"):
        raise PermissionError("Incomplete or blocked review")
    return {k:result[k] for k in ("contract","token","side","expiry","strike","lot","lots",
                                   "quantity","bid","margin","net","category","backing")}


def paper_review(portfolio, result):
    return portfolio.repo.review("paper:"+portfolio.scope, ticket(result))


def confirm_paper(repo, scope, key, acknowledged, reload_portfolio, evidence, adapter):
    """Exercise the existing paper adapter only. Never submit to a live account."""
    from kite_broker_adapter import KiteBrokerAdapter
    if acknowledged is not True or type(adapter) is not KiteBrokerAdapter or not adapter.paper_trading:
        raise PermissionError("Confirmed paper order required")
    reviewed = repo.claim("paper:"+scope,key)
    portfolio = reload_portfolio()
    if portfolio.scope != scope:
        raise PermissionError("Account changed")
    rows, _ = portfolio.scan(reviewed["side"],reviewed["contract"],evidence)
    if len(rows)!=1 or ticket(rows[0])!=reviewed:
        raise PermissionError("Review changed")
    order = dict(exchange="NFO",tradingsymbol=reviewed["contract"],quantity=reviewed["quantity"],
                 price=reviewed["bid"],transaction_type="SELL",product="NRML",order_type="LIMIT",
                 variety="regular",validity="DAY",tag="CEINCOME")
    # Never allow paper orders to occupy live INCOME reservations.
    account = "paper:"+portfolio.account
    repo.reserve_submission(account,reviewed,dict(symbol=order["tradingsymbol"],quantity=order["quantity"]))
    # A timeout retains the reservation. No automatic retry.
    result = adapter.place_order(order)
    repo.record_order(account,result)
    return result
