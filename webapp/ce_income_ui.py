"""Server-rendered OPT-NCOME desk. No account or order data in browser storage."""
import json
from collections import defaultdict
from copy import copy
from datetime import date
from html import escape
from urllib.parse import urlencode

from ce_income_service import Portfolio, preferences, monthly_expiries, growth_ideas, ce_roll_days, exit_floor, position_pnl, reviewable_call
from ce_live import profiles, heartbeat, evidence, confirm, review
from kite_broker_adapter import KiteBrokerAdapter
from income_cash_policy import dec
from nifty_options_engine.ui import desk_header
from pnl_service import PnlFilters, PnlRepository

STYLE = """
*{box-sizing:border-box}body{font:15px/1.5 system-ui;margin:auto;max-width:1480px;padding:2vw;color:#163246;background:#f2f6f8}
.desk-brand,.desk-header-inner,.row,form,nav{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.desk-mark,.desk-blessing,.desk-quote,.desk-brand p{display:none}
.desk-tabs,.metrics,.cards{display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:6px}
a,button,input,select{font:inherit;color:#14566b;background:white;border:1px solid #c8d8dd;padding:8px;border-radius:8px;max-width:100%}
a,button,summary{cursor:pointer;text-decoration:none;font-weight:600}nav a{text-align:center;font-size:14px}
.active,button{color:white;background:#05655e}section,article,details,.tile{border:1px solid #d9e4eb;background:white;border-radius:12px;padding:14px;margin:10px 0;min-width:0;overflow-wrap:anywhere}
h1,h2,h3,p{margin:6px 0}h1{font-size:24px}h2{font-size:20px}small,label{color:#526b7c;font-size:13px}
label input{display:block;width:110px}input[type=checkbox]{display:inline;width:auto}
.metrics{grid-template-columns:repeat(auto-fit,minmax(155px,1fr))}.tile b{display:block;font-size:17px}
.cards{grid-template-columns:repeat(auto-fit,minmax(min(100%,365px),1fr))}
.deficit{color:#9c101b;background:#fff0f0;border:2px solid #c22636;border-radius:9px;padding:12px;font-weight:650}
.pe-scroll .deficit td,.pe-scroll .deficit th:first-child{background:#fff0f0;color:#9c101b}
.pe-scroll .notice{text-align:left;white-space:normal}
.pe-scroll :is(select,input,button){padding:5px}
.pe-scroll input[type=number]{width:100px}
.pe-scroll input[type=checkbox]{accent-color:#05655e;width:16px;height:16px;vertical-align:middle}
.pe-scroll .contract{text-align:left;white-space:normal;min-width:180px}
.pe-scroll .contract small{display:block}
.pe-scroll .contract+td{font-weight:400}
.pe-scroll{overflow-x:auto;margin:8px 0;width:100%;min-width:0}
.pe-scroll table{border-spacing:0;width:100%;font-size:13px;font-variant-numeric:tabular-nums;white-space:nowrap}
.pe-scroll :is(th,td){padding:7px 8px;text-align:right;border-bottom:1px solid #d9e4eb}
.pe-scroll th:first-child{position:sticky;left:0;text-align:left;background:white;box-shadow:1px 0 #d9e4eb}
.pe-scroll thead th,.pe-scroll thead th:first-child{background:#e6f3f1;color:#154c49}
.pe-scroll tbody tr:nth-child(even):not(.deficit)>*{background:#f5f9fb}
.pe-scroll td:last-child{font-weight:700}
.pe-scroll tbody tr.ce-contract[data-move="caution"]>td:not([rowspan]),
.pe-scroll tbody tr.pe-row[data-move="caution"]>*{background:#ffe6e6;color:#871f2b}
.pe-scroll tbody tr.ce-contract:not(.deficit)[data-move="lower"]>td:not([rowspan]),
.pe-scroll tbody tr.pe-row[data-move="lower"]>*{background:#e1f6e9;color:#125637}
.pe-scroll tr[data-move] small{color:inherit}
.sell-pnl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:12px 0 4px}
.sell-pnl .tile{margin:0;font-variant-numeric:tabular-nums}
.sell-pnl b{font-size:clamp(16px,2vw,23px)}
.sell-pnl .profit{background:#e1f6e9;color:#125637;border-color:#b5dec6}
.sell-pnl .loss{background:#ffe6e6;color:#871f2b;border-color:#f0bcbc}
.sell-pnl small{color:inherit}
@media(max-width:640px){.sell-pnl{grid-template-columns:repeat(2,minmax(0,1fr))}.sell-pnl .tile:last-child{grid-column:1/-1}}
.pe-funding{margin:10px 0;font-variant-numeric:tabular-nums}
.pe-funding .tile{margin:0}
.pe-status{padding:9px 12px;border-radius:8px;background:#edf4f7}
.pe-status.manage{background:#ffe6e6;color:#871f2b;font-weight:700}
.pe-status.covered{background:#e1f6e9;color:#125637}
#income-progress:not([hidden]){display:flex;gap:12px;align-items:center;background:#e6f3f1;color:#154c49;padding:14px;border-radius:10px;position:sticky;top:8px;z-index:10}
#income-progress:not(.interrupted)::before{content:"";border:3px solid #b5d6d1;border-top-color:#05655e;border-radius:50%;width:17px;height:17px;flex:none;animation:income-spin .85s linear infinite}
@keyframes income-spin{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:reduce){#income-progress::before{animation:none}}
:is(#covered-calls,#cash-secured-puts)>summary{font-size:18px;color:#154c49}
#covered-calls .growth-idea,#cash-secured-puts .put-picks article{border-top:4px solid #a8bac3}
:is(#covered-calls,#cash-secured-puts) article:has(>.move-caution){background:#ffe6e6;border-top-color:#c64450}
:is(#covered-calls,#cash-secured-puts) article:has(>.move-lower){background:#e1f6e9;border-top-color:#137459}
.move-caution{color:#871f2b;font-weight:650}
.move-lower{color:#125637;font-weight:650}
:is(#covered-calls,#cash-secured-puts) .ready{background:#e1f6e9;color:#125637;padding:10px;border-radius:8px}
.warn{color:#85380b;background:#fff3de;padding:10px;border-radius:8px}
@media(max-width:1100px){.desk-tabs{grid-template-columns:repeat(5,1fr)}}
@media(max-width:620px){.desk-tabs{grid-template-columns:repeat(3,minmax(0,1fr))}nav a{font-size:12px;overflow-wrap:anywhere}.row a{font-size:13px}section,article{padding:10px}}
"""


def e(x):
    return escape(str(x),quote=True)


def num(x):
    return "Unavailable" if x is None else f"{float(x):,.2f}"


def metrics(items):
    return '<div class="metrics">'+''.join(f'<div class="tile"><small>{e(k)}</small><b>{e(v)}</b></div>'
                                           for k,v in items)+'</div>'


def options(form):
    def value(k,d=""):
        return form.get(k,[str(d)])[0]
    f = {"expiry":value("expiry"),"watch":value("watch","yes")=="yes"}
    if f["expiry"]:
        date.fromisoformat(f["expiry"])
    for k,default,lo,hi in (("lots",1,1,4),("quantity",1,1,4),("coverage",50,0,100),
                            ("delta",.30,.01,.30),("otm",10,0,100),("yield",.2,0,100)):
        v = dec(value(k,default) or default) if k=="lots" else dec(value(k,default))
        if not dec(lo) <= v <= dec(hi) or (k in ("lots","quantity","coverage") and int(v)!=v):
            raise ValueError("Invalid filter")
        f[k] = int(v) if k in ("lots","quantity","coverage") else float(v)
    if not value("lots") and value("side","CE")=="CE" and not value("contract"):
        f["lots"] = f["quantity"]
    if f["quantity"]>f["lots"]:
        raise ValueError("Requested lots exceed limit")
    return f


def link(label, args, **changes):
    return f'<a href="/ce-income?{e(urlencode({**args,**changes}))}">{e(label)}</a>'


def stock_table(title,headers,lines):
    head = "".join(f'<th scope="col">{e(label)}</th>' for label in headers)
    return (f'<div class="pe-scroll" tabindex="0" role="region" aria-label="{e(title)}">'
            f'<table aria-label="{e(title)}"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(lines)}</tbody></table></div>')


def scan_fields(p):
    return "".join(f'<input type="hidden" name="{k}" value="{e("" if k=="lots" and p.filters.get("auto_cap") else p.filters[k])}">'
                   for k in ("expiry","lots","quantity","coverage","delta","otm","yield"))


def contract_pnl(row):
    if row["state"]=="Pending":
        return "Unfilled"
    return f'{row["pnl"]:+,.2f}' if row.get("pnl") is not None else "Unavailable"


def sell_pnl_header(portfolio):
    by_side = {"CE":[],"PE":[]}
    for row in portfolio.open:
        side = portfolio.master[row["tradingsymbol"]]["instrument_type"]
        by_side[side].append(position_pnl(row,"Open"))

    def tile(label,values):
        known = [value for value in values if value is not None]
        missing = len(values)-len(known)
        total = sum(known,dec(0)).quantize(dec(".01"))
        tone = "neutral" if missing or not total else "profit" if total>0 else "loss"
        amount = f"₹{total:+,.2f}" if total else "₹0.00"
        if missing and not known:
            amount = "Unavailable"
        note = f"<small>Partial total · {missing} missing</small>" if missing and known else ""
        return f'<div class="tile {tone}"><small>{e(label)}</small><b>{amount}</b>{note}</div>'

    calls,puts = by_side["CE"],by_side["PE"]
    return ('<div class="sell-pnl">'+tile("CE SELL P&L",calls)+tile("PE SELL P&L",puts)
            +tile("Combined P&L",calls+puts)+'</div>'
            '<small>Active Kite account · open short stock options across all expiries</small>')


def option_pnl_summary(contracts,side):
    kind = "calls" if side=="CE" else "puts"
    positions = [c for c in contracts if c["state"]=="Open"]
    known = [dec(c["pnl"]) for c in positions if c.get("pnl") is not None]
    missing = len(positions)-len(known)
    label = f"Overall {side} P&L" if not missing else f"Partial {side} P&L"
    total = sum(known,dec(0))
    amount = f"₹{total:+,.2f}" if known or not missing else "Unavailable"
    note = f" · {missing} missing P&L" if missing else ""
    return (f'<p><b>{e(label)} {amount}</b> · {len(positions)} open short {kind} across all expiries{e(note)}'
            ' <small>Kite positions only. Unfilled orders and stock holdings are excluded.</small></p>')


def ce_positions(p,sizes=None,clock=None):
    lines = []
    rows = p.call_rows()
    all_contracts = [c for row in rows for c in row["contracts"]]
    p.option_snapshots(all_contracts,clock)
    headers = ("Stock","Scan lots","Lot size","Investing shares" if p.combined is not None else "Holdings",
               "Kite eligible","Shares required","Free shares","Remaining lots","Max sell lots",
               "Contract / status","P&L (₹)","CMP","OTM","Est. POP","Daily","Weekly","Monthly")
    blocked = any(row["breach"] for row in rows)
    sizes = sizes or {}
    for row in rows:
        stock = row["stock"]
        lot = row["lot"]
        default_lots = row["allowed"] if p.lot_limit(stock) is not None else p.filters["quantity"]
        chosen = sizes.get(stock,default_lots)
        proposed = lot*chosen if lot else None
        warning = ""
        delivery = row.get("delivery",row["eligible"])
        eligible = min(row["eligible"] or 0,delivery or 0)
        free = min(row["free"] or 0,row.get("delivery_free",row["free"]) or 0)
        shortage = row["reserved"]-eligible if row["breach"] else (proposed or 0)-free
        unit = "share" if shortage==1 else "shares"
        if row["eligible"] is None or delivery is None:
            warning = "CE SELL blocked · eligible shares could not be verified."
        elif row["breach"]:
            warning = (f'CE SELL BLOCKED · short by {shortage} {unit}. '
                       'Restore coverage or confirm a closing fill before selling another call.')
        elif proposed and proposed>free:
            warning = (f'New CE SELL blocked for {e(row["stock"])} · {proposed} additional shares required, '
                       f'{free} free for delivery. Short by {shortage} {unit}.')
        maximum = 0 if blocked else row["allowed"]
        disabled = "" if maximum else "disabled"
        checked = "checked" if maximum and stock in sizes else ""
        ticker = e(stock)
        check = (f'<label><input type="checkbox" name="pick" value="{ticker}" {disabled} {checked}> '
                 f'{ticker}</label>')
        opts = "".join(f'<option {"selected" if n==min(chosen,maximum) else ""}>{n}</option>'
                       for n in range(1,maximum+1))
        selector = (f'<select aria-label="Lots for {ticker}" name="size_{ticker}">{opts}</select>'
                    if maximum else "&mdash;")
        values = (lot,row["owned"],delivery,row["reserved"],row["free"],row["available"],maximum)
        contracts = row["contracts"] or [None]
        span = len(contracts)
        shared = (f'<th scope="rowgroup" rowspan="{span}">{check}</th><td rowspan="{span}">{selector}</td>'
                  + "".join(f'<td rowspan="{span}">{e(v) if v is not None else "&mdash;"}</td>' for v in values))
        for i,c in enumerate(contracts):
            tone,label = option_movement(c) if c else ("","")
            if warning and tone=="lower":
                tone,label = "",""
            detail = '<td colspan="8">No open or pending calls</td>'
            if c:
                pnl = contract_pnl(c)
                flag = f"<small>{e(label)}</small>" if label else ""
                detail = (f'<td class="contract"><b>{e(c["code"])}</b>'
                          f'<small>{e(c["state"])} · {c["qty"]} shares</small>'
                          f'<small>{e(c["expiry"])} | ₹{num(c["strike"])}</small>{flag}</td>'
                          f'<td><b>{pnl}</b></td>'+market_cells(c))
            lines.append(f'<tr class="ce-contract{" deficit" if warning else ""}" data-move="{tone}">{shared if i==0 else ""}{detail}</tr>')
        if warning:
            lines.append(f'<tr class="deficit"><td colspan="{len(headers)}" class="notice" role="alert">{warning}</td></tr>')
    table = stock_table("CE positions and stock holdings",headers,lines)
    controls = f"""<form method="post" action="/ce-income">
    <input type="hidden" name="scope" value="{e(p.scope)}">{scan_fields(p)}
    <input type="hidden" name="side" value="CE"><input type="hidden" name="scan_picks" value="yes">
    <label><input type="checkbox" onchange="this.form.querySelectorAll('input[name=pick]:enabled').forEach(x=>x.checked=this.checked)"> Select all eligible</label>
    <button>Find CE ideas for selected stocks</button>
    <small>Scan only. Adjust Max lots above to change the per-stock limit.</small>
    {table}</form>"""
    source = ("Combined shares come from Investing. Free shares and remaining lots deduct only the active "
              "account's open calls, pending call sells and pending share sales. Check commitments in other accounts. "
              "Max sell lots also require eligible shares in this Kite account." if p.combined is not None else "")
    return f"""<section><h3>CE sell positions and stock holdings · all expiries</h3>
    {option_pnl_summary(all_contracts,"CE")}
    <small>Light red means the absolute monthly move exceeds OTM. Light green means it is below half of OTM.
    Share shortfalls take priority.</small>
    <details><summary>Coverage and price calculations</summary><p>{source}</p>
    <p>Required shares include open short calls and unfilled sells. Remaining lots use the selected expiry.
    Coverage and order limits apply before delivery approval.</p>
    <p>Stock moves compare CMP with closes 1, 5 and 21 sessions ago. Estimated POP covers the short call alone.
    It models expiry below strike plus premium before costs using mid IV and a 6.5% rate.
    Premium uses average entry for positions, limit price for pending sells and bid for ideas.</p></details>
    {controls if lines else '<p>No eligible stock holdings or short calls found.</p>'}
    <div class="row"><a href="/positions">Manage positions</a><a href="/orders">Modify / Cancel</a></div>
    </section>"""


def option_trend(r):
    pop = f'{r["pop"]:.1%}' if r.get("pop") is not None else "Unavailable"
    moves = []
    for label in ("Daily","Weekly","Monthly"):
        value = r.get("trend",{}).get(label)
        moves.append(label+" "+(f"{value:+.2f}%" if value is not None else "Unavailable"))
    return f'<p><b>Est. POP {pop}</b><br>{" | ".join(moves)}</p>'


def market_cells(r):
    trend = r.get("trend",{})
    cells = [num(r["cmp"]) if r.get("cmp") is not None else "—",
             f'{r["otm"]:.2f}%' if r.get("otm") is not None else "—",
             f'{r["pop"]:.1%}' if r.get("pop") is not None else "—"]
    cells.extend(f"{trend[key]:+.2f}%" if trend.get(key) is not None else "—"
                 for key in ("Daily","Weekly","Monthly"))
    return "".join(f"<td>{e(value)}</td>" for value in cells)


def option_movement(row):
    otm = row.get("otm")
    monthly = row.get("trend",{}).get("Monthly")
    if otm is None or monthly is None:
        return "", ""
    # Compare magnitudes at displayed precision so a negative return cannot
    # flip a large fall into a green signal or a float artefact change a tie.
    distance = dec(otm).quantize(dec(".01"))
    move = abs(dec(monthly)).quantize(dec(".01"))
    if distance < move:
        return "caution","Caution"
    if move*2 < distance:
        return "lower","Smaller move"
    return "", ""


def movement_note(row):
    tone,_ = option_movement(row)
    if tone=="caution":
        return '<p class="move-caution">Caution · Monthly move exceeds OTM</p>'
    if tone=="lower":
        return '<p class="move-lower">Monthly move below half of OTM</p>'
    return ""


def pe_table(rows):
    if not rows:
        return option_pnl_summary(rows,"PE")+"<p>No listed short PE obligations found.</p>"
    closing = next((r["asof"] for r in rows if r.get("closed")),None)
    note = f'<small>Market closed. Last session prices as of {e(closing)}.</small>' if closing else ""
    headers = ("Contract","Status","P&L (₹)","Expiry","Qty","Strike (₹)","Required (₹)",
               "CMP (₹)","OTM","Est. POP","Daily","Weekly","Monthly")
    head = "".join(f'<th scope="col">{label}</th>' for label in headers)
    body = []
    for r in rows:
        cells = [r["state"],contract_pnl(r),r["expiry"],r["qty"],num(r["strike"]),num(r["required"])]
        data = "".join(f"<td>{e(value)}</td>" for value in cells)+market_cells(r)
        stock = f'<br><small>NSE {e(r["stock"])}</small>' if r.get("stock") else ""
        tone,label = option_movement(r)
        flag = f'<br><small>{label}</small>' if label else ""
        body.append(f'<tr class="pe-row" data-move="{tone}"><th scope="row">{e(r["code"])}{stock}{flag}</th>{data}</tr>')
    return (option_pnl_summary(rows,"PE")+f'{note}<div class="pe-scroll" tabindex="0" role="region" aria-label="PE positions and pending sells">'
            f'<table aria-label="PE sell obligations"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div><small>— = unavailable</small>')


def pe_cash_summary(budget):
    pct = budget["deficit_pct"]
    points = (("Delivery required", "delivery"),("Manual cash","manual"),("LIQUIDCASE","liquid"),
              ("Kite cash","broker"),("Combined cash","total"),("Overall deficit","deficit"),
              ("Available after delivery","available"))
    tiles = metrics([(label,"₹"+num(budget[key]) if budget[key] is not None else "Unavailable")
                     for label,key in points])
    if pct is None:
        tone, status = "", "Funding unknown. Check cash, holdings and delivery data."
    elif pct>=50:
        tone, status = "manage", f"MANAGE more cash · {pct:.2f}% of delivery required is unfunded"
    elif pct>0:
        tone, status = "", f"Funding gap · {pct:.2f}% of delivery required is unfunded"
    elif not budget["delivery"]:
        tone, status = "", "No current PE delivery obligations"
    else:
        tone, status = "covered", "Combined funds cover current delivery"
    return f'<div class="pe-funding">{tiles}<p class="pe-status {tone}" role="status">{status}</p></div>'


def pe_positions(p,budget,clock=None):
    funding = p.pe_funding(budget)
    rows = p.put_position_rows(clock)
    lines = pe_table(rows)
    if funding["blocked"]:
        detail = ("Kite cash does not cover the separate order reserve."
                  if funding["cash_gap"] else "Cash or holdings could not be verified.")
        status = f'<p class="deficit" role="alert">PE SELL BLOCKED · {detail}</p>'
    else:
        status = ""
    return f"""<section><h3>Current short PE positions and pending sells · all expiries</h3>
    {lines}
    <small>Light red means the absolute monthly move exceeds OTM. Light green means it is below half of OTM.
    These colors compare past movement with strike distance only.</small>
    {pe_cash_summary(budget)}{status}
    <details><summary>How POP and stock moves are calculated</summary>
    <p>Stock moves compare CMP with closes 1, 5 and 21 sessions ago. Estimated POP is the model probability
    of finishing above break-even before costs, using IV from the midpoint or a same-session last trade and a 6.5% rate. Premium uses average entry for positions,
    limit price for pending sells and bid for ideas.</p>
    </details>
    <div class="row"><a href="/positions">Manage positions</a><a href="/orders">Modify / Cancel</a></div>
    </section>"""


def cash_panel(p,manual,budget,args):
    fields = "".join(f'<label>{name} cash ₹<input type="number" required min="0" max="999999999999.99" '
                     f'step="0.01" name="cash_{name}" value="{amount:.2f}"></label>'
                     for name,amount in manual.items())
    hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">'
                     for k,v in args.items() if k!="scan")
    summary = "" if args["side"]=="PE" else pe_cash_summary(budget)
    expanded = "open" if args["side"]=="PE" else ""
    return f"""<details {expanded}><summary>PE cash · {e(p.profile)} · combined plan ₹{num(budget['total'])}</summary>
    <p>Enter funds outside Kite only. Exclude amounts already counted in broker cash or LIQUIDCASE.</p>
    <form method="post" action="/ce-income">{hidden}
    <input type="hidden" name="scope" value="{e(p.scope)}">
    <input type="hidden" name="save_cash" value="yes">{fields}<button>Save cash</button></form>
    {summary}
    <small>Only this account’s settled, unrestricted LIQUIDCASE units are valued at the broker’s last price.
    Manual funds and ETF value count toward planning. Orders require verified Kite cash for delivery, the separate order reserve and charges. No automatic sale or transfer.</small></details>"""


def put_approval_table(p,listed,stocks,prices,notice=""):
    rows = []
    for stock in sorted(stocks,key=lambda s:(not p.watch.get(s,{}).get("approved"),s)):
        entry = p.watch.get(stock,{})
        cmp = prices.get(stock)
        default = (cmp*dec("0.90")).quantize(dec(".01")) if cmp else None
        saved = entry.get("ceiling")
        price = saved or (str(default) if default else "")
        ticker = e(stock)
        reset = (f'<button type="button" data-price="{default}" '
                 'onclick="this.previousElementSibling.value=this.dataset.price">Use 90%</button>'
                 if default else "")
        rows.append(f"""<tr><th scope="row"><input type="hidden" name="pe_row" value="{ticker}">
        <label><input type="checkbox" name="pe_pick" value="{ticker}"> {ticker}</label></th>
        <td>{num(cmp)}</td><td>{num(default)}</td>
        <td><input type="number" aria-label="Maximum purchase price for {ticker}" min="0.01" step="any"
             name="pe_price_{ticker}" value="{e(price)}"> {reset}</td>
        <td><label><input type="checkbox" name="pe_approved" value="{ticker}"
             {"checked" if entry.get("approved") else ""}> Willing to own</label></td>
        <td><button name="pe_save" value="row:{ticker}" aria-label="Save PE approval for {ticker}">Save</button></td></tr>""")
    headers = ("Stock","CMP (₹)","90% CMP (₹)","Maximum purchase price (₹)","Ownership approval","Save")
    table = stock_table("Manage INCOME approvals",headers,rows) if rows else "<p>No current watchlist puts.</p>"
    fields = scan_fields(p)+f'<input type="hidden" name="side" value="PE"><input type="hidden" name="watch" value="{"yes" if p.filters["watch"] else "no"}">'
    choices = "".join(f'<option>{e(s)}</option>' for s in sorted(listed-stocks))
    add = (f'<form method="get" action="/ce-income#pe-approvals">{fields}'
           f'<label>Another NSE stock <select name="pe_stock">{choices}</select></label>'
           '<button>Show stock</button></form>') if choices else ""
    return f"""<details id="pe-approvals" {"open" if notice else ""}>
    <summary>Manage INCOME approvals ({len(stocks)})</summary>{notice}
    <p>Approve only stocks you are willing to own after assignment. Selection alone does not grant approval.
    The suggested ceiling is 90% of CMP. Saved prices stay fixed until edited.</p>
    {add}
    <form id="pe-approval-form" method="post" action="/ce-income#pe-approvals" novalidate>
    {fields}<input type="hidden" name="scope" value="{e(p.scope)}">
    <label><input type="checkbox" id="pe-all"> Select all</label>
    <small id="pe-count" aria-live="polite"></small>
    <button type="button" id="pe-approve" disabled>Approve selected</button>
    <button name="pe_save" value="selected" disabled>Save selected</button>
    <button name="pe_save" value="all" {"disabled" if not rows else ""}>Save all</button>
    {table}</form></details>""" + PUT_APPROVAL_SCRIPT


PUT_APPROVAL_SCRIPT = """<script>
(() => {
  const form = document.getElementById('pe-approval-form');
  const all = form.querySelector('#pe-all');
  const picks = Array.from(form.querySelectorAll('[name=pe_pick]'));
  const approve = form.querySelector('#pe-approve');
  const save = form.querySelector('[value=selected]');
  function sync() {
    const count = picks.filter(p => p.checked).length;
    all.checked = count > 0 && count === picks.length;
    all.indeterminate = count > 0 && count < picks.length;
    approve.disabled = save.disabled = count === 0;
    form.querySelector('#pe-count').textContent = count + ' of ' + picks.length + ' selected';
  }
  all.onchange = () => { picks.forEach(p => p.checked = all.checked); sync(); };
  picks.forEach(p => p.onchange = sync);
  approve.onclick = () => {
    for (const p of picks) if (p.checked) p.closest('tr').querySelector('[name=pe_approved]').checked = true;
  };
  form.onsubmit = event => {
    const action = event.submitter?.value;
    if (!action) { event.preventDefault(); return; }
    for (const pick of picks) {
      if (!(action==='all' || (action==='selected' && pick.checked) || action==='row:'+pick.value)) continue;
      const row = pick.closest('tr');
      const price = row.querySelector('input[type=number]');
      price.required = row.querySelector('[name=pe_approved]').checked;
      if (!price.reportValidity()) { event.preventDefault(); return; }
    }
  };
  sync();
})();
</script>"""


def ownership_changes(items,stocks):
    if not isinstance(items,list) or not items or len(items)>len(stocks):
        raise ValueError("Invalid selection")
    seen = set()
    for item in items:
        if not isinstance(item,dict):
            raise ValueError("Invalid row")
        stock = item.get("stock")
        if not isinstance(stock,str) or stock not in stocks or stock in seen:
            raise ValueError("Holdings changed")
        seen.add(stock)
        auto = item.get("auto_floor")=="yes"
        floor = "0" if auto else item.get("floor")
        if not auto and dec(floor)<=0:
            raise ValueError("A fixed exit floor must be positive")
        if item.get("approved") not in ("yes",""):
            raise ValueError("Missing delivery decision")
        yield stock,item.get("category"),item["approved"]=="yes",floor,item.get("allow_lots")


def ownership_actions(portfolio,side):
    return f"""<form id="ownership-actions" method="post" action="/ce-income#ownership">
    <input type="hidden" name="scope" value="{e(portfolio.scope)}">{scan_fields(portfolio)}
    <input type="hidden" name="side" value="{side}">
    <input type="hidden" name="ownership_rows">
    <label><input type="checkbox" id="select-ownership"> Select all</label>
    <span id="ownership-count" aria-live="polite"></span>
    <button type="button" id="approve-selected" disabled>Approve delivery for selected</button>
    <button id="save-selected" value="selected" disabled>Save selected</button>
    <button value="all">Save all</button></form>"""


OWNERSHIP_SCRIPT = """<script>
(() => {
  const area = document.getElementById('ownership');
  const form = area.querySelector('#ownership-actions');
  const all = area.querySelector('#select-ownership');
  const picks = Array.from(area.querySelectorAll('[data-pref]'));
  const approve = area.querySelector('#approve-selected');
  const save = area.querySelector('#save-selected');
  const row = pick => document.getElementById(pick.dataset.pref);
  function sync() {
    const count = picks.filter(p => p.checked).length;
    all.checked = count === picks.length;
    all.indeterminate = count > 0 && !all.checked;
    approve.disabled = save.disabled = count === 0;
    area.querySelector('#ownership-count').textContent = count + ' of ' + picks.length + ' selected';
  }
  all.onchange = () => { picks.forEach(p => p.checked = all.checked); sync(); };
  picks.forEach(p => p.onchange = sync);
  approve.onclick = () => {
    for (const p of picks) if (p.checked) row(p).elements.approved.checked = true;
  };
  form.onsubmit = event => {
    const items = [];
    for (const p of picks) {
      if (!p.checked && event.submitter?.value !== 'all') continue;
      const f = row(p);
      if (!f.reportValidity()) { event.preventDefault(); return; }
      const {stock,category,allow_lots,floor,auto_floor='',approved=''} = Object.fromEntries(new FormData(f));
      items.push({stock,category,allow_lots,floor,auto_floor,approved});
    }
    if (!items.length) { event.preventDefault(); return; }
    form.elements.ownership_rows.value = JSON.stringify(items);
  };
  sync();
})();
</script>"""


def ownership(portfolio,side="CE",clock=None,notice="",prices=None):
    rows = []
    total, lots = 0,0
    if prices is None:
        prices = portfolio.stock_prices(clock)
    headers = ("Stock","CMP (₹)","Shares","Free","Lot size","Full lots","Shares short","Buy (₹ K)",
               "Allow CE lots","Category",
               "Exit floor (₹)","Approve delivery","Save")
    for i,row in enumerate(portfolio.call_rows()):
        stock = row["stock"]
        if stock not in portfolio.call_stocks:
            continue
        category, approved, floor, limit = portfolio.prefs.get(stock,("CORE",False,0,None))
        choices = "".join(f'<option {"selected" if c==category else ""}>{c}</option>'
                          for c in ("CORE","INCOME","EXIT READY"))
        last = prices.get(stock)
        if row["free"]:
            total = total+row["free"]*float(last) if total is not None and last else None
        lots += row["available"] or 0
        short = (-row["free"])%row["lot"] if row["lot"] and row["free"] is not None else None
        cost = 0 if short==0 else short*last/1000 if short and last else None
        values = (num(last),row["owned"],row["free"],row["lot"],row["available"],short,num(cost))
        cells = "".join(f'<td>{e(x) if x is not None else "&mdash;"}</td>' for x in values)
        shown = f"{exit_floor(last,floor):.2f}" if floor or last else ""
        auto = not floor
        allowance = limit if limit is not None else min(4,portfolio.filters["lots"])
        ticker = e(stock)
        rows.append(f"""<tr><th scope="row"><label><input type="checkbox" data-pref="pref-{i}"
                   aria-label="Select {ticker}"> {ticker}</label></th>{cells}
        <td><input form="pref-{i}" aria-label="CE lot allowance for {ticker}" type="number"
                   name="allow_lots" min="0" max="4" step="1" required value="{allowance}"></td>
        <td><select form="pref-{i}" aria-label="Category for {ticker}" name="category">{choices}</select></td>
        <td><input form="pref-{i}" aria-label="Exit floor for {ticker}" type="number" name="floor"
                   min=".01" step=".01" required value="{shown}" {"readonly" if auto else ""}>
            <label><input type="checkbox" form="pref-{i}" name="auto_floor" value="yes" {"checked" if auto else ""}
            onchange="const f=this.form.elements.floor;f.readOnly=this.checked;if(this.checked)f.value=this.dataset.price"
            data-price="{f'{exit_floor(last):.2f}' if last else ''}">110% CMP</label></td>
        <td><input form="pref-{i}" aria-label="Approve delivery of {ticker}" type="checkbox" name="approved"
                   value="yes" {"checked" if approved else ""}></td>
        <td><form id="pref-{i}" method="post" action="/ce-income">
        <input type="hidden" name="scope" value="{e(portfolio.scope)}">{scan_fields(portfolio)}
        <input type="hidden" name="side" value="{side}">
        <input type="hidden" name="stock" value="{ticker}">
        <button aria-label="Save preferences for {ticker}">Save</button></form></td></tr>""")
    table = stock_table("Holdings and ownership preferences",headers,rows) if rows else "No NSE F&O shares found."
    actions = ownership_actions(portfolio,side) if rows else ""
    script = OWNERSHIP_SCRIPT if rows else ""
    return total,lots,(f'<details id="ownership" {"open" if notice else ""}><summary>Holdings and ownership preferences</summary>{notice}'
                       '<p>Shares short shows how many shares would complete a lot using your free shares. Exact multiples need zero. '
                       'Buy cost is in thousands of rupees at the latest quoted CMP, before fees.</p>'
                       '<p>Save 0 to exclude a stock. Open and pending calls count toward the allowance. '
                       'Find Best Opportunities uses the remaining covered lots. Clear 110% CMP for a fixed floor.</p>'
                       '<p>Approve delivery only if willing to sell the shares at an approved strike. '
                       'Selecting rows alone does not approve delivery. Save all includes every displayed row.</p>'+actions+table+script+'</details>')


def roll_form(p,r,source,target):
    if r["closing"] or r["breach"] is not False or not r["market"]:
        return "Fresh coverage and closing status required."
    options = ''.join(f'<option value="{e(m["tradingsymbol"])}">{e(m["expiry"])} · {e(m["strike"])}</option>'
                      for m in p.roll_choices(r))
    if not options:
        return "No later listed expiry for the same share quantity."
    form = f"""<form><input type="hidden" name="side" value="Positions">
    <input type="hidden" name="expiry" value="{e(p.filters['expiry'])}">
    <input type="hidden" name="source" value="{e(r['contract'])}">
    <select name="target">{options}</select><button>Compare roll</button></form>"""
    if source==r["contract"] and target:
        try:
            v = p.roll_estimate(r,target)
            units = "shares" if r["side"]=="CE" else "INR"
            return form+f"""<p>{e(target)} · {e(v['expiry'])} · strike {num(v['strike'])}
            · close ₹{num(v['close'])} · new premium ₹{num(v['premium'])}
            · credit (+) / debit (−) before fees ₹{num(v['difference'])}
            · delivery {num(v['delivery'])} {units} · |delta| change {num(v['delta_change'])}.
            Comparison only. Replacement eligibility requires a fresh review after closing.</p>"""
        except Exception:
            return form+"Roll comparison unavailable. Refresh quotes and reconcile first."
    return form


def position_card(r,roll,expanded):
    market = r["market"]
    status = "Pending close · reconcile in Orders" if r["closing"] else r["status"]
    close = '' if r["closing"] else '<a href="/positions">Close Position</a>'
    return f"""<article><h3>{e(r['contract'])} · {e(status)}</h3>
    <p>Broker position · origin unverified · {e(r['expiry'])} · strike {e(r['strike'])} · {r['quantity']} shares ({r['lots']:g} lots)</p>
    <p>Entry ₹{num(r['entry'])} · buyback ask ₹{num(market.get('ask'))} · captured {num(r['capture'])}% before fees</p>
    <p>Realized ₹{num(r['realized'])} · unrealized at ask ₹{num(r['unrealized'])}</p>
    <p>DTE {e(market.get("dte","unknown"))} · Sessions {e(r['remaining'])} · delta {num(market.get('delta'))} · OTM {num(market.get('otm'))}%</p>
    <div class="row">{close}<a href="/orders">Modify / Cancel</a>
    <a href="/chart?{e(urlencode(dict(symbol=r['stock'])))}">View Underlying</a></div>
    <details {"open" if expanded else ""}><summary>Review Delivery · Review Roll</summary>
    Coverage breach {e(r['breach'])}. Delivery permission and broker deadlines require verification.
    Close cost before fees ₹{num(market['ask']*r['quantity'] if market else None)}.
    Confirm the closing fill before reviewing any replacement. No automatic roll.{roll}</details></article>"""


def idea_card(r,args):
    reviewable = reviewable_call(r)
    review_link = link("Review Order",args,lots=args.get("lots") or r["lots"],quantity=r["lots"],contract=r["contract"],token=r["token"],
                       lot=r["lot"],bid=r["bid"],expiry=r["expiry"]) if reviewable else ""
    status = "Eligible for review" if reviewable else "Research only · "+(" · ".join(r["reasons"]) or r["action"])
    return f"""<article class="growth-idea">
    <b>Max lots: {r["max_lots"]}</b><br>
    <small>Income Growth · {r['growth_score']:.1f}/100 (one-lot score)</small>
    <h3>{e(r['stock'])} · ₹{num(r['strike'])} CE</h3>
    <p>{e(r['expiry'])} · {r['dte']} DTE · {r['otm']:.2f}% OTM</p>
    <p>CMP ₹{num(r['cmp'])} · {r['cover']['free']} free shares · {r['lots']} {"lot" if r['lots']==1 else "lots"} × {r['lot']}</p>
    {option_trend(r)}
    {movement_note(r)}
    <p>Bid ₹{num(r['bid'])} · ask ₹{num(r['ask'])} · delta {r['delta']:.2f}</p>
    <b>Gross ₹{num(r['gross'])} · est. net ₹{num(r['net'])}</b>
    <p>One lot ₹{num(r["lot_value"])} · net ₹{num(r["lot_net"])} · floor ₹{num(r["exit_floor"])}</p>
    <p>{r['net_yield']:.2f}% net yield · upside capped at strike · effective sale ₹{num(r['effective'])}</p>
    <small>{e(r['contract'])} · {e(r['timestamp'])}</small>
    <p class="{"ready" if reviewable else "warn"}">{e(status)}</p>
    <details><summary>Movement estimates</summary>Historical OTM {r["history"]["otm"]:.1%}
    · touch {r["history"]["touch"]:.1%} · {r["history"]["samples"]} windows
    · {e(r["history"]["confidence"])} confidence. These estimates do not measure profit.</details>
    <div class="row">{review_link}<a href="/chart?{e(urlencode(dict(symbol=r['stock'])))}">View Chart</a></div>
    </article>"""


def card(r,args,selected=False,*,idea=False):
    hist = r["history"]
    ce = r["side"]=="CE"
    resources = (f'{r["cover"]["free"]} free shares · {r["cover"]["allowed"]} allowed lots · '
                 f'{r["cover"]["reserved"]} already committed' if ce else f'Delivery ₹{num(r["backing"])}')
    if not ce and "cash_gap" in r:
        resources += (f' · cash shortfall incl. charges ₹{num(r["cash_gap"])}'
                      f' · plan balance after delivery ₹{num(r["planning_balance"])}')
    warning = ""
    if not ce and r.get("blocked"):
        warning = (f'<p class="deficit">PE SELL BLOCKED · Kite requirement incl. this order and reserve ₹{num(r["required"])}'
                   f' · verified cash gap ₹{num(r["cash_gap"])}</p>')
    action = link("Review Order",args,contract=r["contract"],token=r["token"],bid=r["bid"],
                  lot=r["lot"],expiry=r["expiry"]) if not selected and r["max_lots"] and (ce or not r["reasons"]) else ""
    decision = ('<p class="ready">Eligible for review</p>' if not ce and action else
                '<p class="warn">'+e(" · ".join(dict.fromkeys(r["reasons"])) or "Review required")+'</p>')
    return f"""<article><h3>{e(r['stock'])} · {r['side']} {num(r['strike'])} · {r['score']}/100</h3>
    <b>Max lots: {r["max_lots"]}</b><br>
    {'<strong>Research only</strong> - ' if not ce and r["reasons"] else ''}{warning}<b>{e(r['action'])}</b> · {e(r['category'])} · CMP ₹{num(r['cmp'])} · {e(resources)}
    <p>{e(r['contract'])} · {e(r['expiry'])} · {r['dte']} DTE · {r['sessions']} sessions · {r['lots']} × {r['lot']}</p>
    <p>OTM {num(r['otm'])}% · delta {num(r['delta'])} · bid / ask ₹{num(r['bid'])} / {num(r['ask'])}</p>
    {option_trend(r)}
    {movement_note(r) if idea else ""}
    <p>Historical OTM {hist['otm']:.1%} · touch {hist['touch']:.1%} · {hist['confidence']} confidence</p>
    <p>Gross ₹{num(r['gross'])} · est. net ₹{num(r['net'])} · yield {num(r['net_yield'])}%</p>
    <p>Effective {'sale (upside capped)' if ce else 'acquisition'} ₹{num(r['effective'])}
    · downside to zero from {'CMP' if ce else 'strike'} ₹{num(r['backing']-r['net'])}</p>
    <small>Quote {e(r['timestamp'])} · margin ₹{num(r.get('margin'))}</small>
    {decision}
    <div class="row">{action}<a href="/chart?{e(urlencode(dict(symbol=r['stock'])))}">View Chart</a></div>
    <details><summary>Movement and confidence</summary>{hist['samples']} disjoint windows.
    Upside p80/90/95 (%) {e(hist['upside'])} · downside p20/10/5 (%) {e(hist['downside'])}.
    Model OTM {r['model_otm']:.1%} using mid IV and 6.5% rate assumption.
    Neither estimate measures profitability.
    <p>{e(r['regime'])} · RSI {num(r['technical']['rsi'])} · EMA20 {num(r['technical']['ema20'])}
    · SMA50 / 200 {num(r['technical']['sma50'])} / {num(r['technical']['sma200'])}
    · ATR14 {num(r['technical']['atr14'])}</p></details></article>"""


def live_form(key,terms):
    return f"""<section><h3>Live Kite LIMIT SELL · {e(terms['contract'])}</h3>
    <p>{terms['quantity']} units at ₹{num(terms['bid'])} · fees estimate ₹{num(terms['fees'])}
    · delivery margin ₹{num(terms['delivery_margin'])} · broker deadline {e(terms['deadline'])}</p>
    <p>Backing ₹{num(terms['backing'])} · estimated loss to zero from current backing
    ₹{num(terms['backing']-terms['net'])}. Stop review at ₹{num(terms['stop'])} is not an automatic exit.
    Delivery failures, gaps and penalties can increase losses.</p>
    <form method="post" action="/ce-income">
    <input type="hidden" name="review" value="{e(key)}">
    <label><input type="checkbox" required name="ack" value="CONFIRM LIVE">
    I authorize this live order and accept physical delivery obligations, capped upside and loss risk.</label>
    <button id="ce-confirm" disabled>Review for 10 seconds</button></form>
    <script>const btn=document.getElementById('ce-confirm');
    setTimeout(()=>{{btn.disabled=false;btn.textContent='Confirm LIVE limit sell'}},10000);
    btn.form.onsubmit=()=>{{btn.disabled=true}};</script></section>"""


PROGRESS = """<div id="income-progress" role="status" aria-live="polite" hidden>
<span>Loading holdings, positions and pending orders</span></div>
<script>
(() => {
  const bar = document.getElementById('income-progress');
  const text = bar.querySelector('span');
  window.incomeStage = message => { text.textContent = message; bar.hidden = false; };
  document.addEventListener('submit', event => {
    if (event.defaultPrevented || event.target.elements.namedItem('review')) return;
    const url = new URL(event.submitter?.getAttribute("formaction") || event.target.action,location.href);
    if (url.pathname !== '/ce-income') return;
    window.incomeStage('Refreshing holdings and income calculations');
    bar.scrollIntoView({block:'nearest'});
  });
  window.addEventListener('load', () => {
    if (!bar.hidden) {
      text.textContent = 'Calculation interrupted. Refresh to try again.';
      bar.classList.add('interrupted');
    }
  });
  window.addEventListener('pageshow', event => { if (event.persisted) bar.hidden = true; });
})();
</script>"""


def page(profile,nav,form,post,path,client,instruments,iv,greeks,rsi,clock,cache,limit_check=None,entry_enabled=lambda:False,ranker=None,settings=None,investing=None,stream=None):
    def get(key):
        return form.get(key,[""])[0]
    side = get("side") if get("side") in ("PE","Positions") else "CE"
    banner = ""
    if profile in profiles() and entry_enabled():
        banner = '<p class="warn">Live entries require fresh settlement checks and explicit confirmation. Shares can lose their full value.</p>'
    elif side!="CE" or get("contract"):
        banner = '<p class="warn">Live entries disabled. Verify physical delivery and margin.</p>'
    body = ['<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
            '<title>OPT-NCOME</title><style>',STYLE,'</style></head><body>',desk_header(profile,nav,"ce-income"),
            '<h2>OPT-NCOME · Zerodha Kite</h2>',
            banner,
            '<nav>'+''.join(f'<a class="{"active" if s==side else ""}" href="?side={s}">{s if s=="Positions" else s+" SELL"}</a>'
                            for s in ("CE","PE","Positions"))+'</nav>']
    if post and get("review"):
        try:
            confirm(profile,path,get("review"),get("ack"),client,(iv,greeks,rsi,limit_check),clock,cache,
                    lambda kite,name: KiteBrokerAdapter(kite=kite,account_id=name,paper_trading=False,
                                                         reservation_path=path), entry_enabled, investing)
            body.append("<p>Kite acknowledged the order. Fill not confirmed. Check Orders and Positions.</p>")
        except Exception:
            body.append('<p class="deficit" role="alert">Submission not confirmed. Check Orders and reconcile any pending or unknown status before a fresh review. Do not retry blindly.</p>')
        body.append('<a href="/orders">Orders</a> <a href="?side=Positions">Positions</a></main></body></html>')
        return ''.join(body).encode()
    body.append(PROGRESS)
    def stage(message):
        if stream:
            stream(("<script>window.incomeStage("+json.dumps(message)+")</script>").encode())
    if stream:
        stream("".join(body).encode())
        body.clear()
        stage("Loading holdings, positions and pending orders")
    try:
        f = options(form)
        kite,saved = client(profile)
        now = clock()
        master = {ex:(kite.instruments(ex) if get("contract") else instruments(kite,ex))
                  for ex in ("NFO","NSE")}
        def loader(k,ex):
            return master[ex]
        p = Portfolio(kite,profile,path,loader,now,f,(iv,greeks,rsi,limit_check),cache,investing if side=="CE" else None)
        if post and get("scope")!=p.scope:
            raise PermissionError("Profile changed")
        if side in ("CE","PE"):
            body.append(sell_pnl_header(p))
        if side=="CE" and not get("lots") and not get("contract"):
            f["auto_cap"] = True
        save_roll = post and side=="CE" and get("save_roll")=="yes"
        roll_days = 10
        if side=="CE":
            if save_roll:
                try:
                    ce_roll_days(p.repo,p.scope,get("roll_days"))
                    body.append("<p>Automatic expiry preference saved. No order sent.</p>")
                except ValueError as exc:
                    body.append(f'<p class="warn">{e(exc)}</p>')
            roll_days = ce_roll_days(p.repo,p.scope)
        dates,preferred = monthly_expiries(master["NFO"],master["NSE"],now.date(),side,roll_days)
        auto = side=="CE" and not f["expiry"]
        if not f["expiry"] and side!="Positions" and preferred:
            f["expiry"] = preferred.isoformat()
        valid = not f["expiry"] or f["expiry"] in {d.isoformat() for d in dates}
        choices = '<option value="">All expiries</option>' if side=="Positions" else ""
        if side=="CE":
            label = f"{preferred:%d %b %Y} ({(preferred-now.date()).days} DTE)" if preferred else "No matching listed month"
            choices = f'<option value="" {"selected" if auto else ""}>Auto - {label}</option>'
        if not valid:
            choices += f'<option selected value="{e(f["expiry"])}">{e(f["expiry"])} · unavailable</option>'
        choices += "".join(f'<option value="{d}" {"selected" if not auto and d.isoformat()==f["expiry"] else ""}>{d:%d %b %Y} · {(d-now.date()).days} DTE</option>' for d in dates)
        fields = '<label>NSE monthly expiry<select name="expiry">'+(choices or '<option>No listed expiries</option>')+'</select></label>'
        args = {**f,"watch":"yes" if f["watch"] else "no","side":side,"scan":"1"}
        if f.get("auto_cap"):
            args["lots"] = ""
            args.pop("auto_cap",None)
        if side!="Positions":
            fields += "".join(f'<label>{label}<input type="number" step="{"1" if k in ("quantity","lots","coverage") else ".01"}" name="{k}" placeholder="Saved" value="{e(args[k])}"></label>'
                for k,label in (("otm","Min OTM %"),("lots","Max lots"),("quantity","Unsaved stocks (lots)" if side=="CE" else "Selected lots"),
                                ("yield","Min net yield %"),("delta","Max |delta|"),("coverage","Max coverage %")))
        watch = (f'<label>PE candidates<select name="watch"><option value="yes">All approved stocks</option>'
                 f'<option value="no" {"selected" if not f["watch"] else ""}>Owned and approved only</option>'
                 '</select></label><a href="#pe-approvals" onclick="document.getElementById(&quot;pe-approvals&quot;).open=true">Manage INCOME approvals</a>') if side=="PE" else ""
        target = "cash-secured-puts" if side=="PE" else "covered-calls"
        refresh = (f'<button name="refresh_growth" value="1" formaction="/ce-income#{target}">'
                   'Refresh Income Growth</button>') if side in ("CE","PE") else ""
        body.append(f"""<section><form id="income-scan" method="get" action="/ce-income"><input type="hidden" name="side" value="{side}">{fields}{watch}
            <button name="scan" value="1">{'Refresh positions' if side=='Positions' else 'Find Best Opportunities'}</button>{refresh}</form></section>""")
        if side=="CE":
            keep_filters = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">'
                                   for k,v in args.items() if k not in ("side","expiry","scan"))
            body.append(f"""<form method="post" action="/ce-income">{keep_filters}
            <input type="hidden" name="scope" value="{e(p.scope)}">
            <input type="hidden" name="side" value="CE">
            <label>Use next month when current expiry is below
            <input type="number" name="roll_days" min="1" max="31" required value="{roll_days}"> DTE</label>
            <button name="save_roll" value="yes">Save and use auto expiry</button></form>""")
        unavailable = (auto and not preferred) or not valid or (not dates and side!="Positions")
        if unavailable:
            body.append('<p class="warn">Choose a currently listed NSE stock-option expiry. No substitute was selected.</p>')
        calls = p
        if side=="PE":
            # The PE order checks keep the original active-account portfolio.
            calls = copy(p)
            calls.set_call_inventory(investing)
        sizes = None
        notice = pe_notice = ""
        if post and side=="PE" and "pe_save" in form:
            try:
                count = p.save_put_approvals(form)
                pe_notice = f'<p role="status">Saved {count} INCOME approval rows. No order sent.</p>'
            except (ValueError,ArithmeticError):
                pe_notice = '<p class="warn" role="alert">Check the stock selection and positive purchase ceilings. No approvals changed.</p>'
        elif post and side=="CE" and get("scan_picks")=="yes":
            sizes = {}
            limits = {r["stock"]:r["allowed"] for r in calls.call_rows()}
            if not calls.call_breaches():
                for stock in set(form.get("pick",[])):
                    size = get("size_"+stock)
                    if size in ("1","2","3","4") and int(size)<=limits.get(stock,0):
                        sizes[stock] = int(size)
            if not sizes:
                body.append('<p class="warn">Select at least one eligible stock and a covered lot count.</p>')
            elif len(sizes)!=len(set(form.get("pick",[]))):
                body.append('<p class="warn">Some selections exceeded current coverage and were skipped.</p>')
        elif post and not save_roll and get("save_cash")=="yes":
            try:
                p.repo.ops_cash(p.scope,{k:get("cash_"+k).strip() for k in ("Vikalp","Shanti","Monika")})
                body.append("<p>Cash amounts saved for this account. No order sent.</p>")
            except ValueError as exc:
                body.append(f'<p class="warn">{e(exc)} Previous amounts retained.</p>')
        elif post and not save_roll:
            try:
                if "ownership_rows" in form:
                    items = json.loads(get("ownership_rows"))
                else:
                    items = [{key:get(key) for key in ("stock","category","allow_lots","floor","auto_floor","approved")}]
                calls.prefs = preferences(p.repo,p.scope,changes=ownership_changes(items,calls.call_stocks))
                message = "Preference saved" if len(items)==1 else f"Preferences saved for {len(items)} stocks"
                notice = f'<p role="status">{message}. No order authorized.</p>'
            except (ValueError,ArithmeticError,TypeError):
                notice = '<p class="warn" role="alert">Check the selected stocks, lot allowances and exit floors. Previous settings retained.</p>'
        stage("Checking share coverage, current prices and available lots")
        prices = None
        if side=="PE":
            listed = p.listed_put_stocks()
            stocks = listed & (set(p.watch)|calls.call_stocks|set(p.holdings))
            if get("pe_stock") in listed:
                stocks.add(get("pe_stock"))
                pe_notice = "<p>Set the purchase ceiling and save the new row to add it to INCOME.</p>"
            prices = p.stock_prices(clock,stocks|calls.call_stocks)
            body.append(put_approval_table(p,listed,stocks,prices,pe_notice))
        total,lots,holdings = ownership(calls,side,clock,notice,prices)
        monthly = None
        try:
            records = PnlRepository(path).query_daily_records(PnlFilters(account_id=profile,asset_class="FNO_OPTIONS"),today=now.date())
            values = [r["net_realized_pnl"] for r in records if r["broker"]=="ZERODHA" and r["account_id"]==profile]
            monthly = sum(values) if values else None
        except Exception:
            pass
        body.append(metrics([("Free holdings ₹",num(total)),("Free lots before caps",lots),
            ("PE cash after reserves ₹",num(p.cash["remaining"])),("Open shorts / working orders",f"{len(p.open)} / {len(p.working)}"),
            ("Month realized ₹ · saved profile P&L",num(monthly)),("Read started IST",now.strftime("%d %b %H:%M:%S"))]))
        stage("Calculating position trends, cash requirements and P&L")
        manual = p.repo.ops_cash(p.scope)
        budget = p.planning_cash(manual)
        idea_slot = len(body)
        if side=="CE":
            body.append(ce_positions(calls,sizes,clock))
        elif side=="PE":
            body.append(pe_positions(p,budget,clock))
            body.append('<details><summary>CE sell positions and stock holdings · all expiries</summary>'
                        +ce_positions(calls,clock=clock)+'</details>')
        body.append(cash_panel(p,manual,budget,args))
        body.append(holdings)
        alerts,status = heartbeat(path,p.scope,clock())
        body.append(f'<p>Coverage monitor · {e(status)} · {e(" · ".join(alerts) or "No current alerts")}</p>')
        if side=="Positions":
            for row in p.monitor():
                body.append(position_card(row,roll_form(p,row,get("source"),get("target")),
                                          get("source")==row["contract"]))
            if not p.open:
                body.append("<p>No listed short stock options.</p>")
        elif not unavailable and sizes!={}:
            selected = get("contract") if sizes is None else ""
            stage(f"Checking {side} strikes for the selected expiry")
            results,rejected = p.scan(side,selected,lambda m:evidence(p,m,clock),sizes=sizes,progress=stage)
            if selected:
                if not results or any(str(results[0][k])!=get(k) for k in ("token","bid","lot","expiry")):
                    body.append('<p class="warn">Price, identity or eligibility changed. Scan again for a new review.</p>')
                else:
                    body.append("<h2>Selected order review · limit at bid</h2>"+card(results[0],args,True))
                    if (not results[0]["reasons"] and entry_enabled()
                            and saved.get("KITE_CONFIRM_LIVE_ORDER")=="YES"):
                        try:
                            body.append(live_form(*review(p,results[0],path,clock)))
                        except PermissionError:
                            body.append('<p class="warn">Entry blocked by account, settlement, freshness or risk checks.</p>')
            elif side=="CE" and ranker:
                stage("Ranking covered calls with Income Growth")
                picks = growth_ideas(p,results,ranker,settings(),rejected)
                ready = sum(reviewable_call(group[0]) for group in picks)
                ideas = [f'<details open id="covered-calls"><summary>Covered CALL Decision Cards '
                         f'<small> {ready} eligible for review of {len(picks)} ideas</small></summary>']
                if p.call_breaches():
                    ideas.append('<p class="warn">Existing calls lack delivery coverage. New CE orders are blocked. '
                                 'Check Kite eligible shares in the holdings table.</p>')
                ideas.append('<h2>Top 3 CE SELL ideas · Income Growth</h2><p>Ranked by net premium per lot divided by CMP times lot size, after OTM and risk checks.</p>')
                if picks:
                    ideas.append(metrics([("Potential gross · selected lots ₹",num(sum(g[0]["gross"] for g in picks))),
                                         ("Estimated net · selected lots ₹",num(sum(g[0]["net"] for g in picks)))]))
                if not picks:
                    ideas.append('<p>No covered calls qualified for this expiry. Check holdings and rejected candidates.</p>')
                ideas.append('<div class="cards">')
                for group in picks:
                    alternatives = ""
                    if len(group)>1:
                        alternatives = '<details><summary>View Alternatives</summary>'+''.join(
                            idea_card(r,args) for r in group[1:3])+'</details>'
                    ideas.append('<div>'+idea_card(group[0],args)+alternatives+'</div>')
                ideas.append('</div>')
                ideas.append(f'<details><summary>Rejected candidates ({len(rejected)})</summary>'+
                            ''.join(f'<p>{e(s)} · {e(reason)}</p>' for s,reason in rejected)+'</details>')
                ideas.append("</details>")
                body[idea_slot:idea_slot] = ideas
            else:
                ideas = [f'<h2>Top 3 {side} SELL ideas</h2>']
                if side=="PE":
                    if not results and not rejected:
                        ideas.append("<p>Use Manage INCOME approvals above to choose stocks and set purchase ceilings.</p>")
                    if budget["available"] is None:
                        ideas.append('<p class="warn">Planning total unavailable. Check LIQUIDCASE and the broker balance.</p>')
                    ideas.append('<p>One lot per stock at most. Ideas share the remaining verified cash after open positions, pending sells, charges and the order reserve. Research only cards cannot be traded.</p>')
                planned = {}
                if side=="PE":
                    for r in results:
                        if (r["cash_gap"] is not None and r["cash_gap"]>0
                                and r["planning_balance"] is not None and r["planning_balance"]>=0):
                            planned.setdefault(r["stock"],r)
                    blocked_count = sum(r["blocked"] for r in results)
                    if blocked_count:
                        ideas.append(f'<p class="warn">{blocked_count} contracts excluded for insufficient or unverified cash.</p>')
                groups = defaultdict(list)
                for r in results:
                    if r["max_lots"] and (side=="PE" or (not r["reasons"] and r["score"]>=75)):
                        groups[r["stock"]].append(r)
                picks = list(groups.values())[:3]
                if side=="PE":
                    ready = sum(not group[0]["reasons"] for group in picks)
                    ideas.insert(0,f'<details open id="cash-secured-puts"><summary>Cash Secured PUT Decision Cards '
                                   f'<small> {ready} eligible for review of {len(picks)} ideas</small></summary>')
                if not picks:
                    ideas.append("<p>No eligible opportunities. Check delivery preferences and rejected candidates.</p>")
                else:
                    ideas.append(metrics([("Potential gross ₹",num(sum(g[0]["gross"] for g in picks))),
                                         ("Estimated net ₹",num(sum(g[0]["net"] for g in picks)))]))
                ideas.append('<div class="cards put-picks">' if side=="PE" else '<div class="cards">')
                for group in picks:
                    alternatives = ""
                    if len(group)>1:
                        alternatives = '<details><summary>View Alternatives</summary>'+''.join(
                            card(r,args,idea=True) for r in group[1:3])+'</details>'
                    ideas.append('<div>'+card(group[0],args,idea=True)+alternatives+'</div>')
                ideas.append('</div>')
                plan_only = list(planned.values())[:5]
                if plan_only:
                    ideas.append('<details><summary>Fits plan · funding required</summary>'
                                 '<p>Research only. No order can be placed from these cards.</p><div class="cards">'+
                                 ''.join(card(r,args) for r in plan_only)+'</div></details>')
                other = [r for r in results if (not r["max_lots"] or
                         (side=="CE" and (r["reasons"] or r["score"]<75))) and r not in plan_only]
                if other:
                    ideas.append('<details><summary>Research estimates · includes blocked contracts</summary>'+
                                 ''.join(card(r,args) for r in other)+'</details>')
                ideas.append(f'<details><summary>Rejected candidates ({len(rejected)})</summary>'+
                            ''.join(f'<p>{e(s)} · {e(reason)}</p>' for s,reason in rejected)+'</details>')
                if side=="PE":
                    ideas.append("</details>")
                body[idea_slot:idea_slot] = ideas
    except Exception:
        body.append('<p class="warn">Request blocked. Check profile connection, filters, holdings and market data. No order sent.</p>')
    if stream:
        body.append('<script>document.getElementById("income-progress").hidden=true</script>')
    body.append('<div class="row"><a href="/positions">Positions</a><a href="/orders">Modify / Cancel</a><a href="/pnl">P&amp;L</a></div></main></body></html>')
    return ''.join(body).encode()
