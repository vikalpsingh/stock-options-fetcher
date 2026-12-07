"""Compact full-basket close controls within the existing execution form."""
from html import escape
from trade_protected_execution import basket_remaining


def render_basket_close(record):
    e = lambda value: escape(str(value), quote=True)
    if not record.get('strategy_id') or record['state'] == 'REVIEW':
        return ''
    remaining = {'SELL': 0, 'BUY': 0}
    rows = ''
    for leg in record['legs']:
        p = leg['payload']; qty = basket_remaining(record, leg)
        remaining[p['transaction_type']] += qty
        price = (record.get('close_review') or {}).get('prices', {}).get(p['tradingsymbol'])
        rows += (f'<tr><td>{e(p["tradingsymbol"])}</td><td>{"BUY back short" if p["transaction_type"] == "SELL" else "SELL hedge"}</td>'
                 f'<td>{qty}</td><td>{e(price) if price is not None else "Fresh price at next stage"}</td></tr>')
    intent = record.get('basket_close_intent') or {}
    status = ('Closed' if record['state'] == 'CLOSED' else 'Buy back shorts' if remaining['SELL'] else 'Sell remaining hedges')
    body = (f'<div class="basket-close-progress" role="status"><strong>Basket closure · {e(status)}</strong>'
            f'<p>Short quantity remaining: {remaining["SELL"]} · Hedge quantity remaining: {remaining["BUY"]} · {e(record["mode"])}</p>'
            '<small>1. Verify fills → 2. Buy back shorts → 3. Sell hedges → 4. Reconcile closure</small></div>')
    if record['state'] == 'CLOSED':
        return body
    if record['mode'] != 'LIVE':
        return body + '<p>Full-basket PAPER closure is not activated. Existing stage-by-stage simulation controls remain available.</p>'
    if record.get('basket_close_worker'):
        return body + '<p role="alert">Close worker claimed. Reconcile before recovery; do not resubmit.</p>'
    ready = record['state'] in {'OPEN','HEDGE_FILLED','SHORT_CLOSED_HEDGE_OPEN'}
    if not ready:
        return body + '<p>Use Reconcile fills to check pending orders. No replacement order is sent automatically.</p>'
    if not intent and not record.get('close_review'):
        return body + '<button formaction="/nifty-2/review-exit">Review basket exit</button>'
    dialog_id = 'basket-close-' + record['id']
    label = 'Continue basket close' if intent else 'Close basket'
    body += (f'<button type="button" onclick="document.getElementById(\'{e(dialog_id)}\').showModal()">{label}</button>'
             f'<dialog id="{e(dialog_id)}" style="max-width: min(680px,90vw);border:1px solid #aacdcb;border-radius:12px;padding:20px">'
             '<h3>Confirm full-basket close · LIVE</h3><p>This sends real LIMIT orders. Shorts close first; hedges remain until all short buybacks are confirmed.</p>'
             f'<table><thead><tr><th>Contract</th><th>Exit action</th><th>Remaining</th><th>LIMIT</th></tr></thead><tbody>{rows}</tbody></table>'
             '<p>Review the basket P&amp;L and maximum-loss figures above. Prices and ownership are rechecked; the final realised result may differ.</p>'
             '<p>This action advances one stage. Reconcile fills, then use Continue basket close for the hedge stage. Automatic monitoring is not enabled.</p>'
             '<label><input type="checkbox" name="basket_close_ack" value="yes"> I authorize closing all attributable legs of this basket.</label>'
             '<p>The execution acknowledgement and PLACE LIVE ORDERS confirmation above are also required.</p>'
             '<button type="button" onclick="this.closest(\'dialog\').close()">Back</button> '
             '<p>Manage risk deliberately. Closing can realise a loss; retain protection until short buybacks fill.</p>'
             '<button type="button" onclick="const b=this;const s=b.nextElementSibling;b.disabled=true;let n=10;s.disabled=true;b.textContent=n;const t=setInterval(function(){n--;b.textContent=n;if(n===0){clearInterval(t);s.disabled=false;b.textContent=&#39;Review complete&#39;;}},1000);">Start 10-second close review</button>'
             '<button disabled formaction="/nifty-2/close-basket">Submit close orders</button></dialog>')
    return body
