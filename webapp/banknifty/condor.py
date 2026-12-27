"""Index condor ranking. No broker writes or trade permissions."""
from datetime import date, datetime, time, timedelta
from itertools import product
from nifty_options_engine.market_session import IST, get_nse_market_session

BANDS = {"CONSERVATIVE": (.08, .12), "BALANCED": (.10, .18), "HIGHER_CREDIT": (.15, .22)}


def sessions(today, expiry, bank=False):
    """Exclude today, include the listed expiry. Unknown calendars fail closed."""
    count = 0
    end = date.fromisoformat(expiry)
    published=None
    if bank and date(2027,1,1)<=end<date(2027,2,1):
        from .nse_reference import WEEKDAY_CLOSURES_2027, january_reference
        if january_reference():
            published=WEEKDAY_CLOSURES_2027
    while today < end:
        today += timedelta(days=1)
        if published and today.year==2027:
            opened=today.weekday()<5 and today.isoformat() not in published
            if today==end and not opened:
                return None
            count+=opened
            continue
        day = get_nse_market_session(datetime.combine(today, time(12), IST))
        if day["status"] == "SESSION_UNKNOWN" or (today == end and not day["open_time"]):
            return None
        count += bool(day["open_time"])
    return count


def entry_window(c, count, *, plus=False):
    """One calendar and stage gate for generated and manually selected condors."""
    if count is None:
        c["blocks"].append("Trading calendar unverified through expiry")
    elif not plus and count <= 20:
        c["blocks"].append("Select an expiry more than 20 trading sessions away")
    if c["stage_loss"] > c["stage_cap"]:
        c["blocks"].append("Intermediate exposure exceeds the basket risk limit")


def annotate(c, m, historical=None):
    legs = c["legs"]
    deltas = [leg.get("delta") for leg in legs[1::2]]
    wings = c["budget"]["sides"]
    down, up = (wings[k]["otm"] for k in ("PE", "CE"))
    info = dict(sessions=m.get("condor_sessions"), deltas=deltas, history=None, greeks={})
    if historical:
        windows = historical["windows"]
        touches = sum(a >= up or b >= down for a,b in windows)
        info["history"] = dict(count=len(windows), touch=100*touches/len(windows),
            breach=max(0,max(max(a-up,b-down) for a,b in windows)),
            aligned=up>=historical["up"] and down>=historical["down"],
            **{k:historical[k] for k in ("asof","start","end","percentile","horizon","joint","up","down")})
    for key in ("delta","gamma","theta_per_day","vega_per_pp"):
        if all(l.get(key) is not None for l in legs):
            info["greeks"][key] = sum(l[key]*l["quantity"]*(1 if l["transaction_type"]=="BUY" else -1) for l in legs)
    c["condor"] = info
    plus = c["underlying"]=="NIFTY"
    if plus:
        cfg = c["budget"]["requested"]
        if historical:
            info["history"].update(put_touch=100*sum(b>=down for a,b in windows)/len(windows),
                                   call_touch=100*sum(a>=up for a,b in windows)/len(windows))
        info["regime"] = m["regime"] if m["regime"] in (
            "STRONG_BULL","STRONG_BEAR","MODERATE_BULL","MODERATE_BEAR","VOLATILITY_EXPANSION"
        ) else "RANGE_BOUND" if m["regime"]=="SIDEWAYS" else "UNCERTAIN"
        analysis=m.get("intelligence") or {}
        info["stable_vol"]=bool(m.get("iv") and m.get("vix") and m["iv"]<=m["vix"] and m["regime"]=="SIDEWAYS")
        info["confirmed"] = (analysis.get("direction")=="SIDEWAYS" and
            (m.get("weights") or {}).get("side")=="BOTH" and analysis.get("freshness")=="Live")
        if c["profit"] < cfg["min_credit"]:
            c["blocks"].append("Net credit below configured minimum")
        if m["regime"]!="SIDEWAYS":
            c["blocks"].append("Condor direction unconfirmed · compare a protected directional spread")
        if not info["confirmed"]:
            c["warnings"].append("Reduced confidence · trend or weighted breadth unconfirmed")

    if plus:
        info['capture']=cfg['capture']
        info['band']=delta_band(cfg,cfg['optimizer'])
        info['gap_preference']=sum(abs(wings[k]['width']-(cfg.get(k.lower()+'_gap') or cfg['gap'])) for k in ('PE','CE'))
    entry_window(c,info["sessions"],plus=plus)
    from .engine import target_amount
    target=target_amount(c["policy"],c["credit"],None,c["costs"])
    if target is not None and (target<=0 or c["profit"]<target):
        c["blocks"].append("TARGET NOT FEASIBLE · income above maximum profit")


def delta_band(cfg, profile):
    prefix={'BALANCED':'delta','HIGHER_CREDIT':'high','CONSERVATIVE':'cons'}[profile]
    return cfg[prefix+'_min'],cfg[prefix+'_max']


def components(c, profile):
    """Research points. Missing evidence earns no points, including absent event data."""
    cfg=c['budget']['requested']
    info=c['condor']
    lo,hi=delta_band(cfg,profile)
    h=info['history']
    pe,ce=info['deltas']
    balance=0
    if pe is not None and ce is not None:
        fit=sum(max(0,1-abs(abs(x)-(lo+hi)/2)/.12) for x in (pe,ce))/2
        balance=10*fit+5*max(0,1-10*max(0,abs(abs(pe)-abs(ce))-cfg['imbalance']))
    liquidity=0
    for l in c['legs']:
        depth=l.get('ask_qty' if l['transaction_type']=='BUY' else 'bid_qty') or 0
        if l.get('bid') and l.get('ask') and depth>=l['quantity']:
            liquidity+=3.75*max(0,1-10*(l['ask']/l['bid']-1))
    containment=0
    if h:
        weight=16 if profile=='CONSERVATIVE' else 12
        containment=weight*(1-h['touch']/100)+(20-weight)*h['aligned']
    ratio=min(1,c['ratio'])
    credit=min(1,c['profit']/max(1,c['budget']['basket_limit']))
    w={'CONSERVATIVE':16,'BALANCED':12,'HIGHER_CREDIT':8}[profile]
    return dict(direction=20 if c['aligned'] and info['confirmed'] else 10 if c['aligned'] else 0,
                history=containment,credit=w*ratio+(20-w)*credit,delta=balance,
                liquidity=liquidity,volatility=5 if info.get('stable_vol') else 0)


def score(c, profile):
    # Relative ranking preferences only. Eligibility is evaluated separately.
    info = c["condor"]
    if c['underlying']=='NIFTY':
        return sum(components(c,profile).values())
    low, high = BANDS[profile]
    pe, ce = info["deltas"]
    if pe is None or ce is None:
        fit = -20
    else:
        gap = abs(abs(pe)-abs(ce))
        # Use the same ten-point penalty per short at the boundary of
        # each preference band, regardless of that profile's band width.
        fit = -10*sum(abs(abs(d)-(low+high)/2)/((high-low)/2) for d in (pe,ce))
        fit -= (150 if profile=="BALANCED" else 60)*max(0,gap-c["budget"]["requested"]["imbalance"])
    h = info["history"]
    history = (1-h["touch"]/100 + .25*h["aligned"]) if h else 0
    liquidity = sum(max(0,1-l["bid"]/l["ask"]) if l.get("ask") and l.get("bid") else .1 for l in c["legs"])
    return (c["score"] + fit + (30 if profile=="CONSERVATIVE" else 15)*history
            + (30 if profile=="HIGHER_CREDIT" else 12)*min(1,c["ratio"])
            - 40*liquidity + (10*min(1,c["profit"]/c["margin"]) if c["margin"] else 0))


def premium_finalists(m, wings, policy, notes):
    """Merge descending wing credits without materialising the full cross product."""
    from heapq import merge
    from .engine import directional_side, evaluate, limit_price, require, target_amount
    from .strategy import validate

    lots = policy.get('lots', 1)
    require(type(lots) is int and 1 <= lots <= 4, 'Invalid lot count')
    cfg = validate(policy['risk'])
    cap = min(cfg['per_lot']*lots, 10000*lots, cfg['basket'], 25000)
    if m.get('remaining') is not None:
        cap = min(cap, m['remaining'])
    standard_live = m.get('live_entry') and not policy.get('serial') and not m.get('research')
    if standard_live and m.get('funds') is not None:
        cap = min(cap, m['funds'])

    def price(leg, buy):
        if m.get('research') and leg['source'] != 'Last depth':
            return leg['mark']
        if m.get('quick'):
            from .quick import limit
            return limit(leg,buy)
        return limit_price(leg, buy)

    def ordered(pairs):
        rows, excluded = [], []
        for pair in pairs:
            hedge, short = (m['chain'][s] for s in pair)
            if m.get('research'):
                if not all(l.get('mark') for l in (hedge, short)):
                    continue
            elif not all(l.get('bid') and l.get('ask') for l in (hedge, short)):
                continue
            # The shared budget calculation allocates half the basket fees per wing.
            if m.get('quick') and not all(l.get('last_price') for l in (hedge,short)):
                if 'Option LTP unavailable' not in notes:
                    notes.append('Option LTP unavailable')
                continue
            buy = price(hedge, True)
            points = price(short, False) - buy
            qty = short['lot_size']*lots
            costs = 2*(short['tick_size']+hedge['tick_size'])*qty + m['fees']*lots/2
            net = points*qty - costs
            width = abs(short['strike']-hedge['strike'])
            limit = min(cap, cfg[short['instrument_type'].lower()])
            if net > 0:
                # Prune impossible wings before computing full payoff and history.
                group = rows if width*qty-net <= limit+1e-7 else excluded
                group.append((-net, pair, buy*qty+costs, width*qty-net))
        # Keep a diagnostic when every width breaches a side cap.
        return sorted(rows) if rows else sorted(excluded)[:1]

    puts, calls = ordered(wings['PE']), ordered(wings['CE'])
    def combinations(put):
        for cost, call, call_debit, call_loss in calls:
            # Both hedges fill first. With only one short filled its wing's
            # loss still carries the other hedge's debit. Each includes half
            # the costs. This is a search filter, never an execution approval.
            peak=max(put[2]+call_debit,put[3]+call_debit,call_loss+put[2])
            yield put[0]+cost, put[1]+call, peak

    found = False
    rejected = None
    error = None
    for negative_net, symbols, peak in merge(*(combinations(p) for p in puts)):
        if rejected and policy.get('basis') in ('INR_NET_PROFIT','INR_PER_LOT'):
            if -negative_net + 1e-7 < target_amount(policy, 0, None):
                break
        if standard_live and rejected and peak>cap+1e-7:
            continue
        try:
            c = evaluate(m, symbols, policy)
        except ValueError as exc:
            error = str(exc)
            continue
        annotate(c, m, m.get('condor_history'))
        if (c['budget']['blocks'] or c['stage_loss'] > c['stage_cap']
                or (c['blocks'] and not m.get('research'))
                or any('TARGET NOT FEASIBLE' in b for b in c['blocks'])):
            fits_stage=not c['budget']['blocks'] and c['stage_loss']<=cap+1e-7
            if rejected is None or (standard_live and fits_stage and
                    (rejected['budget']['blocks'] or rejected['stage_loss']>cap+1e-7)):
                rejected = c
            # A global block must not freeze the comparison on a basket
            # that also fails the independent hedge and wing limits.
            common_block=(not m.get('research') and m['blocks']) or (m.get('condor_sessions') or 0)<=20
            if standard_live and directional_side(m['regime'])!='BOTH' and not policy.get('manual_trend'):
                common_block=True
            if common_block and (not standard_live or fits_stage or cap<=0):
                break
            continue
        found = True
        yield c
    if not found and rejected:
        yield rejected
    elif not found:
        notes.append(error or 'No priced four-leg match at the selected OTM distances and widths.')


def shortlist(m, wings, policy, notes):
    from .engine import evaluate, ranking_key
    pool = []
    error = None
    if m.get('underlying')=='NIFTY':
        # Bound the cross product while retaining listed choices for each width.
        for side,pairs in wings.items():
            widths={}
            for pair in pairs:
                hedge,short=(m['chain'][s] for s in pair)
                width=abs(short['strike']-hedge['strike'])
                group=widths.setdefault(width,[])
                if len(group)<6 and all(l.get('mark') if m.get('research') else l.get('bid') and l.get('ask')
                                        for l in (hedge,short)):
                    group.append(pair)
            wings[side]=[pair for group in widths.values() for pair in group]
    for put, call in product(wings["PE"], wings["CE"]):
        try:
            c = evaluate(m, put+call, policy)
        except ValueError as exc:
            error = str(exc)
            continue
        annotate(c,m,m.get("condor_history"))
        pool.append(c)
    if not pool:
        notes.append(error or "No listed four-leg match at these distances and gaps")
        return []
    # Limit broker margin lookups to two finalists per profile, deduplicated.
    finalists = {}
    for profile in BANDS:
        for c in pool:
            c["rank"] = score(c,profile)
        for c in sorted(pool,key=lambda x:(ranking_key(m,x),x['condor'].get('gap_preference',0)))[:3 if m.get("underlying")=="NIFTY" else 2]:
            finalists[c["id"]] = c
    return list(finalists.values())


def premium_comparisons(m, policy):
    """Read-only BANKNIFTY illustrations. Never return tickets or execution payloads.

    Look as close as 3% OTM to explain higher premiums. Reapply the actual
    configured distances and all risk checks on preview, review and submission.
    """
    from heapq import merge
    from .engine import evaluate, limit_price, target_amount
    from .index_spec import BANK
    from .strategy import bank_auto_width

    cfg = policy['risk']
    lots = policy.get('lots', 1)
    cap = min(10000*lots, cfg['per_lot']*lots, cfg['basket'], 25000)
    research = m.get('research')
    if not research and m['quality'] != 'LIVE':
        return []

    def quote(row, buy):
        if research:
            if not row.get('mark'):
                return None
            if row.get('source') != 'Last depth':
                return row['mark']
        elif (row.get('age') is None or not -1 <= row['age'] <= 15
              or (row.get('ask_qty' if buy else 'bid_qty') or 0) < row['lot_size']*lots):
            return None
        if not row.get('bid') or not row.get('ask') or row['ask'] < row['bid']:
            return None
        if not research and (row['ask']/row['bid']-1)*100 > m['spread_limit']:
            return None
        return limit_price(row, buy)

    def wings(kind, sign):
        index = {r['strike']:r for r in m['chain'].values()
                 if r['instrument_type']==kind and r['expiry']==m['expiry']}
        fixed = cfg.get(kind.lower()+'_gap')
        widths = BANK.gaps if bank_auto_width(BANK,cfg) and not fixed else (fixed or cfg['gap'],)
        result = []
        for strike, short in index.items():
            if sign*(strike-m['spot']) < m['spot']*.03:
                continue
            bid = quote(short, False)
            if not bid:
                continue
            qty = short['lot_size']*lots
            for width in widths:
                hedge = index.get(strike+sign*width)
                if not hedge or short['lot_size'] != hedge['lot_size']:
                    continue
                ask = quote(hedge, True)
                if not ask:
                    continue
                net = (bid-ask-2*(short['tick_size']+hedge['tick_size']))*qty-m['fees']*lots/2
                if 0 < net < width*qty:
                    result.append((-net, width*qty, qty, [hedge['tradingsymbol'],short['tradingsymbol']]))
        return sorted(result)

    if policy.get('basis') == 'PCT_MARGIN_RETURN':
        return []  # A margin quote is required to determine the target.
    floor = (target_amount(policy,0,None) if policy.get('basis') in
             ('INR_NET_PROFIT','INR_PER_LOT','MAX_NET_EXPIRY_PROFIT_TARGET',
              'EARLY_EXIT_REALIZED_NET_PROFIT','PCT_ALLOCATED_CAPITAL') else 0)
    calls = wings('CE', 1)
    def combinations(put):
        for call in calls:
            cost = put[0]+call[0]
            if -cost+1e-7 < floor:
                break
            if put[2]==call[2] and 0 < max(put[1],call[1])+cost <= cap+1e-7:
                yield cost, put[3]+call[3]

    rows = []
    pairs = merge(*(combinations(p) for p in wings('PE', -1)))
    if policy.get('serial') is True and floor:
        # Rank the whole comparison set, not just the richest three. For a
        # fixed INR floor, net credit and expiry loss are already checked.
        from heapq import nsmallest
        from .sequence import optimize
        prepared = {}
        def priority(pair):
            cost, symbols = pair
            legs = []
            for i,symbol in enumerate(symbols):
                buy = i%2==0
                if (symbol,buy) not in prepared:
                    leg = m['chain'][symbol]
                    prepared[symbol,buy] = dict(leg, option_type=leg['instrument_type'],
                        transaction_type='BUY' if buy else 'SELL',
                        quantity=leg['lot_size']*lots,price=quote(leg,buy))
                legs.append(prepared[symbol,buy])
            fee = m['fees']*lots + 2*sum(l['quantity']*l['tick_size'] for l in legs)
            return optimize(legs,fee)['peak'],cost
        pairs = nsmallest(3,pairs,key=priority)
    for _, symbols in pairs:
        try:
            c = evaluate(m, symbols, policy)
        except ValueError:
            continue
        target = target_amount(policy,c['credit'],None,c['costs'])
        if target is None or target <= 0 or c['profit'] < target or c['loss'] > cap:
            continue
        annotate(c,m)
        for kind, wing in c['budget']['sides'].items():
            minimum = cfg.get(kind.lower()+'_otm') or cfg['otm']
            if wing['otm']+1e-8 < minimum:
                c['blocks'].append(f"{kind} {wing['otm']:.2f}% OTM below configured {minimum}%")
        row = {key:c[key] for key in ('id','symbols','expiry','profit','loss','stage_loss','stage_cap','blocks','sequence')}
        row['legs'] = [{key:leg[key] for key in ('transaction_type','tradingsymbol','quantity','price')}
                       for leg in c['legs']]
        rows.append(row)
        if len(rows)==3:
            break
    return rows
