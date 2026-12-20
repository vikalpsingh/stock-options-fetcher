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
    leg=next(l for l in row['legs'] if l['order_id']==oid)
    p=leg['payload']
    if any(order.get(k)!=p[k] for k in ('exchange','product','tradingsymbol','transaction_type','quantity','order_type')):
        return row
    if order.get('price')==intent['price'] and order['status'] in ('OPEN','COMPLETE'):
        c=row['preview']
        old=next(l for l in c['legs'] if l['tradingsymbol']==p['tradingsymbol'])
        diff=(intent['price']-old['price'])*p['quantity']*(1 if p['transaction_type']=='SELL' else -1)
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
    require(row.get('binding')==coord.identity and row.get('basket_consent') and
            not row.get('exit_reason') and not row.get('amendment') and row['state'] in PENDING,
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
                                old=p['price'],price=price))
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
    require(fresh['stage_loss']+adverse<=fresh['stage_cap'] and fresh['profit']>adverse,'Intermediate amendment risk exceeds limits.')
    budget=fresh['budget']
    require(fresh['loss']+adverse<=budget['basket_limit'] and
            all(s['loss']+adverse<=s['limit'] and s['net']>adverse for s in budget['sides'].values()),
            'Amendment would exceed a wing or basket budget.')
    proposal=dict(changes=changes,loss=fresh['loss']-adjustment,profit=fresh['profit']+adjustment,stage=fresh['stage_loss']+adverse,margin=fresh['margin'])
    if body.get('action_confirm') is not True:
        return dict(proposal=proposal)
    require(body.get('ack') is True and body.get('proposal')==proposal,'Prices or fills changed. Review again.')
    for change in changes:
        # Persist intent before each request. An uncertain result stops the batch.
        now=coord.clock()
        require(all(-1<=(now-datetime.fromisoformat(l['asof'])).total_seconds()<=15
                    for l in fresh['legs']),'Refresh expired prices.')
        other_orders(row,coord.broker.get_orders())
        row['amendment']=dict(change,at=now.isoformat())
        row['amend_message']='Awaiting Kite confirmation. Do not retry.'
        row=repo.save(row)
        LOG.info('BANKNIFTY amendment requested basket=%s',key)
        try:
            coord.broker.modify_order('regular',change['id'],{'price':change['price']})
        except Exception as exc:
            LOG.warning('BANKNIFTY amendment uncertain basket=%s type=%s',key,type(exc).__name__)
            break
        row=resolve(coord,row)
        if row.get('amendment'):
            break
    return dict(message=row['amend_message'])
