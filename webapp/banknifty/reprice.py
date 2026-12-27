"""Price-only amendments for owned, working BANKNIFTY entry orders."""
import logging
from datetime import datetime
from .market import require
from trade_protected_execution import reconcile_basket

LOG=logging.getLogger(__name__)
PENDING={'HEDGE_PENDING','HEDGE_PARTIAL','SHORT_PENDING','SHORT_PARTIAL'}


def other_orders(row,orders):
    """Exclude only broker-confirmed working orders of the reviewed basket."""
    others=list(orders)
    for leg in row['legs']:
        if leg['status']!='OPEN':
            continue
        matches=[o for o in others if str(o.get('order_id'))==leg['order_id']]
        require(len(matches)==1,'Pending order changed. Refresh Kite status.')
        order=matches[0]
        p=leg['payload']
        require(order['status']=='OPEN' and order.get('filled_quantity')==leg['filled']
                and order.get('price')==p['price'] and p['order_type']=='LIMIT'
                and all(order.get(k)==p[k] for k in ('exchange','product','tradingsymbol',
                         'transaction_type','quantity','order_type')),'Kite order changed. Reconcile first.')
        others.remove(order)
    return others


def resolve(coord,row):
    intent=row.get('amendment')
    if not intent:
        return row
    oid=intent['id']
    matches=[o for o in coord.broker.get_orders() if str(o.get('order_id'))==oid]
    if len(matches)!=1:
        return row
    order=matches[0]
    leg=next(l for l in row['exit_legs' if intent.get('exit') else 'legs'] if l['order_id']==oid)
    p=leg['payload']
    if any(order.get(k)!=p[k] for k in ('exchange','product','tradingsymbol','transaction_type','quantity','order_type')):
        return row
    if order.get('price')==intent['price'] and order['status'] in ('OPEN','COMPLETE'):
        if not intent.get('exit'):
            c=row['preview']
            old=next(l for l in c['legs'] if l['tradingsymbol']==p['tradingsymbol'])
            diff=(intent['price']-old['price'])*intent['remaining']*(1 if p['transaction_type']=='SELL' else -1)
            old['price']=intent['price']
            c['credit']+=diff
            c['loss']-=diff
            c['profit']+=diff
        p['price']=intent['price']
        result='LIMIT confirmed'
    elif order['status'] in ('COMPLETE','REJECTED','CANCELLED'):
        result='Order '+order['status']+' · reconcile fills'
    else:
        return row
    row['amend_message']=f"Kite {oid} · {result}"
    row.setdefault('amend_history',[]).append(dict(row.pop('amendment'),result=result))
    LOG.info('BANKNIFTY amendment basket=%s result=%s',row['id'],result)
    return coord.repo.save(row)


def modify(coord,key,body):
    repo=coord.repo
    row=repo.owned(key)
    if row.get('approval_v6') and row['state'] in ('EXIT_PENDING','PARTIALLY_CLOSED'):
        require(row.get('binding')==coord.identity and row.get('basket_consent') and not row.get('amendment'),
                'Verify the selected profile and pending amendments.')
        return exit_changes(coord,row,body)
    require(row.get('binding')==coord.identity and row.get('basket_consent') and
            not row.get('entry_stop') and not row.get('exit_reason') and not row.get('amendment') and row['state'] in PENDING,
            'No eligible pending entry. Check Kite status.')
    row=reconcile_basket(repo,repo.owner,key,coord.broker)
    require(row['state'] in PENDING and all(l['status'] in ('COMPLETE','OPEN','NOT_SUBMITTED')
            for l in row['legs']),'Orders changed. Reconcile first.')
    fresh=coord.check(row,'MODIFY')
    by_symbol={l['tradingsymbol']:l for l in fresh['legs']}
    changes=[]
    for l in row['legs']:
        p=l['payload']
        price=by_symbol[p['tradingsymbol']]['price']
        if l['status']=='OPEN' and l['filled']<p['quantity'] and price!=p['price']:
            changes.append(dict(id=l['order_id'],symbol=p['tradingsymbol'],remaining=p['quantity']-l['filled'],
                                old=p['price'],price=price,filled=l['filled'],side=p['transaction_type'],
                                ltp=by_symbol[p['tradingsymbol']].get('last_price'),
                                bid=by_symbol[p['tradingsymbol']]['bid'],ask=by_symbol[p['tradingsymbol']]['ask'],
                                impact=(price-p['price'])*(p['quantity']-l['filled'])*(1 if p['transaction_type']=='SELL' else -1)))
    require(changes,'Pending LIMIT prices already match current executable quotes.')
    # Bound intermediate risk even if only adverse amendments succeed.
    adverse=0
    adjustment=0
    for leg in row['legs']:
        p=leg['payload']
        buy=p['transaction_type']=='BUY'
        price=by_symbol[p['tradingsymbol']]['price']
        if leg['status']=='NOT_SUBMITTED':
            require(price<=p['price'] if buy else price>=p['price'],'Unsent leg moved outside reviewed LIMIT.')
        if leg['status']=='OPEN':
            worst=max(price,p['price']) if buy else min(price,p['price'])
            if leg['filled']:
                adjustment+=(leg['average']-price)*leg['filled']*(-1 if buy else 1)
                worst=max(worst,leg['average']) if buy else min(worst,leg['average'])
            adverse+=abs(worst-price)*p['quantity']
    require(fresh['stage_loss']+adverse<=min(fresh['stage_cap'],row.get('approval_v6',{}).get('partial_cap',25000)) and fresh['profit']>adverse,'Intermediate amendment risk exceeds limits.')
    budget=fresh['budget']
    require(fresh['loss']+adverse<=budget['basket_limit'] and
            all(s['loss']+adverse<=s['limit'] and s['net']>adverse for s in budget['sides'].values()),
            'Amendment would exceed a wing or basket budget.')
    approval=row.get('approval_v6')
    if approval:
        require(fresh['profit']-adverse>=approval['floor']-1e-7 and
                fresh['loss']+adverse<=approval['loss']+1e-7,'PRICE QUALITY BLOCKED · check approved credit and risk.')
    proposal=dict(changes=changes,loss=fresh['loss']-adjustment,profit=fresh['profit']+adjustment,stage=fresh['stage_loss']+adverse,margin=fresh['margin'])
    if body.get('action_confirm') is not True:
        return dict(proposal=proposal)
    require(body.get('ack') is True and body.get('proposal')==proposal,'Prices or fills changed. Review again.')
    selected=body.get('selected',[c['id'] for c in changes])
    require(isinstance(selected,list) and selected and set(selected)<={c['id'] for c in changes},'Invalid selection')
    completed=0
    for change in changes:
        if change['id'] not in selected:
            continue
        if completed:
            try:
                row=reconcile_basket(repo,repo.owner,key,coord.broker)
                require(row['state'] in PENDING and not row.get('exit_reason') and not row.get('entry_stop'),'Stopped')
                latest=coord.check(row,'MODIFY')
                if latest['order_payloads']!=fresh['order_payloads'] or latest['margin']!=fresh['margin']:
                    break
                leg=next(l for l in row['legs'] if l['order_id']==change['id'])
                if leg['status']!='OPEN' or leg['filled']!=change['filled'] or leg['payload']['price']!=change['old']:
                    break
            except Exception:
                break
        # Persist intent before each request. An uncertain result stops the batch.
        now=coord.clock()
        require(all(-1<=(now-datetime.fromisoformat(l['asof'])).total_seconds()<=15
                    for l in fresh['legs']),'Refresh expired prices.')
        if approval:
            from .quick import expired
            require(not expired(row,now),'Entry expired. Reconcile orders.')
        other_orders(row,coord.broker.get_orders())
        row=request_change(coord,row,change,now)
        if row.get('amendment'):
            break
        completed+=1
    return dict(message=f"{completed}/{len(set(selected))} confirmed · "+row['amend_message'])


def request_change(coord,row,change,now):
    row['amendment']=dict(change,at=now.isoformat())
    row['amend_message']='Awaiting Kite confirmation. Do not retry.'
    row=coord.repo.save(row)
    LOG.info('BANKNIFTY amendment requested basket=%s',row['id'])
    try:
        coord.broker.modify_order('regular',change['id'],{'price':change['price']})
    except Exception as exc:
        LOG.warning('BANKNIFTY amendment uncertain basket=%s type=%s',row['id'],type(exc).__name__)
        return row
    return resolve(coord,row)


def exit_changes(coord,row,body):
    """Only existing manual exit IDs. Never change quantity or withdraw protection."""
    from trade_protected_execution import basket_remaining
    from .market import quotes
    from .engine import liquidation
    def refresh():
        current=reconcile_basket(coord.repo,coord.repo.owner,row['id'],coord.broker)
        require(current['state'] in ('EXIT_PENDING','PARTIALLY_CLOSED') and not current.get('amendment')
                and current.get('exit_reason')=='MANUAL' and current.get('approval_v6'),'Reconcile manual exit first.')
        coord.check(current,'EXIT_MODIFY')
        owned={l['payload']['tradingsymbol']:l for l in current['legs']}
        pending=[l for l in current['exit_legs'] if l['status']=='OPEN']
        require(all(l['status'] in ('OPEN','COMPLETE','CANCELLED','REJECTED') for l in current['exit_legs']),
                'Uncertain exit status. Reconcile first.')
        require(len({l['payload']['tradingsymbol'] for l in pending})==len(pending),'Duplicate exit order.')
        book=quotes(coord.broker.kite,['NFO:'+l['payload']['tradingsymbol'] for l in pending])
        changes=[]
        for leg in pending:
            p=leg['payload']
            symbol=p['tradingsymbol']
            buy=p['transaction_type']=='BUY'
            left=p['quantity']-leg['filled']
            require(0<left==basket_remaining(current,owned[symbol]) and
                    owned[symbol]['payload']['transaction_type']==('SELL' if buy else 'BUY'),'Exit quantity changed.')
            if not buy:
                require(not any(basket_remaining(current,l) for l in current['legs']
                                if l['payload']['transaction_type']=='SELL'),'Shorts still open.')
            q=book['NFO:'+symbol]
            require(liquidation(q,-left if buy else left,coord.clock()) is not None,'Refresh exit depth.')
            remaining=left
            for level in q['depth']['sell' if buy else 'buy']:
                remaining-=level['quantity']
                if remaining<=0:
                    break
            price=level['price']
            if current['preview'].get('hcredit') and current.get('hc_depth') and 'hc_ticks' in current:
                from .hcredit_monitor import fast_price
                contract=next(l for l in current['preview']['legs'] if l['tradingsymbol']==symbol)
                price=fast_price(contract,q,current['hc_ticks'])
            if current['preview'].get('hcredit') and not current.get('hc_depth'):
                from .hcredit import exit_limit
                price=exit_limit(current['preview'],symbol,q,coord.clock())
            require(price>0 and remaining<=0,'Incomplete depth')
            if price!=p['price']:
                changes.append(dict(exit=True,id=leg['order_id'],symbol=symbol,side=p['transaction_type'],
                    filled=leg['filled'],remaining=left,old=p['price'],price=price,ltp=q.get('last_price'),
                    bid=q['depth']['buy'][0]['price'],ask=q['depth']['sell'][0]['price'],
                    impact=(price-p['price'])*left*(-1 if buy else 1)))
        return current,changes
    current,changes=refresh()
    require(changes,'Exit LIMITs already match current depth.')
    proposal=dict(exit=True,changes=changes)
    if body.get('action_confirm') is not True:
        return dict(proposal=proposal)
    selected=body.get('selected')
    if current['preview'].get('hcredit') and isinstance(selected,list):
        complete={l['order_id'] for l in current['exit_legs'] if l['status']=='COMPLETE'}
        previous=body.get('proposal') or {}
        if complete and previous.get('exit') is True:
            # Only remove confirmed terminal IDs. Partial fills still invalidate the proposal.
            body=dict(body,proposal=dict(previous,changes=[x for x in previous.get('changes',[]) if x['id'] not in complete]))
            selected=[oid for oid in selected if oid not in complete]
    require(body.get('ack') is True and body.get('proposal')==proposal and isinstance(selected,list)
            and selected and set(selected)<={c['id'] for c in changes},'Exit prices or quantities changed.')
    done=0
    for change in changes:
        if change['id'] not in selected:
            continue
        if done:
            current,latest=refresh()
            if change not in latest:
                break
        if current['preview'].get('hcredit') and change['id'] in body.get('edits',{}):
            from decimal import Decimal
            leg=next(l for l in current['preview']['legs'] if l['tradingsymbol']==change['symbol'])
            edited=body['edits'][change['id']]
            require(type(edited) in (float,int) and min(change['old'],change['price'])<=edited<=max(change['old'],change['price'])
                    and Decimal(str(edited))%Decimal(str(leg['tick_size']))==0,'Use a valid tick between existing and proposed limits.')
            if edited==change['old']:
                continue
            change=dict(change,price=edited)
        current=request_change(coord,current,change,coord.clock())
        if current.get('amendment'):
            break
        done+=1
    return dict(message=f"{done}/{len(set(selected))} confirmed · "+current.get('amend_message','No changes'))
