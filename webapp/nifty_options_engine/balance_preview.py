"""Read-only mirror-wing comparison. Execution uses the normal reviewed ticket."""
import json
from datetime import datetime, timezone
from html import escape
from app_time import is_quote_fresh
from .payoff_chart import chart
from .payoff_panel import cash, fmt
from .payoff_selection import balance
from .position_payoff import analyze
from .reconciliation import reconcile_nifty_hedge_allocations
from .ticket import ltp_limit_price


class BalanceError(ValueError):
    """Safe, local validation message for the preview."""


def verify(selection, context, config):
    proposal = json.loads(selection['balance_source'])
    expected, pair = resolve(proposal, context['instruments'], selection['mode'], config)
    if any(selection.get(k) != v for k, v in expected.items()) or selection.get('skip_strategy_validation') or selection.get('direct_trade'):
        raise BalanceError('Pair changed. Reopen Balance Review.')
    compare(proposal, selection, pair, context, check_only=True)


def resolve(proposal, instruments, mode, config):
    side = proposal['side']
    if side not in ('PE','CE') or mode not in ('PAPER','LIVE'):
        raise BalanceError('Invalid pair or mode.')
    selection = dict(mode=mode, expiry=proposal['expiry'], quick_pair=side,
                     include_pe=side=='PE', include_ce=side=='CE', auto_best=False)
    pair = []
    for role in ('hedge','short'):
        rows = [m for m in instruments if m.get('exchange')=='NFO' and m.get('name')=='NIFTY'
                and m.get('instrument_type')==side and str(m.get('expiry'))[:10]==proposal['expiry']
                and m.get('strike')==proposal[role]]
        if len(rows)!=1 or not rows[0].get('instrument_token'):
            raise BalanceError('Exact same-expiry hedge or short unavailable in the NFO master.')
        pair.append(rows[0])
        selection[role+'_'+side.lower()]=rows[0]['tradingsymbol']
    lot=pair[0]['lot_size']
    if not lot or lot!=pair[1]['lot_size'] or proposal['quantity']%lot:
        raise BalanceError('Matching whole lots unavailable.')
    lots=int(proposal['quantity']/lot)
    if lots not in config['allowed_lots'] or lots>config['maximum_lots_per_new_trade']:
        raise BalanceError('Matching quantity exceeds the permitted lot settings.')
    selection['lots']=str(lots)
    return selection,pair


def progress(record):
    return dict(state=record['state'], note=record.get('note', ''), legs=[
        dict(status=r['status'], order_id=r['order_id'], filled=r['filled'],
             quantity=r['payload']['quantity'], average=r['average'], limit=r['payload']['price'])
        for r in record['legs']])


def prepare_auto_sell(record, context):
    # Called inside the existing short submission CAS, before risk reapproval.
    if datetime.now(timezone.utc) >= datetime.fromisoformat(record['balance_auto_until']):
        raise PermissionError('Automatic entry approval expired.')
    buy, sell = record['legs']
    payload = sell['payload']
    selection = record['preview']['selection']
    source = json.loads(selection['balance_source'])
    if (buy['status'] != 'COMPLETE' or buy['filled'] != payload['quantity']
            or buy['payload']['transaction_type'] != 'BUY' or payload['transaction_type'] != 'SELL'
            or payload['order_type'] != 'LIMIT' or sell['status'] != 'NOT_SUBMITTED'):
        raise PermissionError('Unverified balance order.')
    rows = [r for r in context['broker_positions'] if r['quantity'] and r['expiry'] == selection['expiry']
            and r['tradingsymbol'] != buy['payload']['tradingsymbol']]
    if (sorted(r['tradingsymbol'] for r in rows) != source['source']
            or any(r['product'] != 'NRML' or abs(r['quantity']) != source['quantity'] for r in rows)
            or sum(r['quantity'] for r in rows)):
        raise PermissionError('Original spread changed.')
    symbol = payload['tradingsymbol']
    quote = context['quotes'].get('NFO:' + symbol) or {}
    master = [r for r in context['instruments'] if r['tradingsymbol'] == symbol]
    price = ltp_limit_price(quote, master[0]) if len(master) == 1 else None
    if not price or not is_quote_fresh(quote, 15, context['now']):
        raise PermissionError('Fresh SELL CMP unavailable.')
    record['balance_reviewed_sell_limit'] = payload['price']
    payload['price'] = price
    record['preview']['order_payloads'][1]['price'] = price


def compare(proposal, selection, pair, context, *, check_only=False):
    # Match the complete expiry, even when the user selected only two rows.
    existing=[r for r in context['broker_positions'] if r['quantity'] and r['expiry']==selection['expiry']]
    if len(existing)!=2 or sorted(r['tradingsymbol'] for r in existing)!=proposal['source']:
        raise BalanceError('The expiry contains other positions or the source spread changed. Review all positions first.')
    if any(r.get('product')!='NRML' for r in existing):
        raise BalanceError('Only matching NRML spreads can be compared.')
    legs=reconcile_nifty_hedge_allocations(existing,[])['positions']
    before=analyze(legs,context['spot'])
    fresh={}
    balance(legs,before,context,context['spot'],proposal=fresh)
    if not fresh or fresh!=proposal:
        raise BalanceError('Position, CMP or volatility changed. Refresh positions for a new suggestion.')
    additions=[]
    for instrument,sign in zip(pair,(1,-1)):
        symbol=instrument['tradingsymbol']
        quote=context['quotes'].get('NFO:'+symbol) or {}
        price=ltp_limit_price(quote,instrument)
        if not price or not is_quote_fresh(quote,120,context['now']):
            raise BalanceError('Fresh CMP required for both contracts. Refresh during market hours.')
        additions.append(dict(tradingsymbol=symbol,option_type=proposal['side'],expiry=proposal['expiry'],
                              product='NRML',account_id=legs[0]['account_id'],strike=instrument['strike'],
                              average_price=price,quantity=sign*proposal['quantity']))
    combined=reconcile_nifty_hedge_allocations(existing+additions,[])['positions']
    after=analyze(combined,context['spot'])
    if after['uncovered'] or 'points' not in after:
        raise BalanceError('Combined payoff or protection could not be verified.')
    if check_only:
        return
    def row(label,d):
        roots=' / '.join(fmt(k) for k in d['roots']) or 'None'
        return f'<tr><th>{label}</th><td>{cash(max(0,d["peak"]))}</td><td>{cash(d["loss"])}</td><td>{roots}</td></tr>'
    orders=' → '.join(f'{"BUY" if r["quantity"]>0 else "SELL"} {escape(r["tradingsymbol"])} × {abs(r["quantity"]):g} @ {cash(r["average_price"])}' for r in additions)
    markup=('<h4>After adding the pair · '+selection['mode']+'</h4><p>'+orders+'</p>'
            '<div style="overflow:auto"><table><thead><tr><th>Expiry payoff</th><th>Max profit</th>'
            '<th>Max loss</th><th>Breakevens</th></tr></thead><tbody>'+row('Before',before)+row('After',after)+
            '</tbody></table></div>'+chart(after,combined,context['spot'])+
            '<p>Assumes both CMP limits fill, before fees. The ticket refreshes prices and checks account risk. '
            'Confirm both legs after countdown. Keep the ticket open for automatic SELL after full BUY fills.</p>')
    fields={k:v for k,v in selection.items() if k in ('mode','expiry','quick_pair','lots') or k.startswith(('short_','hedge_'))}
    fields['balance_source']=json.dumps(proposal)
    return {'html':markup,'fields':fields}

