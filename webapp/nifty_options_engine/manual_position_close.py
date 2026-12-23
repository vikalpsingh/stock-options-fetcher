"""Explicit broker-position exit reviews. No inferred entry fills or strategy P&L."""
import json
import sqlite3
import secrets
from datetime import datetime,timedelta
from time import monotonic
from position_close_safety import serialized_position_close,validate_close_submission
from position_close_reconcile import execute_close
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import math


def db(path):
    c=sqlite3.connect(str(path),timeout=15)
    c.execute('CREATE TABLE IF NOT EXISTS nifty_manual_closes(id TEXT PRIMARY KEY,account TEXT,payload TEXT)')
    return c


def save(path,row):
    with db(path) as c:c.execute('INSERT OR REPLACE INTO nifty_manual_closes VALUES(?,?,?)',(row['id'],row['account'],json.dumps(row)))


def get(path,account,key):
    with db(path) as c:r=c.execute('SELECT payload FROM nifty_manual_closes WHERE id=? AND account=?',(key,account)).fetchone()
    if not r:raise PermissionError('Close review does not belong to this profile')
    return json.loads(r[0])


def snapshot(kite):
    return [p for p in kite.positions()['net'] if int(p.get('quantity') or 0)]


def identity(p):return (p['tradingsymbol'],p.get('product','NRML'))


def cmp_limit(quote,side,quantity,tick,now):
    """Explicit manual-close policy: fresh LTP LIMIT, no displayed-depth gate.

    A resting LTP limit may not fill. Never infer fills or convert to MARKET.
    """
    from app_time import get_quote_age_seconds
    age=get_quote_age_seconds(quote,now)
    try:
        value=Decimal(str(quote.get('last_price')));step=Decimal(str(tick))
        if age is None or not -1<=age<=120 or not value.is_finite() or value<=0 or not step.is_finite() or step<=0:raise ValueError()
        return float((value/step).to_integral_value(rounding=ROUND_CEILING if side=='BUY' else ROUND_FLOOR)*step)
    except (ValueError,ArithmeticError):
        raise PermissionError('Fresh positive CMP and valid instrument tick required; refresh during market hours')


def price(kite,leg,now):
    started=monotonic()
    quote=kite.quote(['NFO:'+leg['symbol']]).get('NFO:'+leg['symbol'],{})
    received=now+timedelta(seconds=monotonic()-started)
    value=cmp_limit(quote,leg['side'],leg['quantity'],leg['tick'],received)
    leg['cmp']=float(quote['last_price'])
    avg=leg.get('average')
    leg['estimated_pnl']=(leg['cmp']-avg)*leg['original'] if avg is not None else None
    return value


def coverage(positions,legs,master,underlying='NIFTY'):
    selected={l['symbol'] for l in legs}
    # Never sell a selected long while any other same-expiry short could own it.
    for leg in legs:
        if leg['side']!='SELL':continue
        for p in positions:
            m=master.get(p['tradingsymbol'],{})
            if int(p['quantity'])<0 and m.get('name')==underlying and str(m.get('expiry'))[:10]==leg['expiry'] and m.get('instrument_type')==leg['kind'] and p['tradingsymbol'] not in selected:
                raise PermissionError('Unselected short may use this hedge; include it or verify allocation first')


def public(row):
    result={k:row[k] for k in ('id','state','legs','note')}
    pnls=[l.get('estimated_pnl') for l in row['legs']]
    result['estimated_pnl']=sum(pnls) if pnls and all(v is not None for v in pnls) else None
    return result


@serialized_position_close
def dispatch(path,account,action,body,kite,instruments,now,live_allowed,*,bank_guard=None):
    underlying='BANKNIFTY' if bank_guard else 'NIFTY'
    if not live_allowed:raise PermissionError('LIVE permission required; TEST mode cannot submit broker exits')
    broker_user=str(kite.profile().get('user_id') or '')
    if not broker_user:raise PermissionError('Broker account identity unavailable')
    master={r['tradingsymbol']:r for r in instruments if r.get('name')==underlying and r.get('instrument_type') in {'CE','PE'}}
    if action=='review':
        symbols=body.get('symbols')
        if not isinstance(symbols,list) or not symbols or len(symbols)!=len(set(symbols)):raise ValueError('Select distinct NIFTY contracts')
        started=monotonic();positions=snapshot(kite);legs=[]
        for symbol in symbols:
            rows=[p for p in positions if p['tradingsymbol']==symbol and p.get('exchange')=='NFO']
            if len(rows)!=1 or symbol not in master:raise ValueError('Position missing or ambiguous; refresh')
            p=rows[0];m=master[symbol];q=int(p['quantity'])
            if q!=float(p['quantity']) or not int(m.get('lot_size') or 0) or abs(q)%int(m['lot_size']):raise ValueError('Position quantity is not a valid contract lot multiple')
            leg=dict(symbol=symbol,product=p['product'],side='BUY' if q<0 else 'SELL',quantity=abs(q),original=q,
                     expiry=str(m['expiry'])[:10],kind=m['instrument_type'],tick=float(m.get('tick_size') or 0),order_id=None,status='NOT_SUBMITTED',filled=0)
            avg=p.get('average_price')
            try:avg=float(avg);avg=avg if math.isfinite(avg) and avg>0 else None
            except (TypeError,ValueError):avg=None
            leg['average']=avg
            try:leg['price']=price(kite,leg,now+timedelta(seconds=monotonic()-started))
            except PermissionError:
                leg.update(price=None,status='QUOTE_BLOCKED',blocker='Fresh CMP unavailable or instrument tick invalid. Refresh quotes during trading hours.')
            legs.append(leg)
        coverage(positions,legs,master,underlying)
        if bank_guard:bank_guard(legs,master,positions,broker_user,body.get('scope','pair'))
        row=dict(broker_user=broker_user,id=secrets.token_urlsafe(24),account=account,at=now.isoformat(),state='QUOTE_BLOCKED' if any(l['price'] is None for l in legs) else 'REVIEW',legs=legs,note='Verify every quantity. Excess long quantity is included. No orders sent.')
        row['underlying']=underlying
        if bank_guard:row['scope']=body.get('scope','pair')
        save(path,row);return public(row)
    row=get(path,account,body.get('id'))
    if row.get('underlying','NIFTY')!=underlying:raise PermissionError('Close review belongs to another index')
    if row.get('broker_user')!=broker_user:raise PermissionError('Broker account changed; review again')
    if bank_guard and datetime.fromisoformat(row['at']).date()!=now.date():
        raise PermissionError('Prior trading day. Reconcile Kite orders and create a fresh review.')
    if any(l['status'] in {'SUBMITTING','UNKNOWN'} for l in row['legs']):
        row['state']='REVIEW_REQUIRED';row['note']='Uncertain submission; reconcile broker orders before recovery';save(path,row);return public(row)
    if action=='submit' and row['state']=='REVIEW':
        if body.get('confirmed') is not True:raise PermissionError('Confirm manual quantities and LIVE close orders')
        if not 10 <= (now-datetime.fromisoformat(row['at'])).total_seconds() <=120:raise PermissionError('Review must be 10–120 seconds old; refresh')
        if bank_guard:
            current=snapshot(kite)
            coverage(current,row['legs'],master,underlying)
            bank_guard(row['legs'],master,current,broker_user,row.get('scope','pair'))
        row['state']='ACTIVE';row['note']='Manual quantities confirmed; shorts close first.';save(path,row)
    if row['state'] not in {'ACTIVE','CLOSED'}:return public(row)
    if row['state']=='CLOSED':return public(row)
    book=kite.orders()
    for leg in row['legs']:
        if not leg['order_id']:continue
        matches=[o for o in book if str(o['order_id'])==leg['order_id']]
        if len(matches)!=1:row['state']='REVIEW_REQUIRED';row['note']='Order not in current book; reconcile historical fills';save(path,row);return public(row)
        order=matches[0];fills=kite.order_trades(leg['order_id']);seen=set();qty=0
        for f in fills:
            tid=str(f.get('trade_id') or '')
            if not tid or str(f.get('order_id'))!=leg['order_id'] or f.get('tradingsymbol')!=leg['symbol'] or f.get('transaction_type')!=leg['side']:
                raise PermissionError('Fill identity requires reconciliation')
            if tid not in seen:qty+=int(f['quantity']);seen.add(tid)
        leg.update(status=str(order['status']),filled=qty)
        if leg['status'] in {'REJECTED','CANCELLED'}:row['state']='REVIEW_REQUIRED';row['note']='Exit rejected/cancelled. Hedges retained; no automatic replacement.'
    save(path,row)
    if row['state']!='ACTIVE':return public(row)
    if bank_guard and row.get('scope')=='expiry' and any(l['order_id'] and
            (l['status']!='COMPLETE' or l['filled']!=l['quantity']) for l in row['legs']):
        return public(row)
    positions=snapshot(kite);coverage(positions,row['legs'],master,underlying)
    shorts=[l for l in row['legs'] if l['side']=='BUY']
    done=lambda l:l['status']=='COMPLETE' and l['filled']==l['quantity']
    # Full short fills AND zero current broker shorts before any hedge disposal.
    ready=all(done(l) for l in shorts) and not any(p['tradingsymbol'] in {l['symbol'] for l in shorts} for p in positions)
    for leg in row['legs']:
        if leg['status']!='NOT_SUBMITTED' or (leg['side']=='SELL' and not ready):continue
        from .market_session import get_nse_market_session
        if not get_nse_market_session(now).get('regular_session_open'):raise PermissionError('Exchange regular session is closed')
        positions=snapshot(kite);matches=[p for p in positions if identity(p)==(leg['symbol'],leg['product'])]
        if len(matches)!=1 or int(matches[0]['quantity'])!=leg['original']:raise PermissionError('Broker quantity changed; manual review required')
        payload=dict(exchange='NFO',tradingsymbol=leg['symbol'],product=leg['product'],transaction_type=leg['side'],quantity=leg['quantity'],order_type='LIMIT',validity='DAY',price=price(kite,leg,now))
        book=kite.orders()
        coverage(positions,row['legs'],master,underlying)
        if leg['side']=='SELL':
            pending=[dict(o,quantity=-int(o.get('quantity') or 0)) for o in book if o.get('transaction_type')=='SELL' and o.get('status') not in {'COMPLETE','CANCELLED','REJECTED'}]
            coverage(pending,row['legs'],master,underlying)
        if bank_guard:bank_guard(row['legs'],master,positions,broker_user,row.get('scope','pair'))
        validate_close_submission(payload,positions,book)
        if (payload['price']>leg['price']*1.01 if leg['side']=='BUY' else payload['price']<leg['price']*.99):raise PermissionError('CMP moved adversely more than 1%; refresh manual review')
        leg['price']=payload['price']
        leg['status']='SUBMITTING';save(path,row)
        try:
            def reviewed_order(order):
                if any(order.get(k)!=payload.get(k) for k in ('tradingsymbol','product','transaction_type','quantity','price')):
                    raise PermissionError('Position changed at submission boundary; review again')
                return order
            _,oid,_=execute_close(kite,payload,path,account,now.date().isoformat(),reviewed_order,place_only=bool(bank_guard))
            leg.update(order_id=oid,status='PENDING');row['note']='Kite accepted order; awaiting confirmed fills.'
        except Exception as exc:
            leg['status']='UNKNOWN';row['state']='REVIEW_REQUIRED';row['note']='Broker outcome uncertain ('+type(exc).__name__+'); reconcile before retrying.'
        save(path,row)
        if row['state']!='ACTIVE' or (bank_guard and row.get('scope')=='expiry'):break
    if all(done(l) for l in row['legs']) and not any(identity(p) in {(l['symbol'],l['product']) for l in row['legs']} for p in snapshot(kite)):
        row['state']='CLOSED';row['note']='All selected positions verified closed.';save(path,row)
    return public(row)
