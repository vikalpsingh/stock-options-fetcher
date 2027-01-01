"""Read-only contract and simultaneous assignment checks. No order authority."""
from datetime import date
from math import sqrt, isfinite
from income_cash_policy import assess, dec, plan
from nifty_options_engine.market_session import get_nse_market_session
from .monthly_score import RULES, EVENTS
from .monthly_store import bucket, expectancy


def contracts(master,name,today,cmp):
    groups={}
    for m in master.values():
        if m['name']!=name or m['instrument_type']!='PE':continue
        day=date.fromisoformat(str(m['expiry'])[:10])
        offset=(day.year-today.year)*12+day.month-today.month
        if offset in (0,1) and (day-today).days>=max(25,RULES.min_days) and 0<float(m['strike'])<=cmp*(1-max(8,RULES.min_otm)/100):
            groups.setdefault(day,[]).append(m)
    return [m for day in sorted(groups) for m in sorted(groups[day],key=lambda x:-float(x['strike']))[:RULES.max_strikes]]


def observation(name,f,p,today):
    if name not in ('HBLENGINE','TDPOWERSYS') and 'activation' not in f:return True
    try:
        start=date.fromisoformat(str(int(f['activation'])))
        return sum(start<=date.fromisoformat(s)<today for s in set(p['sessions']))>=RULES.observation
    except (ValueError,KeyError,TypeError):return False


def evaluate_put(m,q,spot,row,approval,now,config,greeks,history):
    f,p=row['facts'],row['price']
    name=m['name']
    expiry=date.fromisoformat(str(m['expiry'])[:10])
    days=(expiry-now.date()).days
    strike=float(m['strike'])
    bid=float(q['depth']['buy'][0]['price'])
    cmp=float(spot['last_price'])
    iv,delta=greeks(bid,cmp,strike,days/365,RULES.rate)
    if not all(isfinite(x) for x in (delta,iv)) or not -1<delta<0 or iv<=0:
        raise ValueError('Unavailable IV or put delta')
    checked=min((row['sources'][k]['at'] for k in EVENTS if k in row['sources']),default=None)
    coverage=str(int(f.get('events_through',0)))
    through=date.fromisoformat(coverage).isoformat() if len(coverage)==8 else ''
    stable=p['stable'] and cmp>=p['support'] and cmp>=p['cmp']*.98
    evidence=dict(source='Kite + verified Investing observations',timestamp=q.get('timestamp'),
        sector=row['sector'],contract=m['tradingsymbol'],delta=delta,support=p['support'],
        stabilization_confirmed=stable,breakdown=not stable,ownership_quality_verified=row['strict'],
        valuation_verified=row['checks']['valuation'][-1],fundamentals_healthy=row['strict'],
        events_clear=f.get('events_clear')==1,events_checked_at=checked,events_through=through,
        fno_allowed=f.get('fno_allowed')==1,financial_type='LENDER' if f['lender'] else 'INDUSTRIAL',
        fundamentals_asof=row['sources']['profit']['period'],growth_pct=f['earnings_5y'],profit=f['profit'])
    for k in ('debt_equity','operating_cash_flow','gnpa_pct','nnpa_pct','capital_adequacy_pct','credit_cost_pct'):
        if k in f:evidence[k]=f[k]
    r=assess(m,q,spot,approval,evidence,now,config)
    reasons=r['reasons']
    if not get_nse_market_session(now)['regular_session_open']:reasons.append('Market closed')
    if not observation(name,f,p,now.date()):reasons.append('Verify activation and five completed F&O sessions')
    if not approval.get('approved') or not approval.get('ceiling'):reasons.append('OWNERSHIP NOT APPROVED · price required')
    if not RULES.min_delta<=abs(delta)<=RULES.max_delta:reasons.append('Outside 0.15–0.20 delta band')
    if r['dte']<25 or days!=r['dte']:reasons.append('Invalid expiry')
    if 'effective_entry' not in r:
        r['eligible']=False
        return r
    effective=float(r['effective_entry'])
    if approval.get('ceiling') and dec(r['effective_entry'])>dec(approval['ceiling']):
        reasons.append('Above approved effective price')
    if effective>row['maximum']:reasons.append('WAIT FOR BETTER VALUATION')
    if row['sector'] in ('UNKNOWN','OTHER',''):reasons.append('Verify sector')
    if row.get('market_risk') or not stable:reasons.append('WATCH FOR STABILISATION')
    if f.get('sector_breakdown') is None:reasons.append('Sector direction unverified')
    if row.get('score',RULES.minimum)<RULES.minimum:reasons.append('Below monthly research threshold')
    if float(r['net'])<=0:reasons.append('WAIT FOR BETTER PREMIUM')
    if int(q['depth']['sell'][0]['quantity'])<r['lot']:reasons.append('Ask depth insufficient')
    spread=100*(float(r['ask'])-bid)/bid
    monthly=float(r['yield_pct'])*30/days
    cushion=100*(1-effective/cmp)
    move=cmp*iv*sqrt(days/365)
    edge=expectancy(history,bucket(name,days,delta,p['regime'],p['correction']))
    if edge['expectancy'] is not None and edge['expectancy']<0:reasons.append('Negative net expectancy')
    parts=dict(acquisition=min(25,max(0,cushion*2)),premium=min(20,max(0,monthly*20)),
               support=10*int(stable)+10*int(strike<p['support']),
               downside=5*int(strike<=cmp-move)+5*int(cushion>=-p['worst20'])+5*(1-abs(delta)),
               liquidity=max(0,10-10*spread/max(.01,float(config['spread_pct']))),
               diversification=10*(1-row['exposure']))
    score=round(sum(parts.values()),2)
    r.update(eligible=not reasons,parts=parts,score=score,monthly=monthly,cushion=cushion,move=move,
             spread_pct=spread,oi=q.get('oi'),volume=q.get('volume'),
             bid_depth=q['depth']['buy'][0]['quantity'],quote_at=str(spot.get('timestamp')),
             iv=iv,stress_pct=max(0,-float(r['scenario35']))/float(r['assignment'])*100,
             rank=[score,edge['expectancy'] or 0,-abs(days-RULES.target_days),-spread],**edge)
    return r


def exposures(holdings,sectors,cash):
    stocks={}
    groups={}
    for h in holdings:
        qty=int(h['quantity'])+int(h.get('t1_quantity',0))
        if not qty:continue
        value=dec(h['last_price'])*qty
        if value<=0:raise ValueError('Unverified holding value')
        name=h['tradingsymbol']
        stocks[name]=stocks.get(name,0)+value
        group=sectors.get(name,'UNKNOWN')
        groups[group]=groups.get(group,0)+value
    return stocks,groups,sum(stocks.values())+dec(cash['cash'])


def fund(kite,candidates,cash,config,portfolio):
    stocks,groups,base=portfolio
    margin=dec(cash['margin'])
    chosen=[]
    used=dec(0)
    for r in sorted((x for x in candidates if x['eligible']),key=lambda x:x['rank'],reverse=True):
        name,group=r['symbol'],r['sector']
        if any(x['symbol']==name for x in chosen):continue
        obligation=dec(r['assignment'])
        sector=groups.get(group,0)+groups.get('UNKNOWN',0)+dec(cash['reserve'])
        sector+=sum(dec(x['assignment']) for x in chosen if x['sector']==group)
        r.update(holding=float(stocks.get(name,0)),sector_after=float(sector+obligation),
                 shares=r['lot'],stock_after=float(stocks.get(name,0)+obligation))
        reason=None
        if name in cash['blocked']:reason='Existing or pending short put'
        elif stocks.get(name,0)+obligation>base*dec(config['stock_cap_pct'])/100:reason='Stock exposure cap'
        elif sector+obligation>base*dec(config['sector_cap_pct'])/100:reason='Sector exposure cap including unmapped holdings'
        elif len(chosen)>=3:reason='Outside funded top three'
        else:
            _,funded=plan(chosen+[r],cash,config,idea_limit=3)
            if r not in funded:reason=r.get('funding_reason','Insufficient cash')
        if not reason:
            try:
                preview=kite.basket_order_margins([dict(exchange='NFO',tradingsymbol=r['contract'],
                    transaction_type='SELL',product='NRML',variety='regular',order_type='LIMIT',
                    quantity=r['lot'],price=float(r['bid']))])
                required=max(dec(preview[k]['total']) for k in ('initial','final'))
                if required<=0 or used+required>margin:reason='Broker margin insufficient'
                else:
                    used+=required
                    r['required_margin']=float(required)
            except Exception:reason='Broker margin unavailable'
        if reason:
            r['eligible']=False
            r['reasons'].append(reason)
        else:chosen.append(r)
    return chosen

