"""Deterministic BANKNIFTY payoff, contracts and ranking. Never sends orders."""
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from itertools import product
from math import isfinite
from statistics import mean
from nifty3.capital import assess, finite
from nifty3.market_analytics import midpoint
from nifty_options_engine.position_payoff import analyze
from nifty_options_engine.reconciliation import reconcile_nifty_hedge_allocations
from nifty_options_engine.risk_validator import calculate_nifty_portfolio_risk
from .market import require

STRATEGIES={'PE':'BULL_PUT_CREDIT_SPREAD','CE':'BEAR_CALL_CREDIT_SPREAD','BOTH':'IRON_CONDOR'}
from .index_spec import spec, PLUS
from .strategy import GAPS, validate, budgets
from .hcredit_limits import hcredit_limits
WIDTHS=(100,200,300,400,500)
INDEXES={'NIFTY','BANKNIFTY','FINNIFTY','MIDCPNIFTY','NIFTYNXT50'}


def liquidation(quote,quantity,now):
    """Sum executable cash across visible price levels for a signed position."""
    try:
        midpoint(quote,now,True)
        left=abs(quantity)
        cash=0
        for level in quote['depth']['buy' if quantity>0 else 'sell']:
            n=min(left,level['quantity'])
            if n<=0 or not finite(level['price']) or level['price']<=0:
                continue
            cash+=level['price']*n
            left-=n
            if left==0:
                return cash if quantity>0 else -cash
    except (TypeError,KeyError,IndexError,ValueError,AttributeError):
        pass
    return None


def _separate_reserve(legs, today):
    """LIVE TEST only. Check aggregate protection without inferring ownership.

    The existing book can change independently. Never lend its longs to the
    test, net its gains against the test or persist a strategy allocation.
    """
    from nifty_options_engine.reconciliation import normalize_leg
    from nifty_options_engine.risk_validator import _expiry_payoff_loss
    normalized=[normalize_leg(p) for p in legs]
    seen=set()
    groups={}
    issues=[]
    for leg in normalized:
        symbol=leg['tradingsymbol']
        if (not leg['valid'] or not symbol or symbol in seen or leg['expiry']<today.isoformat()
                or leg.get('exchange')!='NFO' or leg.get('product')!='NRML'
                or not leg.get('instrument_token') or not leg['quantity']
                or not leg['average_price'] or leg['average_price']<0):
            issues.append(f"{symbol or 'Unknown contract'} · verify NRML option, expiry, quantity and average fill")
            continue
        seen.add(symbol)
        groups.setdefault((leg['expiry'],leg['option_type']),[]).append(leg)
    if issues:
        return None,issues
    for (expiry,kind),wing in sorted(groups.items()):
        # A long at a more favourable strike also protects a short (debit
        # vertical). Count each unit once within its expiry and type. This
        # checks the existing book only, never the new condor's strike rules.
        longs=sum(max(0,leg['quantity']) for leg in wing)
        shorts=sum(max(0,-leg['quantity']) for leg in wing)
        if shorts>longs:
            issues.append(f'{expiry} {kind} · {shorts:g} short / {longs:g} long · {shorts-longs:g} uncovered units')
    if issues:
        return None,issues
    loss=_expiry_payoff_loss(normalized)
    if loss is None or not isfinite(loss):
        return None,['Existing expiry loss unavailable']
    return loss,[]


def portfolio(master,positions,orders,book,now,account,allocations,config,reserved,underlying='BANKNIFTY',*,separate=False):
    lookup={r['tradingsymbol']:r for r in master}
    blockers=[]
    by_index={k:[] for k in INDEXES}
    rows=[]
    for p in positions:
        symbol=p['tradingsymbol']
        m=lookup.get(symbol)
        if not m:
            blockers.append('Reconcile missing NFO metadata')
            continue
        name=m['name']
        if name not in INDEXES:
            continue
        if m['instrument_type'] not in ('CE','PE'):
            blockers.append('Index future needs risk review')
            continue
        leg=dict(p,account_id=account,expiry=str(m['expiry'])[:10],strike=m['strike'],
                 option_type=m['instrument_type'],instrument_token=m['instrument_token'])
        by_index[name].append(leg)
        if name==underlying:
            q=book.get('NFO:'+symbol,{})
            cash=liquidation(q,p['quantity'],now)
            avg=finite(p.get('average_price'))
            rows.append(dict(symbol=symbol,token=m['instrument_token'],qty=p['quantity'],expiry=leg['expiry'],
                        strike=m['strike'],kind=m['instrument_type'],average=avg,ltp=q.get('last_price'),
                        pnl=p.get('pnl'),realised=p.get('realised'),product=p['product'],
                        executable=cash-avg*p['quantity'] if cash is not None and avg else None))
    for o in orders:
        if o.get('status') not in ('COMPLETE','REJECTED','CANCELLED') and o.get('exchange')=='NFO':
            if lookup.get(o['tradingsymbol'],{}).get('name') in INDEXES|{None}:
                symbol=o['tradingsymbol']
                status=o.get('status')
                if status not in ('OPEN','TRIGGER PENDING','VALIDATION PENDING','CANCEL PENDING','MODIFY PENDING'):
                    status='unconfirmed'
                contract=symbol if symbol in lookup and symbol.isalnum() else 'unknown contract'
                blockers.append(f'Outstanding index order needs reconciliation · {contract} · {status}')
    total=reserved
    separate_reserve=0
    reserve_by_index={}
    for name,legs in by_index.items():
        if not legs and not (name=='NIFTY' and allocations):
            continue
        risk=calculate_nifty_portfolio_risk(legs,config=config,
            strategy_allocations=allocations if name=='NIFTY' else [])
        if risk['risk_status']!='PASS':
            reasons=risk['hard_block_reasons']
            # Only relax the missing strategy attribution check. Never override
            # a conflicting ledger, a pending order or another risk failure.
            if (separate and underlying=='BANKNIFTY' and name in ('BANKNIFTY','NIFTY')
                    and not (name=='NIFTY' and allocations)
                    and set(reasons)=={'CURRENT_RISK_UNKNOWN_OR_UNHEDGED'}):
                reserve,issues=_separate_reserve(legs,now.date())
                if reserve is not None:
                    total+=reserve
                    separate_reserve+=reserve
                    reserve_by_index[name]=reserve
                    continue
                blockers.extend(name+' · '+issue for issue in issues)
                # Allocation records are absent by definition here. Reporting
                # zero ledger allocation as zero physical coverage misleads.
                continue
            if 'CURRENT_RISK_UNKNOWN_OR_UNHEDGED' in reasons:
                blockers.append(name+' hedge ownership or quantity unresolved')
            for short in risk['reconciliation']['shorts']:
                if short['status']!='OPEN_SPREAD':
                    blockers.append(f"{short['short_symbol']} · verified hedge {short['hedge_quantity']} / {short['short_quantity']} units")
            blockers.extend(name+' · '+reason.replace('_',' ') for reason in reasons
                            if reason!='CURRENT_RISK_UNKNOWN_OR_UNHEDGED')
            if not reasons:
                blockers.append(name+' risk unverified')
        else:
            total+=risk['current_defined_max_loss']
    cap=min(60000,config['max_total_nifty_defined_loss_inr'])
    return dict(positions=rows,cap=cap,risk=None if blockers else total,separate_reserve=separate_reserve,
                reserve_by_index=reserve_by_index,
                remaining=None if blockers else max(0,cap-total),blocks=list(dict.fromkeys(blockers)))


def expiry_payoff(legs,cost,spot):
    signed=[dict(l,quantity=l['quantity']*(-1 if l['transaction_type']=='SELL' else 1),
                 average_price=l['price'],realised=-cost if i==0 else 0) for i,l in enumerate(legs)]
    snapshot=reconcile_nifty_hedge_allocations(signed,[])
    return analyze(snapshot['positions'],spot)


def limit_price(row,buy):
    tick=Decimal(str(row['tick_size']))
    px=Decimal(str(row['ask' if buy else 'bid']))
    steps=(px/tick).to_integral_value(rounding=ROUND_CEILING if buy else ROUND_FLOOR)
    return float(steps*tick)


def target_amount(policy,credit,margin,costs=0):
    basis=policy.get('basis','PCT_CREDIT_CAPTURED')
    value=finite(policy.get('value',35))
    require(value and value>0,'Target must be positive')
    if basis=='PCT_MAX_NET':
        require(value<=100,'Net profit capture must be at most 100%')
        return (credit-costs)*value/100
    if basis=='PERCENT_GROSS_CREDIT_CAPTURED':
        require(value<=100,'Credit capture must be at most 100%')
        return credit*value/100-costs
    if basis in ('MAX_NET_EXPIRY_PROFIT_TARGET','EARLY_EXIT_REALIZED_NET_PROFIT'):
        return value
    if basis=='INR_PER_LOT':
        lots=policy.get('lots',1)
        require(type(lots) is int and 1<=lots<=4,'Invalid target lot count')
        return value*lots
    if basis=='INR_NET_PROFIT':
        return value
    if basis=='PCT_CREDIT_CAPTURED':
        return credit*value/100
    if basis=='PCT_MARGIN_RETURN':
        return margin*value/100 if margin else None
    if basis=='PCT_ALLOCATED_CAPITAL':
        capital=finite(policy.get('capital'))
        return value*capital/100 if capital and capital>0 else None
    raise ValueError('Unknown profit basis')


def directional_side(regime):
    if regime in ('STRONG_BULL','MODERATE_BULL'):
        return 'PE'
    if regime in ('STRONG_BEAR','MODERATE_BEAR'):
        return 'CE'
    return 'BOTH' if regime=='SIDEWAYS' else None


def order_payloads(legs):
    return [dict(exchange='NFO',tradingsymbol=l['tradingsymbol'],quantity=l['quantity'],price=l['price'],order_type='LIMIT',
                   transaction_type=l['transaction_type'],product='NRML',variety='regular',validity='DAY')
              for l in sorted(legs,key=lambda l:l['transaction_type'])]


def evaluate(m, symbols, policy):
    require(len(symbols) in (2,4) and len(set(symbols))==len(symbols),'Select distinct listed legs.')
    require(all(s in m['chain'] for s in symbols),'Selected contract unavailable.')
    from .quick import limit
    legs=[]
    blocks=list(m['blocks'])
    if m.get('separate_positions') and any(p['symbol'] in symbols for p in m['positions']):
        blocks.append('LIVE TEST contract already held. Select four unused contracts.')
    lots=policy.get('lots',1)
    desk=spec(m)
    require(type(lots) is int and (1<=lots<=4 or m.get('research_size') and lots in (6,8,10)),'Invalid lot count')
    cfg=validate(policy.get('risk',{}),desk)
    research=m.get('research',False)
    if research:
        blocks.insert(0,'Market closed · indicative prices only')
    elif m['quality']!='LIVE':
        blocks.append('Market closed or stale spot')
    if not m['iv']:
        blocks.append('Expiry IV unavailable')
    for i,s in enumerate(symbols):
        r=m['chain'][s]
        if desk==PLUS:
            require(r.get('underlying')=='NIFTY','Wrong index contract')
        buy=i%2==0
        require(r.get('tradingsymbol')==s and r.get('instrument_token') and finite(r.get('tick_size')) and r['tick_size']>0
                and r.get('instrument_type') in ('PE','CE'),'Invalid option metadata')
        qty=r['lot_size']*lots
        require(r['expiry']==m['expiry'] and int(qty)==qty and qty>0,'Expiry or lot mismatch')
        if research:
            require(r.get('mark'),'Last-session price unavailable for '+s)
            legs.append(dict(r,quantity=int(qty),option_type=r['instrument_type'],
                             transaction_type='BUY' if buy else 'SELL',
                             price=limit_price(r,buy) if r['source']=='Last depth' else r['mark'],product='NRML'))
            continue
        require(r.get('bid') and r.get('ask'),'No executable bid/ask on '+s)
        if r['age'] is None or not -1<=r['age']<=15:
            from .hcredit import deep_buy_allowed
            if not deep_buy_allowed(r,policy.get('hcredit'),buy):
                blocks.append('Stale leg quotes')
        if r['ask_qty' if buy else 'bid_qty']<qty or (r['ask']/r['bid']-1)*100>m['spread_limit']:
            blocks.append('Depth or spread outside limits')
        if not r.get('iv'):
            blocks.append('Leg IV unavailable')
        legs.append(dict(r,quantity=int(qty),option_type=r['instrument_type'],transaction_type='BUY' if buy else 'SELL',
                         price=m.get('confirmed_prices',{}).get(s) or (limit(r,buy or m.get('hcredit')) if m.get('quick') and not
                             any((policy.get('hcredit') or {}).get(k) for k in ('smart','cmp')) else limit_price(r,buy)),product='NRML'))
    require(len({r['quantity'] for r in legs})==1,'Lots differ')
    kinds=[]
    widths=[]
    for hedge,short in zip(legs[::2],legs[1::2]):
        kind=short['option_type']
        sign=1 if kind=='CE' else -1
        width=sign*(hedge['strike']-short['strike'])
        require(kind==hedge['option_type'] and kind not in kinds and width in (m.get("nhc_widths",desk.gaps) if desk==PLUS else WIDTHS+GAPS+((1000,1200) if m.get('hcredit') else ())), 'Invalid hedge direction or width')
        # Only the dedicated server-validated far-month fly/condor permits ATM shorts.
        if not m.get('hcredit'):
            require(sign*(short['strike']-m['spot'])>0,'Short must be OTM')
        require(short['price']>hedge['price']>0,'Non-positive wing credit')
        kinds.append(kind)
        widths.append(width)
    key='BOTH' if len(kinds)==2 else kinds[0]
    qty=legs[0]['quantity']
    slippage=2*sum(l['tick_size']*qty for l in legs)
    costs=m['fees']*lots+slippage
    payoff=expiry_payoff(legs,costs,m['spot'])
    profit,loss=payoff['peak'],payoff['loss']
    require(isfinite(loss) and profit>0 and loss>0 and not payoff['uncovered'],'Credit after costs or risk invalid')
    # Also bound the long-only debit and either short filling alone.
    # The second wing's potential credit cannot fund the first wing's risk.
    debit=sum(l['price']*qty for l in legs[::2])+costs
    staged=max([loss,debit]+[debit+(width-short['price'])*qty for width,short in zip(widths,legs[1::2])])
    plan=None
    if desk.symbol=='BANKNIFTY' and len(legs)==4 and (policy.get('positional') is True or
            (policy.get('hcredit') or {}).get('smart') is True):
        from .sequence import optimize
        plan=optimize(legs,costs)
        plan['standard_peak']=staged
        if policy.get('serial') is True:
            staged=max(loss,plan['peak'])
    # Only the server-selected HCredit desk can use its own stage/wing policy.
    hc=policy.get('hcredit') if desk.symbol=='BANKNIFTY' and m.get('hcredit') else None
    limits=hcredit_limits(hc,lots) if hc and 'stage' in hc else None
    if limits:
        for name,prior in m.get('hc_approved_caps',{}).items():
            limits[name]=min(limits[name],prior)
    budget=budgets(m,legs,lots,cfg,loss,profit,hc_limits=limits)
    blocks.extend(budget['blocks'])
    nh=m.get('nhc_limits') if desk==PLUS and m.get('hcredit') else None
    stage_cap=min((nh['stage'] if nh else 10000)*lots,25000,cfg['per_lot']*lots,cfg['basket'])
    if limits:
        stage_cap=min(limits['stage'],m.get('partial_cap',limits['stage']))
    if m.get('live_entry') and staged>min(stage_cap,m['remaining'] or 0,m.get('funds') or 0):
        blocks.append('Intermediate hedge or single-wing risk exceeds LIVE allowance')
    if policy.get('basis')=='INR_PER_LOT':
        target=target_amount(policy,payoff['credit'],None)
        budget['exit_ceiling']=(profit-target)/qty if profit>=target else None
        if profit<target:
            blocks.append('TARGET NOT FEASIBLE · net profit target unavailable or above max profit')
    elif policy.get('configured') and cfg['exit_debit'] is not None and policy.get('basis')!='PCT_MARGIN_RETURN':
        target=target_amount(policy,payoff['credit'],None,costs)
        if target and budget['early_profit']<target:
            blocks.append('TARGET NOT FEASIBLE at configured exit debit')
    if loss>25000:
        blocks.append('Basket risk exceeds INR 25,000')
    if not nh and loss>10000*lots:
        blocks.append('Per-lot loss exceeds ₹10,000')
    if m['remaining'] is None or loss>m['remaining']:
        blocks.append('Combined portfolio risk unverified or exceeded')
    regime=m['regime']
    aligned=key==directional_side(regime)
    warnings=[]
    if not aligned:
        # Explicit manual selection only. No exception for unverified direction,
        # active volatility expansion, account, liquidity or capital blocks.
        if (m.get('quick') or policy.get('manual_trend') is True) and regime in ('STRONG_BULL','STRONG_BEAR','MODERATE_BULL','MODERATE_BEAR','SIDEWAYS'):
            warnings.append('Manual countertrend review · higher directional risk')
        else:
            blocks.append('Trend conflict or insufficient confirmation')
    if not m.get('hcredit') and not 20<=m['dte']<=45:
        blocks.append('Outside preferred DTE')
    if policy.get('holding','POSITIONAL') not in ('POSITIONAL','INTRADAY'):
        raise ValueError('Invalid holding period')
    stop=finite(policy.get('stop',3000))
    require(stop and stop>0,'Stop must be positive')
    liquid=not research and not any('Depth' in b for b in blocks)
    # No points for unavailable event evidence. Scores are never probabilities.
    score=25*aligned+15*(aligned and not regime.startswith('MODERATE'))+15*bool(m['iv'])+15*min(1,profit/loss)+10*liquid+10*(loss<=(m['remaining'] or 0))
    distance=mean(abs(abs(l.get('delta',0))-(.045 if i%2==0 else .13)) for i,l in enumerate(legs))
    payloads=[] if research else order_payloads(legs)
    return dict(spot_key=desk.spot,underlying=desk.symbol,budget=budget,id='|'.join(symbols)+'@'+str(qty),lots=lots,stage_cap=min(stage_cap,m['remaining'] or 0,m.get('funds') or 0) if m.get('live_entry') else stage_cap,symbols=symbols,strategy_type=STRATEGIES[key],side=key,legs=legs,
                order_payloads=payloads,profit=profit,loss=loss,credit=payoff['credit'],costs=costs,
                sequence=plan,entry_outlay=debit,stage_loss=staged,configured_stage_cap=stage_cap,
                slippage=slippage,ratio=profit/loss,width_ratio=payoff['credit']/(max(widths)*qty),
                roots=payoff['roots'],points=payoff['points'],score=round(score,2),rank=score-15*distance,
                expiry=m['expiry'],dte=m['dte'],spot=m['spot'],blocks=list(dict.fromkeys(blocks)),policy=policy,warnings=warnings,
                stop=stop,margin=None,target=None,aligned=aligned,liquid=liquid)


def margin_check(kite,m,c):
    try:
        # Kite includes current broker positions. Only project outstanding orders.
        filled=m.get('confirmed_prices',{})
        pending=[p for p in c['order_payloads'] if p['tradingsymbol'] not in filled]
        if c.get('sequence') and c['policy'].get('serial') is True:
            pending.sort(key=lambda p:c['sequence']['symbols'].index(p['tradingsymbol']))
        if m.get('quick'):
            from .quick import funding
            c['margin']=funding(kite,pending,details=c)
        else:
            raw=kite.basket_order_margins(pending)
            vals=[finite(raw[k]['total']) for k in ('initial','final')]
            if all(v and v>0 for v in vals):
                c['margin']=max(vals)
    except Exception:
        pass
    gate=assess(c['margin'],c['loss'],m['margin'],m['funds'])
    c['blocks']+=gate['reasons']
    if 'nhc_limits' in m:
        from .quick import nhc_capacity
        capacity=nhc_capacity(m['margin'],m.get('debits'))
        c['account_margin']=capacity
        if capacity['headroom'] is None:
            c['blocks'].append('Kite account margin utilisation unavailable')
        elif c['margin'] and c['margin']>capacity['headroom']:
            c['blocks'].append('Used plus peak exceeds 50% of total Kite margin')
    elif c['margin'] and c['margin']>(m['funds'] or 0):
        c['blocks'].append('Basket margin exceeds live funds')
    cfg=c['budget']['requested']
    cap=min(25000,cfg['basket'],m['remaining'] or 0)
    per_lot=max([c['loss']]+[w['loss'] for w in c['budget']['sides'].values()])/c['lots']
    c['risk_lots']=max([0]+[i for i in range(1,5) if per_lot<=c['budget']['per_lot']
        and c['loss']*i/c['lots']<=cap and all(w['loss']*i/c['lots']<=min(cap,w['requested'])
        for w in c['budget']['sides'].values())])
    c['target']=target_amount(c['policy'],c['credit'],c['margin'],c['costs'])
    if (c['policy'].get('configured') and c['policy'].get('basis')=='PCT_MARGIN_RETURN'
            and c['budget']['early_profit'] is not None and c['target'] and c['budget']['early_profit']<c['target']):
        c['blocks'].append('TARGET NOT FEASIBLE at configured exit debit')
    if (not c['target'] or c['target']<=0 or c['target']>c['profit']) and c['policy'].get('basis')!='INR_PER_LOT':
        c['blocks'].append('TARGET NOT FEASIBLE · net profit target unavailable or above max profit')
    c['eligible']=not c['blocks']
    if m.get('quick'):
        from .quick import gates
        gates(m,c)
    return c


def ranking_key(m,c):
    if m.get('research'):
        return (bool(c['budget']['blocks']),any('TARGET NOT FEASIBLE' in b for b in c['blocks']),c['stage_loss']>c['stage_cap'] or not 20<=m['dte']<=45,
                not c['aligned'],-c['rank'],-c['ratio'])
    return (bool(c['budget']['blocks']),bool(c['blocks']),-c['rank'],-c['ratio'])


def rank(m,policy):
    index={(v['instrument_type'],v['strike']):k for k,v in m['chain'].items()}
    result={}
    for kind,direction in [('PE',-1),('CE',1)]:
        pool=[]
        for (side,k),symbol in index.items():
            if side!=kind or direction*(k-m['spot'])<=0:
                continue
            for width in WIDTHS:
                hedge=index.get((side,k+width*direction))
                if hedge:
                    try:
                        pool.append(evaluate(m,[hedge,symbol],policy))
                    except ValueError:
                        continue
        result[kind]=sorted(pool,key=lambda c:ranking_key(m,c))[:5]
    pool=[]
    for pe,ce in product(result['PE'],result['CE']):
        try:
            pool.append(evaluate(m,pe['symbols']+ce['symbols'],policy))
        except ValueError:
            pass
    result['BOTH']=sorted(pool,key=lambda c:ranking_key(m,c))[:1]
    return result


def stresses(m,master,positions,book,now):
    """Change from mids, same instant. Independent spot shocks, constant forward basis."""
    from datetime import date
    from nifty3.options_analytics import price, solve
    from .market import RATE
    shocks={'Both −3%':(-.03,-.03,0),'Banks −5%, Nifty −1%':(-.05,-.01,0),
            'Banks +5%, Nifty +1%':(.05,.01,0),'Both +3%':(.03,.03,0),'IV +5 pts':(0,0,.05)}
    changes=dict.fromkeys(shocks,0.)
    lookup={r['tradingsymbol']:r for r in master}
    for pos in positions:
        instrument=lookup.get(pos['tradingsymbol'])
        if not instrument:
            return None
        name=instrument['name']
        if name not in INDEXES:
            continue
        try:
            if name not in ('BANKNIFTY','NIFTY'):
                return None
            expiry=str(instrument['expiry'])[:10]
            future=next(r for r in master if r['name']==name and r['instrument_type']=='FUT' and str(r['expiry'])[:10]==expiry)
            b,a,*_=midpoint(book['NFO:'+future['tradingsymbol']],now,True)
            f=(a+b)/2
            b,a,*_=midpoint(book['NFO:'+pos['tradingsymbol']],now,True)
            mid=(a+b)/2
            k,kind=instrument['strike'],instrument['instrument_type']
            years=(date.fromisoformat(expiry)-now.date()).days/365
            iv=solve(f,k,years,RATE,mid,kind)
            for label,(bank,nifty,vol) in shocks.items():
                move=bank if name=='BANKNIFTY' else nifty
                changes[label]+=pos['quantity']*(price(f*(1+move),k,years,RATE,iv+vol,kind)-mid)
        except (ValueError,KeyError,IndexError,TypeError,StopIteration):
            return None
    return [(label,nifty if spec(m)==PLUS else move,vol,changes[label]) for label,(move,nifty,vol) in shocks.items()]


def stress_candidate(m,c):
    from nifty3.options_analytics import price
    from .market import RATE
    if not m.get('stress') or not m['forward'] or any(not l.get('iv') for l in c['legs']):
        return None
    def estimate(move,vol):
        return sum(l['quantity']*(1 if l['transaction_type']=='BUY' else -1)*
                   (price(m['forward']['price']*(1+move),l['strike'],m['dte']/365,RATE,
                          l['iv']/100+vol,l['option_type'])-l['price']) for l in c['legs'])-c['costs']
    return {label:existing+estimate(move,vol) for label,move,vol,existing in m['stress']}

