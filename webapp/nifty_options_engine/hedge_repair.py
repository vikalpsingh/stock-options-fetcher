"""Reviewed, BUY-only NIFTY protection for the live broker net short."""
import json
import logging
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime

from app_time import get_quote_age_seconds
from position_close_safety import serialized_position_close
from .ledger import NiftyStrategyRepository
from .market_session import IST, get_nse_market_session
from .payoff_chart import chart
from .payoff_panel import cash, fmt
from .position_payoff import analyze
from .reconciliation import reconcile_nifty_hedge_allocations, finite_number
from .ticket import ltp_limit_price

LOG = logging.getLogger(__name__)


class RepairError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise RepairError(message)


def hedge_chain(instruments, symbol):
    master = {m['tradingsymbol']: m for m in instruments if m.get('exchange') == 'NFO'
              and m.get('name') == 'NIFTY' and m.get('instrument_type') in ('PE','CE')}
    source = master.get(symbol)
    require(source and source.get('instrument_token'), 'Short contract missing in the NFO master.')
    expiry, kind = str(source['expiry'])[:10], source['instrument_type']
    direction = -1 if kind == 'PE' else 1
    chain = [m for m in master.values() if str(m['expiry'])[:10] == expiry and m['instrument_type'] == kind]
    choices = [dict(target=m['tradingsymbol'], strike=m['strike'], kind=kind,
                    distance=direction*(m['strike']-source['strike']))
               for m in chain if m.get('instrument_token') and m.get('lot_size') == source['lot_size']
               and (finite_number(m.get('strike')) or 0)>0 and direction*(m['strike']-source['strike'])>0]
    require(choices, 'No protective strike listed for this expiry and lot size.')
    choices.sort(key=lambda m: m['distance'])
    return master, source, chain, choices


def snapshot(path, account, kite, contracts, target, clock):
    master, source, chain, choices = contracts
    require(any(m['target']==target for m in choices), 'Choose a listed protective strike for the same expiry.')
    symbol = source['tradingsymbol']
    expiry, kind = str(source['expiry'])[:10], source['instrument_type']
    hedge = master[target]
    strike = hedge['strike']
    rows = []
    for p in kite.positions()['net']:
        name = p['tradingsymbol']
        if not p['quantity'] or not name.startswith('NIFTY') or p.get('exchange') != 'NFO':
            continue
        if name.endswith(('PE','CE')):
            require(name in master, 'Refresh the NIFTY instrument master.')
        if name not in master or str(master[name]['expiry'])[:10] != expiry:
            continue
        m = master[name]
        rows.append(dict(p, account_id=account, expiry=expiry, strike=m['strike'],
                         option_type=m['instrument_type'], instrument_token=m['instrument_token']))
    orders = kite.orders()
    symbols = {m['tradingsymbol'] for m in chain}
    pending = any(o.get('tradingsymbol') in symbols and o.get('status') not in
                  ('REJECTED','CANCELLED','COMPLETE') for o in orders)
    ledger = NiftyStrategyRepository(path)
    ledger.ensure_schema()
    allocations = [r for r in ledger.position_allocations(account, 'LIVE')
                   if str(r.get('expiry'))[:10] == expiry]
    book = reconcile_nifty_hedge_allocations(rows, allocations, orders)
    legs = book['positions']
    require(not book['errors'] and len(rows)==len(legs) and all(r['valid'] for r in legs),
            'Reconcile position allocations and outstanding orders first.')
    short = next((r for r in legs if r['tradingsymbol']==symbol and r.get('product')=='NRML'), None)
    require(short and short['unmatched_short_qty']>0, 'No uncovered NRML short remains. Refresh positions.')
    qty = int(short['unmatched_short_qty'])
    lot = hedge['lot_size']
    require(lot and lot>0 and lot==source['lot_size'] and qty%lot==0, 'Uncovered quantity must match whole listed lots.')
    previous = next((r for r in legs if r['tradingsymbol']==target and r.get('product')=='NRML'), None)
    require(not previous or previous['quantity']>0, 'The proposed hedge is itself short.')
    quotes = kite.quote(['NFO:'+target, 'NSE:NIFTY 50'])
    q = quotes.get('NFO:'+target) or {}
    spot = finite_number((quotes.get('NSE:NIFTY 50') or {}).get('last_price'))
    price = ltp_limit_price(q, hedge)
    require(price and spot and spot>0, 'Kite CMP or tick size unavailable.')
    now = clock()
    age = get_quote_age_seconds(q, now)
    blockers = []
    if pending:
        blockers.append('Reconcile pending orders on this wing.')
    if not get_nse_market_session(now)['regular_session_open'] or expiry < now.astimezone(IST).date().isoformat():
        blockers.append('Exchange session unavailable or contract expired.')
    if age is None or not -1 <= age <= 15:
        blockers.append('Fresh hedge CMP required.')
    asks = (q.get('depth') or {}).get('sell') or []
    if sum(a['quantity'] for a in asks if a.get('price',0)>0 and a.get('quantity',0)>0)<qty:
        blockers.append('Insufficient displayed ask quantity.')
    before = analyze(legs, spot)
    projected = [dict(r) for r in rows]
    if previous:
        r = next(r for r in projected if r['tradingsymbol']==target and r['product']=='NRML')
        r['average_price'] = (r['average_price']*r['quantity']+price*qty)/(r['quantity']+qty)
        r['quantity'] += qty
    else:
        projected.append(dict(account_id=account, tradingsymbol=target, product='NRML', expiry=expiry,
                              option_type=kind, strike=strike, average_price=price, quantity=qty))
    updated = reconcile_nifty_hedge_allocations(projected, allocations)['positions']
    after = analyze(updated, spot)
    require('points' in before and 'points' in after, 'Entry prices missing for expiry payoff.')
    require(before['uncovered']-after['uncovered']==qty, 'Hedge coverage could not be verified.')
    plan = dict(symbol=symbol, target=target, expiry=expiry, kind=kind, qty=qty, strike=strike,
                token=hedge['instrument_token'], source_token=source['instrument_token'],
                positions=sorted([[r['tradingsymbol'],r['product'],r['quantity'],r['average_price']] for r in legs]),
                initial=previous['quantity'] if previous else 0)
    return plan, price, blockers, (before,after,legs,updated,spot)


def comparison(data):
    before,after,legs,updated,spot = data
    def metrics(name,d):
        roots = ' / '.join(map(fmt,d['roots'])) or 'None'
        return (f'<tr><th>{name}</th><td>{cash(max(0,d["peak"]))}</td><td>{cash(d["loss"])}</td>'
                f'<td>{roots}</td><td>{d["uncovered"]:g}</td></tr>')
    return ('<div style="overflow:auto"><table><tr><th>Expiry</th><th>Max profit</th><th>Max loss</th>'
            '<th>Breakevens</th><th>Uncovered</th></tr>'+metrics('Before',before)+metrics('After',after)+
            '</table></div><details><summary>Current payoff</summary>'+chart(before,legs,spot)+
            '</details><b>Projected payoff after BUY</b>'+chart(after,updated,spot))


def status(db, broker, key, row, kite):
    from trade_protected_execution import _leg
    order = row['order']
    proxy = dict(mode='LIVE',preview={'order_payloads':[order]},hedge_tag=order['tag'],
                 hedge_order_id=row.get('order_id',''))
    try:
        oid,state,filled,average = _leg(proxy,broker,broker.get_orders(),'hedge')
    except Exception:
        return dict(id=key,state='UNRESOLVED',order_id=row.get('order_id',''),
                    note='Check Kite orders and fills. Do not submit again.')
    terminal = state in ('COMPLETE','REJECTED','CANCELLED')
    if terminal and filled:
        net = sum(p['quantity'] for p in kite.positions()['net'] if p['tradingsymbol']==order['tradingsymbol']
                  and p.get('exchange')=='NFO' and p.get('product')=='NRML')
        terminal = net == row['plan']['initial'] + filled
        if not terminal:
            state = 'VERIFYING POSITION'
    result = dict(id=key, state=state, order_id=oid, filled=filled, average=average, terminal=terminal,
                  price=order['price'], quantity=order['quantity'])
    if terminal:
        with db:
            db.execute('UPDATE nifty_hedge_reviews SET result=? WHERE id=? AND result IS NULL',
                       (json.dumps(result),key))
    return result


@serialized_position_close
def dispatch(path,account,action,body,kite,instruments,broker,allowed,clock=lambda:datetime.now(IST)):
    user = kite.profile().get('user_id')
    require(user and account, 'Kite account unavailable.')
    with closing(sqlite3.connect(path,timeout=10)) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS nifty_hedge_reviews(
            id TEXT PRIMARY KEY,profile TEXT,user TEXT,wing TEXT,created REAL,
            payload TEXT,claimed INTEGER DEFAULT 0,result TEXT)''')
        db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS nifty_hedge_pending
            ON nifty_hedge_reviews(user,wing) WHERE claimed=1 AND result IS NULL''')
        if action=='preview':
            contracts = hedge_chain(instruments, body.get('symbol'))
            choices = contracts[-1]
            default = next((m['target'] for m in choices if m['distance']==300), None)
            target = body.get('target', default)
            if not target:
                return dict(choices=choices, blocked='Suggested strike unavailable. Select a listed alternative.')
            try:
                plan,price,blocks,data = snapshot(path,account,kite,contracts,target,clock)
            except RepairError as exc:
                return dict(choices=choices, target=target, blocked=str(exc))
            wing = plan['expiry']+plan['kind']
            if not allowed:
                blocks.append('LIVE permission disabled. Preview only.')
            pending = db.execute('SELECT id,profile FROM nifty_hedge_reviews WHERE user=? AND wing=? AND claimed=1 AND result IS NULL',
                                 (user,wing)).fetchone()
            if pending:
                blocks.append('A previous hedge is awaiting Kite reconciliation.')
            markup = comparison(data)
            key = secrets.token_hex(12)
            if not blocks:
                with db:
                    db.execute('INSERT INTO nifty_hedge_reviews(id,profile,user,wing,created,payload) VALUES(?,?,?,?,?,?)',
                               (key,account,user,wing,clock().timestamp(),json.dumps(dict(plan=plan,price=price))))
            return dict(id=key,choices=choices,html=markup,price=price,target=plan['target'],quantity=plan['qty'],
                        expiry=plan['expiry'],blocked=' '.join(blocks),
                        pending=pending[0] if pending and pending[1]==account else None)
        key = body.get('id')
        saved = db.execute('SELECT created,payload,claimed,result FROM nifty_hedge_reviews WHERE id=? AND profile=? AND user=?',
                           (key,account,user)).fetchone()
        require(saved,'Review unavailable for this Kite profile.')
        created,raw,claimed,result = saved
        row = json.loads(raw)
        if result:
            return json.loads(result)
        if claimed:
            return status(db,broker,key,row,kite)
        require(action!='status','No broker submission recorded for this review.')
        require(action=='submit' and allowed and body.get('ack') is True and not broker.paper_trading and not broker.dry_run,
                'Explicit LIVE approval required.')
        require(10<=clock().timestamp()-created<=120,'Wait ten seconds or refresh the expired preview.')
        contracts = hedge_chain(instruments, row['plan']['symbol'])
        plan,price,blocks,_ = snapshot(path,account,kite,contracts,row['plan']['target'],clock)
        require(not blocks, ' '.join(blocks))
        require(clock().timestamp()-created<=120, 'Review expired. Preview again.')
        require(plan==row['plan'] and price<=row['price'],'Positions changed or CMP increased. Preview again.')
        order = dict(exchange='NFO',tradingsymbol=plan['target'],quantity=plan['qty'],product='NRML',
                     transaction_type='BUY',order_type='LIMIT',price=price,validity='DAY',variety='regular',
                     tag='NH'+key[:16])
        row['order']=order
        try:
            with db:
                changed=db.execute('UPDATE nifty_hedge_reviews SET claimed=1,payload=? WHERE id=? AND claimed=0',
                                   (json.dumps(row),key))
                require(changed.rowcount==1,'Already submitted. Reconcile first.')
        except sqlite3.IntegrityError:
            raise RepairError('Another hedge submission is pending. Reconcile first.')
        LOG.info('NIFTY_REPAIR BUY tag=%s quantity=%s limit=%s',order['tag'],plan['qty'],price)
        try:
            # The validated order can only add same-expiry protection for the
            # exact verified deficit. The adapter consumes this hint locally.
            reply=broker.place_order({**order, '_risk_context': {'risk_change':'PROTECTIVE_HEDGE'}})
            oid=str(reply.get('order_id') or '')
            require(oid and oid!='None','Missing receipt')
            row['order_id']=oid
            with db:
                db.execute('UPDATE nifty_hedge_reviews SET payload=? WHERE id=?',(json.dumps(row),key))
            return dict(id=key,order_id=oid,state='SUBMITTED',price=price,quantity=plan['qty'],filled=None)
        except Exception as exc:
            if str(exc).startswith('MONTHLY_RISK_BLOCKED:'):
                blocked = dict(id=key,state='BLOCKED',terminal=True,note='Monthly risk approval blocked this hedge. No order sent.')
                with db:
                    db.execute('UPDATE nifty_hedge_reviews SET result=? WHERE id=?',(json.dumps(blocked),key))
                return blocked
            LOG.warning('NIFTY_REPAIR uncertain tag=%s type=%s',order['tag'],type(exc).__name__)
            return status(db,broker,key,row,kite)

