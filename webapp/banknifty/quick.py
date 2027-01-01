"""BANKNIFTY V6 review calculations. No authority to submit broker orders."""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from datetime import datetime
from nifty3.capital import finite
from .market import require


def limit(contract,buy):
    # Half ticks round up. Never round a short below the requested 1% markup.
    last=finite(contract.get('last_price'))
    require(last and last>0,'Option LTP unavailable. Refresh quotes.')
    tick=Decimal(str(contract['tick_size']))
    raw=Decimal(str(last))*(1 if buy else Decimal('1.01'))
    price=(raw/tick).to_integral_value(rounding=ROUND_HALF_UP if buy else ROUND_CEILING)*tick
    require(price>0,'Invalid option LIMIT')
    return float(price)


def connectivity(kite,master,body,clock):
    from app_time import get_quote_age_seconds
    result=dict(auth=False,contracts=False,quotes=False,margin=False)
    try:
        profile=kite.profile()
        result['auth']=bool(profile.get('user_id') and 'NFO' in profile['exchanges'] and 'NRML' in profile['products'])
        symbols=body['symbols']
        lots=body['lots']
        require(type(lots) is int and 1<=lots<=4 and isinstance(symbols,list)
                and len(symbols) in (2,4) and len(set(symbols))==len(symbols),'Selection required')
        listed={l['tradingsymbol']:l for l in master if l.get('exchange')=='NFO' and l.get('name')=='BANKNIFTY'
                and str(l['expiry'])[:10]==body['expiry'] and l.get('instrument_type') in ('PE','CE')}
        legs=[listed[s] for s in symbols]
        require(len({l['lot_size'] for l in legs})==1 and len({l['instrument_type'] for l in legs})==len(legs)//2,'Invalid legs')
        for h,s in zip(legs[::2],legs[1::2]):
            require(h['instrument_type']==s['instrument_type'] and
                    (h['strike']-s['strike'])*(1 if s['instrument_type']=='CE' else -1)>0,'Invalid protection')
        result['contracts']=True
        book=kite.quote(['NFO:'+s for s in symbols])
        payload=[]
        for i,l in enumerate(legs):
            q=book['NFO:'+l['tradingsymbol']]
            age=get_quote_age_seconds(q,clock())
            require(age is not None and -1<=age<=15 and q['depth']['buy'] and q['depth']['sell'],'Stale quote')
            payload.append(dict(exchange='NFO',tradingsymbol=l['tradingsymbol'],transaction_type='SELL' if i%2 else 'BUY',
                                variety='regular',product='NRML',order_type='LIMIT',quantity=lots*l['lot_size'],
                                price=limit(dict(l,last_price=q['last_price']),i%2==0)))
        result['quotes']=True
        equity=kite.margins()['equity']
        estimate=kite.basket_order_margins(payload[::2]+payload[1::2])
        result['margin']=bool(equity['enabled'] and finite(equity['available']['live_balance']) is not None
                              and all(finite(estimate[k]['total'])>0 for k in ('initial','final')))
    except Exception:
        pass  # Never expose SDK errors, broker identifiers or profile data.
    return dict(checks=result,writes=0)


def funding(kite,pending,details=None):
    # A prefix can need more funding than either endpoint of the final basket.
    peak=0
    for i in range(1,len(pending)+1):
        raw=kite.basket_order_margins(pending[:i])
        for k in ('initial','final'):
            value=finite(raw[k]['total'])
            # Some hedge-only previews return a negative portfolio delta. For NHC
            # require independent broker evidence and never spend the implied release.
            if (k=='final' and value is not None and value<0 and i<len(pending)
                    and details and details.get('policy',{}).get('nhc')
                    and all(o['transaction_type']=='BUY' for o in pending[:i])):
                standalone=kite.basket_order_margins(pending[:i],consider_positions=False)
                amounts=[finite(standalone[t]['total']) for t in ('initial','final')]
                require(all(v is not None and v>0 for v in amounts),'Unverified standalone hedge funding')
                value=max(*amounts,sum(o['quantity']*o['price'] for o in pending[:i]))
                details['standalone_hedge_check']=True
            require(value is not None and value>0,'Invalid staged margin')
            if details is not None and i==len(pending) and k=="initial" and (details.get('policy',{}).get('hcredit') or details.get('policy',{}).get('nhc')):
                details["initial_margin"]=value
            if details is not None and i==len(pending) and k=="final":
                details["final_margin"]=value
            peak=max(peak,value)
    return peak


def nhc_capacity(net,debits):
    # Kite net already excludes utilised margin. Never add collateral again.
    net,used=finite(net),finite(debits)
    total=finite(net+used) if net is not None and used is not None else None
    if total is None or total<=0:
        return dict(used=used,total=total,cap=None,headroom=None)
    used=max(0,used)
    cap=total*.5
    return dict(used=used,total=total,cap=cap,headroom=max(0,min(net,cap-used)))


def gates(m,c):
    cfg=c['budget']['requested']
    ranges={}
    for side,w in c['budget']['sides'].items():
        actual=(w['short']-m['spot'])*(1 if side=='CE' else -1)*100/m['spot']
        ranges[side]=dict(actual=actual,minimum=cfg.get(side.lower()+'_otm') or cfg['otm'],maximum=8)
    need=sum(o['quantity']*o['price'] for o in c['order_payloads'] if o['transaction_type']=='BUY'
             and o['tradingsymbol'] not in m.get('confirmed_prices',{}))
    target=c['target']
    floor=(target or 0)+(cfg.get('exit_debit') or 0)*c['legs'][0]['quantity']
    configured=floor
    floor=max(configured,c['profit']-m['max_drop'])
    cash=m.get('cash')
    capacity=(nhc_capacity(m['margin'],m.get('debits'))['headroom'] if 'nhc_limits' in m
              else min(m['funds'] or 0,(m['margin'] or 0)*.5))
    peak=c.get('margin')
    remaining=m.get('remaining')
    def verdict(known,ok):
        return 'UNAVAILABLE' if not known else 'PASS' if ok else 'FAIL'
    checks=dict(otm=verdict(m['quality']=='LIVE',m.get('hcredit') or all(r['minimum']-1e-8<=r['actual']<=8+1e-8 for r in ranges.values())),
                profit=verdict(target is not None,c['credit']>0 and (target or 0)>0 and floor>0 and c['profit']>=floor),
                margin=verdict(all(v is not None for v in (peak,cash,m['margin'],m['funds'],capacity)),
                               bool(peak and 0<peak<=(capacity or 0) and need<=(cash or 0))),
                loss=verdict(remaining is not None,not c['budget']['blocks'] and
                             max(c['stage_loss'],c['loss'])<=min(c['stage_cap'],remaining or 0,m['partial_cap'])))
    for key,message in zip(checks,('Short outside configured OTM range','TARGET NOT FEASIBLE',
                                   'Peak margin or protective cash insufficient','Stage, wing or account loss limit exceeded')):
        if key=='margin' and 'nhc_limits' in m and checks[key]=='FAIL':
            # margin_check already reports the account-wide cap separately.
            if need>cash:
                c['blocks'].append('Insufficient protective cash for hedge premiums')
            if peak and peak>m['margin']:
                c['blocks'].append('Peak exceeds Kite available margin')
            continue
        if checks[key]!='PASS':
            c['blocks'].append(message if checks[key]=='FAIL' else key.upper()+' unavailable')
    c['quick']=dict(version=6,configured_floor=configured,initial_net=c['profit'],partial_cap=m['partial_cap'],
                    costs=c['costs'],lots=c['lots'],expiry=c['expiry'],stage=c['stage_loss'],checks=checks,ranges=ranges,cash=cash,premium=need,floor=floor,
                    deterioration=max(0,c['profit']-floor),peak=peak,loss=c['loss'],pricing='STRICT_LTP',
                    entry_seconds=m['entry_seconds'],hedge_seconds=m['hedge_seconds'])
    c['eligible']=not c['blocks']


def verify_clock(row,now):
    require(not row.get('withdrawn') and row.get('countdown') and
            10<=(now-datetime.fromisoformat(row['countdown'])).total_seconds()<=90,
            'Start and complete the 10-second countdown. Review cancelled or expired.')


def expired(row,now):
    approval=row.get('approval_v6')
    if not approval or not row.get('basket_consent'):
        return False
    elapsed=(now-datetime.fromisoformat(row['basket_consent'])).total_seconds()
    # Conservative clock starts at consent, including time waiting for hedge fills.
    hedged_only=any(l['filled'] and l['payload']['transaction_type']=='BUY' for l in row['legs']) and not any(
        l['filled'] and l['payload']['transaction_type']=='SELL' for l in row['legs'])
    return elapsed>=approval['entry_seconds'] or hedged_only and elapsed>=approval['hedge_seconds']



def record_progress(row,now):
    """Observation times are server reconciliation times, not exchange timestamps."""
    approval=row.get('approval_v6')
    if not approval or not row.get('basket_consent'):
        return
    stats=row.setdefault('execution_metrics',{})
    elapsed=max(0,(now-datetime.fromisoformat(row['basket_consent'])).total_seconds())
    filled=projected=0
    buys=[l for l in row['legs'] if l['payload']['transaction_type']=='BUY']
    shorts=[l for l in row['legs'] if l['payload']['transaction_type']=='SELL']
    complete=lambda legs:all(l['status']=='COMPLETE' and l['filled']==l['payload']['quantity'] for l in legs)
    for key,observed in [('first_hedge',any(l['filled'] for l in buys)),('hedged',complete(buys)),
                         ('first_short',any(l['filled'] for l in shorts)),('complete',complete(row['legs']))]:
        if observed:
            stats.setdefault(key,round(elapsed,3))
    for leg in row['legs']:
        p=leg['payload']
        sign=1 if p['transaction_type']=='SELL' else -1
        filled+=sign*leg['filled']*leg['average']
        projected+=sign*(p['quantity']-leg['filled'])*p['price']
        if 0<leg['filled']<p['quantity']:
            stats['partial']=True
    amended=[a for a in row.get('amend_history',[]) if a['result']=='LIMIT confirmed']
    stats.update(filled_credit=filled,projected_net=None if row.get('entry_stop') else filled+projected-approval['costs'],
                 rejected=sum(l['status']=='REJECTED' for l in row['legs']),
                 cancelled=sum(l['status']=='CANCELLED' for l in row['legs']),modifications=len(amended),
                 mean_change=sum(abs(a['price']-a['old']) for a in amended)/len(amended) if amended else None)
    if complete(row['legs']):
        stats['credit_drop']=approval['initial_net']-(filled-approval['costs'])


def partial_funding(coord,row):
    """Refresh funding on observed partial entry fills, once per changed ledger.
    Reserve the original lot for any partially filled order to avoid assuming
    that an odd remaining quantity can be previewed as a new contract lot.
    """
    if not row.get('approval_v6') or row.get('entry_stop') or row.get('exit_reason'):
        return row
    if row['state'] not in ('HEDGE_PARTIAL','SHORT_PARTIAL','HEDGE_PENDING','SHORT_PENDING'):
        return row
    if not any(l['filled'] for l in row['legs']):
        return row
    fingerprint=[[l['status'],l['filled'],l['payload']['price']] for l in row['legs']]
    if row.get('funding_update',{}).get('observed')==fingerprint:
        return row
    snapshot=dict(observed=fingerprint,at=coord.clock().isoformat())
    try:
        kite=coord.broker.kite
        equity=kite.margins()['equity']
        available=equity['available']
        orders=[l['payload'] for l in row['legs'] if l['status'] in ('OPEN','NOT_SUBMITTED')]
        if (row['preview'].get('hcredit') or {}).get('smart'):
            sequence=row['preview']['sequence']['symbols']
            orders.sort(key=lambda p:sequence.index(p['tradingsymbol']))
        premium=sum(p['price']*p['quantity'] for p in orders if p['transaction_type']=='BUY')
        snapshot.update(peak=funding(kite,orders),cash=finite(available.get('cash')),
                        usable=finite(available.get('live_balance')),collateral=finite(available.get('collateral')),
                        debits=finite((equity.get('utilised') or {}).get('debits')))
        if row['preview'].get('policy',{}).get('nhc'):
            snapshot.update(nhc_capacity(equity['net'],snapshot['debits']))
            capacity=snapshot['headroom']
        else:
            capacity=min(snapshot['usable'],finite(equity['net'])*.5)
        require(equity['enabled'] is True and snapshot['peak']>0 and
                snapshot['peak']<=min(capacity,row['approval_v6']['peak'])
                and premium<=min(snapshot['cash'],snapshot['usable']),'Funding unavailable')
    except Exception:
        row['entry_stop']='ENTRY INCOMPLETE · Partial-fill funding unavailable or exceeded'
    return coord.repo.save(dict(row,funding_update=snapshot))
