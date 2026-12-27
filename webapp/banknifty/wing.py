"""Operator-approved, durable single-wing exit for a filled BANKNIFTY condor."""
from trade_protected_execution import _basket_order, basket_remaining, reconcile_basket
from .market import require


def advance_wing(coord,row,wing,requested):
    repo=coord.repo
    require(wing in ('PE','CE') and len(row['legs'])==4 and not row.get('exit_reason'),
            'Only an open condor can close one wing.')
    require(row.get('closing_wing') in (None,wing),'Another wing is closing.')
    if not row.get('closing_wing'):
        require(requested and row['state']=='OPEN' and not row.get('exit_legs'),
                'Confirm closure of an intact condor wing.')
        coord.check(row,'EXIT_SHORTS')
        row=repo.save(dict(row,closing_wing=wing))
    row=reconcile_basket(repo,repo.owner,row['id'],coord.broker)
    if row['state'] in ('RECONCILIATION_REQUIRED','EXIT_PENDING','PARTIALLY_CLOSED'):
        return row
    pair={l['payload']['transaction_type']:l for l in row['legs']
          if l['payload']['tradingsymbol'].endswith(wing)}
    require(set(pair)=={'BUY','SELL'},'Reconcile wing contracts.')
    short,long=pair['SELL'],pair['BUY']
    qty=basket_remaining(row,short)
    cover=basket_remaining(row,long)
    require(0<=qty<=cover,'Reconcile wing protection.')
    if not cover:
        coord.check(row,'EXIT_SHORTS')
        row.pop('closing_wing')
        return repo.save(dict(row,state='OPEN',last_wing_close=wing))
    attempts=row.get('exit_legs',[])
    if attempts and attempts[-1]['status']!='COMPLETE':
        if not requested or attempts[-1]['status'] not in ('CANCELLED','REJECTED'):
            return row
    # Only the selected short can release this hedge. Verify all other
    # remaining shorts still have their own corresponding protection.
    for leg in row['legs']:
        p=leg['payload']
        if p['transaction_type']=='SELL':
            hedge=next(l for l in row['legs'] if l['payload']['transaction_type']=='BUY'
                       and l['payload']['tradingsymbol'][-2:]==p['tradingsymbol'][-2:])
            require(basket_remaining(row,hedge)>=basket_remaining(row,leg),'Insufficient hedge.')
    prices=coord.view(row)['prices']
    coord.check(row,'EXIT_SHORTS')
    original=(short if qty else long)['payload']
    symbol=original['tradingsymbol']
    require(prices.get(symbol,0)>0,'Fresh executable wing depth required.')
    payload=dict(original,transaction_type='BUY' if qty else 'SELL',quantity=qty or cover,price=prices[symbol])
    row.setdefault('exit_legs',[]).append(dict(payload=payload,tag='BW'+row['id'][:13]+wing+format(len(attempts),'x'),
        order_id='',status='SUBMITTING',filled=0,average=0))
    row=repo.save(dict(row,state='EXIT_PENDING'))
    _basket_order(row,row['exit_legs'][-1],coord.broker)
    repo.save(row)
    return reconcile_basket(repo,repo.owner,row['id'],coord.broker)

def cancel_entries(coord,row,*,entry_only=False):
    """A manual entire-basket exit withdraws its own outstanding entry orders only."""
    from .live import verify_positions
    from .reprice import other_orders
    from nifty_options_engine.market_session import get_nse_market_session
    authorized=(row.get('approval_v6') and row.get('entry_stop') and not row.get('exit_reason')) if entry_only else row.get('exit_reason')=='MANUAL'
    require(authorized and coord.permit(False)==row['binding']
            and get_nse_market_session(coord.clock())['regular_session_open'],'Check exit session and account.')
    for leg in row['legs']:
        if leg['status']!='OPEN':
            continue
        oid=leg['order_id']
        if oid in row.get('cancel_requested',[]):
            continue
        others=other_orders(row,coord.broker.get_orders())
        verify_positions(row,coord.broker.get_positions()['net'],others)
        row.setdefault('cancel_requested',[]).append(oid)
        row=coord.repo.save(row)
        coord.broker.cancel_order('regular',oid)
    return reconcile_basket(coord.repo,coord.repo.owner,row['id'],coord.broker)
