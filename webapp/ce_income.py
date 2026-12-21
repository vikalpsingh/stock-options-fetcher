"""Portfolio-backed research. No broker writes or background tasks."""
from collections import Counter
from dataclasses import replace
from chart_data import ema
from nifty_options_engine.directional_trend import wilder
from income.covered_call.capacity import calculate_covered_call_capacity
from income.covered_call.config import COVERED_CALL_CONFIG
from income.covered_call.regime import classify_stock_regime
from datetime import date, timedelta
from math import ceil, isfinite, log, sqrt
from statistics import NormalDist, stdev

from income_cash_policy import dec, fresh
from nifty_options_engine.market_session import get_nse_market_session
from risk_engine import evaluate_ce_sell_risk

TERMINAL = {"COMPLETE", "CANCELLED", "REJECTED"}


def pending(order):
    if order["status"] in TERMINAL:
        return 0
    remaining = int(order["quantity"]) - int(order["filled_quantity"])
    if remaining < 0 or remaining < int(order.get("pending_quantity", 0)):
        raise ValueError("Inconsistent order quantities")
    return remaining


def obligations(master, positions, orders):
    """Net short positions own the filled portion. Never credit working buys."""
    short, calls, equity = Counter(), Counter(), Counter()
    for rows, working in ((positions, False), (orders, True)):
        for row in rows:
            if working and row["transaction_type"] != "SELL":
                continue
            qty = pending(row) if working else max(0, -int(row["quantity"]))
            if not qty:
                continue
            code = row["tradingsymbol"]
            if row["exchange"] in ("NSE", "BSE"):
                if working:
                    equity[code] += qty
            elif row["exchange"] in ("NFO", "BFO") and code.endswith("CE"):
                if code not in master:
                    raise ValueError("Unresolved short call")
                target = calls if working else short
                target[master[code]["name"]] += qty
    return short, calls, equity


def coverage(holding, exposures, lot, percent=50, maximum=4):
    if lot <= 0 or not 0 <= percent <= 100 or not 1 <= maximum <= 4:
        raise ValueError("Invalid coverage limits")
    stock = holding["tradingsymbol"]
    # Kite quantity is the DEMAT balance. T1 shares are never added. Bound
    # by overnight balance less executed sales so a net balance isn't debited twice.
    opening, used = int(holding["opening_quantity"]), int(holding["used_quantity"])
    owned = int(holding["quantity"])
    if min(opening, used, owned) < 0 or holding.get("discrepancy") is not False:
        raise ValueError("Ownership unavailable")
    settled = max(0, min(owned, opening - used))
    pledged = int(holding["collateral_quantity"])
    restricted = int(holding.get("restricted_quantity", 0))
    if min(settled, pledged, restricted) < 0 or holding.get("mtf", {}).get("quantity"):
        raise ValueError("Ownership restrictions unknown")
    short, calls, equity = (x[stock] for x in exposures)
    # Only the unfilled part of working sells remains to be deducted.
    deliverable = max(0, settled - pledged - restricted)
    equity_reserved = equity
    eligible = max(0, deliverable - equity_reserved)
    reserved = short + calls
    free, allowed = call_capacity(stock, eligible, reserved, lot, percent, maximum)
    return dict(owned=owned, settled=settled, eligible=eligible, pledged=pledged, restricted=restricted,
                deliverable=deliverable, short=short, pending_calls=calls,
                pending_equity=equity, equity_reserved=equity_reserved, reserved=reserved,
                free=free, available=free // lot, allowed=allowed, breach=reserved > eligible)


def call_capacity(stock, eligible, reserved, lot, percent, maximum):
    # Only this desk uses the explicitly chosen percentage and 1–4 lot cap.
    rule = replace(COVERED_CALL_CONFIG.category_rules["NORMAL"],
                   max_total_covered_pct=percent, max_recommended_lots=maximum)
    capacity = calculate_covered_call_capacity(
        symbol=stock, holding_qty=eligible, lot_size=lot, existing_short_ce_qty=reserved,
        user_max_lots=maximum, config=replace(COVERED_CALL_CONFIG, category_rules={"NORMAL":rule}))
    free, allowed = capacity.unencumbered_shares, capacity.recommended_lots
    return free, allowed


def sessions(now, expiry):
    days = (expiry - now.date()).days
    if days < 0 or days > 370:
        raise ValueError("Expiry outside calendar")
    count = 0
    for i in range(1, days + 1):
        session = get_nse_market_session(now + timedelta(days=i))
        if session["status"] == "SESSION_UNKNOWN":
            raise ValueError("Exchange calendar unavailable")
        if session["open_time"]:
            count += 1
        elif i == days:
            raise ValueError("Expiry is not a trading session")
    return count


def distribution(rows, horizon, ratio, side):
    """Disjoint close-to-close windows, anchored at latest completed close."""
    if horizon < 1 or ratio <= 0:
        raise ValueError("Invalid horizon")
    terminal, highs, lows = [], [], []
    for end in range(len(rows)-1, horizon-1, -horizon):
        base = float(rows[end-horizon]["close"])
        chunk = rows[end-horizon+1:end+1]
        terminal.append(float(rows[end]["close"])/base)
        highs.append(max(float(c["high"]) for c in chunk)/base)
        lows.append(min(float(c["low"]) for c in chunk)/base)
    n = len(terminal)
    if n < 15:
        raise ValueError("Insufficient history")
    ce = side == "CE"
    def pct(values, p):
        return round(100*(sorted(values)[ceil(p*n)-1]-1), 2)
    return dict(samples=n, confidence="moderate" if n >= 25 else "limited",
                upside=[pct(highs, p) for p in (.8, .9, .95)],
                downside=[pct(lows, p) for p in (.2, .1, .05)],
                otm=sum(x < ratio if ce else x > ratio for x in terminal)/n,
                touch=sum(x >= ratio if ce else x <= ratio for x in (highs if ce else lows))/n)


def rank(prob, net_yield, technical, distance, spread, iv_ratio, alignment):
    """Full points at 100% OTM, 1% net yield, full technical confirmation,
    1.5x historical p90 excursion, zero spread (zero points at 5%),
    IV / realized volatility of 1.5, and full portfolio alignment respectively.
    """
    values = (prob, net_yield, technical, distance/1.5, 1-spread/.05, iv_ratio/1.5, alignment)
    if not all(isfinite(x) for x in values):
        raise ValueError("Incomplete score")
    score = round(sum(w*min(1, max(0, v)) for w,v in zip((25,20,15,15,10,10,5), values)))
    return score, ("HIGH PRIORITY" if score >= 85 else "ELIGIBLE" if score >= 75
                   else "WATCH" if score >= 65 else "AVOID")


def prices(m, quote, spot, now, iv_fn, greeks, quantity):
    if not fresh(quote, now, 30) or not fresh(spot, now, 30):
        raise ValueError("Stale market data")
    if int(quote["instrument_token"]) != int(m["instrument_token"]):
        raise ValueError("Contract changed")
    bidrow, askrow = (quote["depth"][key][0] for key in ("buy","sell"))
    bid, ask, tick = map(dec, (bidrow["price"], askrow["price"], m["tick_size"]))
    if (tick <= 0 or bid <= 0 or ask < bid or bid % tick or ask % tick or
            min(int(bidrow["quantity"]), int(askrow["quantity"])) < quantity):
        raise ValueError("Invalid tick, price or depth")
    cmp, strike = float(dec(spot["last_price"])), float(dec(m["strike"]))
    days = (date.fromisoformat(str(m["expiry"])[:10])-now.date()).days
    years = max(1,days)/365
    side = m["instrument_type"]
    iv = iv_fn(float(bid+ask)/2,cmp,strike,years,.065,side)
    if not iv or not 0 < iv < 5:
        raise ValueError("IV unavailable")
    delta = greeks(cmp,strike,years,.065,iv,side)["delta"]
    if not 0 < abs(delta) <= 1:
        raise ValueError("Delta unavailable")
    d2 = (log(cmp/strike)+(.065-iv*iv/2)*years)/(iv*sqrt(years))
    return dict(bid=float(bid), ask=float(ask), cmp=cmp, strike=strike, dte=days,
                expiry=str(m["expiry"])[:10], delta=delta, iv=iv, timestamp=str(quote["timestamp"]),
                model_otm=NormalDist().cdf(-d2 if side=="CE" else d2),
                otm=(strike/cmp-1)*100*(1 if side=="CE" else -1))


def study(m, market, quote, bars, horizon, rsi_fn, config, filters, category, lots):
    side = m["instrument_type"]
    ce = side == "CE"
    spot, strike = market["cmp"], market["strike"]
    if len(bars) < 250 or horizon <= 5:
        raise ValueError("Insufficient history or too near expiry")
    closes = [float(dec(b["close"])) for b in bars]
    high = max(float(b["high"]) for b in bars[-20:])
    rsi = rsi_fn(closes)
    if rsi is None:
        raise ValueError("Missing RSI")
    regime, _ = classify_stock_regime(today_change_pct=(spot/closes[-1]-1)*100,
        week_change_pct=(spot/closes[-5]-1)*100,month_change_pct=(spot/closes[-21]-1)*100)
    ranges = [max(float(b["high"]),prev)-min(float(b["low"]),prev)
              for b,prev in zip(bars[1:],closes)]
    volumes = [float(dec(b["volume"])) for b in bars[-20:]]
    tech = dict(close=spot, rsi=rsi, high_20d=high,
                high_52w=max(float(b["high"]) for b in bars[-250:]),
                ema20=ema(closes,20)[-1], ema50=ema(closes,50)[-1],
                sma50=sum(closes[-50:])/50, sma200=sum(closes[-200:])/200,
                atr14=wilder(ranges,14)[-1],volume=volumes[-1],avg_volume_20d=sum(volumes)/20)
    hist = distribution(bars,horizon,strike/spot,side)
    qty = lots * int(m["lot_size"])
    backing = qty * (spot if ce else strike)
    gross = market["bid"] * qty
    net = gross - float(dec(config["charges"]))*lots
    net_yield = net/backing*100
    spread = market["ask"]/market["bid"]-1
    move = abs(hist["upside" if ce else "downside"][1])
    core = ce and category == "CORE"
    reasons = []
    if market["otm"] < max(filters["otm"], 5 if market["dte"] <= 14 else 10, 12 if core else 0, move):
        reasons.append("OTM / historical excursion limit")
    if abs(market["delta"]) > min(filters["delta"], .20 if core or not ce else .30):
        reasons.append("Delta cap")
    if net_yield < max(filters["yield"], float(config["min_yield_pct"])):
        reasons.append("Net yield floor")
    if (spread*100 > min(5,float(config["spread_pct"])) or dec(quote["oi"]) < dec(config["min_oi"])
            or dec(quote["volume"]) < dec(config["min_volume"])):
        reasons.append("Liquidity")
    if ce:
        reasons.extend(evaluate_ce_sell_risk(dict(strike=strike,delta=market["delta"],premium_yield_pct=net_yield),
            technical_data=tech))
        if strike <= max(high,spot+2*tech["atr14"]) or spot > high or regime=="BREAKOUT_RISK":
            reasons.append("Resistance or breakout risk")
    elif regime=="WEAK_OR_PANIC" or (spot < tech["sma50"] and rsi < 35):
        reasons.append("Downtrend")
    quality = ((int(spot > closes[-1])+int(rsi > 60)+int(spot >= .95*high))/3 if ce
               else (int(spot < closes[-1])+int(40 <= rsi <= 55))/2)
    rv = stdev(log(b/a) for a,b in zip(closes[-61:-1],closes[-60:]))*sqrt(252)
    score, action = rank(hist["otm"],net_yield,quality,market["otm"]/max(.01,move),spread,
                         market["iv"]/rv, 0)  # No sector evidence earns no points.
    return dict(**market,regime=regime,technical=tech,history=hist,score=score,action="BLOCKED" if reasons else action,
                gross=gross,net=net,backing=backing,net_yield=net_yield,quantity=qty,
                effective=strike+(1 if ce else -1)*net/qty,reasons=reasons)


def position_state(breach, remaining, entry, ask, delta, otm, side, limit=.30):
    if breach:
        return "COVERAGE BREACH"
    if remaining is None or not ask or not entry or delta is None:
        return "DATA STALE"
    if remaining <= 2:
        return "CLOSE " + side
    if remaining <= 5:
        return "DELIVERY REVIEW"
    if abs(delta) > limit or otm < 2:
        return "REVIEW ROLL"
    return "BOOK PROFIT" if ask <= .4*entry else "HOLD"


def protect_equity_sale(kite, order):
    """CNC only. A pending buyback never releases a stock delivery obligation."""
    if (order.get("transaction_type") != "SELL" or order.get("product") != "CNC"
            or order.get("exchange") not in {"NSE","BSE"}):
        return
    orders = kite.orders()
    positions = kite.positions()["net"]
    codes = {r["tradingsymbol"] for r in positions if r["exchange"] in ("NFO","BFO")
             and r["quantity"] < 0 and r["tradingsymbol"].endswith("CE")}
    codes.update(o["tradingsymbol"] for o in orders if o["exchange"] in ("NFO","BFO")
                 and o["transaction_type"]=="SELL" and pending(o) and o["tradingsymbol"].endswith("CE"))
    if not codes:
        return
    master = {m["tradingsymbol"]:m for m in kite.instruments("NFO")
              if m["instrument_type"]=="CE" and m["tradingsymbol"] in codes}
    exposures = obligations(master,positions,orders)
    stock = order["tradingsymbol"]
    short,calls,_ = exposures
    if order["exchange"] == "BSE" or any(o.get("exchange")=="BSE" and o.get("transaction_type")=="SELL" and pending(o) for o in orders):
        isin = {m["tradingsymbol"]:m["isin"] for m in kite.instruments("BSE") if m.get("isin")}
        nse = {m["isin"]:m["tradingsymbol"] for m in kite.instruments("NSE") if m.get("isin") and m.get("instrument_type")=="EQ"}
        if order["exchange"]=="BSE":
            stock = nse[isin[stock]]
        for o in orders:
            if o["exchange"]=="BSE" and o["transaction_type"]=="SELL" and pending(o) and o["tradingsymbol"]!=stock:
                exposures[2][nse[isin[o["tradingsymbol"]]]] += pending(o)
    if short[stock]+calls[stock]:
        holdings = [h for h in kite.holdings() if h["tradingsymbol"]==stock and h["exchange"]=="NSE"]
        if len(holdings)!=1 or coverage(holdings[0],exposures,1)["free"] < int(order["quantity"]):
            raise PermissionError("Shares reserved for calls. Confirm closing fills before selling.")
