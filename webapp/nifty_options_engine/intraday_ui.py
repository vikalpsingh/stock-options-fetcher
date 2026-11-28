"""Compact intraday configuration and honest dry-run status in the NIFTY page."""
from datetime import datetime
from html import escape

from .intraday import ist, entry_timing


def basket_controls(view, now, maximum_lots):
    e = lambda v: escape(str(v), quote=True)
    ticket = view.get('basket')
    if not ticket:
        return '<p>Refresh market data to load the four target contracts.</p>'
    selected = ticket['selection']
    html = '<div class="intraday-target"><h3>Target orders · '+e(ticket['mode'])+'</h3><p>Uses the PE and CE contracts selected on this page. BUY hedges first; SELL only after their confirmed fills. CMP is a LIMIT price, not a guaranteed fill.</p>'
    html += '<div class="intraday-scroll"><table><thead><tr><th>Sequence</th><th>Contract / expiry</th><th>Lots × lot size</th><th>Qty</th><th>CMP</th><th>Bid / Ask</th><th>LIMIT</th></tr></thead><tbody>'
    prices = {p['tradingsymbol']:p['price'] for p in ticket['order_payloads']}
    for leg in ticket['legs']:
        q = leg.get('reviewed_quote') or {}
        money = lambda v: 'Unavailable' if v is None else f'₹{v:,.2f}'
        html += '<tr>'+''.join('<td>'+e(v)+'</td>' for v in [
            ('1 · ' if leg['transaction_type']=='BUY' else '2 · ')+leg['transaction_type']+' '+leg['option_type'],
            leg['tradingsymbol']+' · '+leg['expiry'],f"{selected['lots']} × {leg['lot_size']}",leg['quantity'],
            money(q.get('last_price')),money(leg.get('bid'))+' / '+money(leg.get('ask')),money(prices.get(leg['tradingsymbol']))])+'</tr>'
    html += '</tbody></table></div>'
    html += '<form method="post" action="/nifty-2/intraday/review">'
    for key in ('mode','expiry','short_pe','hedge_pe','short_ce','hedge_ce'):
        html += f'<input type="hidden" name="{key}" value="{e(selected.get(key,""))}">'
    html += '<label>Lots <select name="lots">'+''.join(f'<option value="{lots}"'+(' selected' if str(lots)==str(selected['lots']) else '')+(' disabled' if lots>maximum_lots else '')+f'>{lots}</option>' for lots in (1,2,4,6))+'</select></label>'
    html += '<button>Review &amp; register all 4 legs at CMP</button></form><small>Changing lots recalculates every quantity and risk value in the confirmation window.</small></div>'
    row = view.get('manual_review')
    if not row:
        return html
    saved = row['preview']
    age = (ist(now)-ist(datetime.fromisoformat(row['reviewed_at']))).total_seconds()
    wait = max(0,10-int(age))
    html += '<dialog id="intraday-entry-dialog"><h3>Confirm four-leg basket · '+e(row['mode'])+'</h3>'
    html += '<p><b>Maximum expiry loss: '+e(saved['max_loss'])+' INR</b> · Potential net gain: '+e(saved['net_max_profit'])+' INR · Net credit: '+e(saved['net_credit'])+' INR</p>'
    html += '<p>Automatic closing is not connected. Monitor and close this position manually, including at the 14:40 cutoff. Market direction can change; avoid fear or overconfidence.</p>'
    html += '<table><thead><tr><th>Order</th><th>LIMIT / Qty</th><th>Filled</th><th>Status / broker ID</th></tr></thead><tbody>'
    for i,leg in enumerate(row['legs']):
        p=leg['payload']
        html += f'<tr><td>{e(p["transaction_type"])} {e(p["tradingsymbol"])}</td><td>₹{e(p["price"])} / {e(p["quantity"])}</td><td data-fill="{i}">{e(leg["filled"])}</td><td data-order="{i}">{e(leg["status"])} / {e(leg["order_id"])}</td></tr>'
    html += '</tbody></table><p id="intraday-progress" role="status">'+e(row['state'])+'</p><form id="intraday-confirm">'
    html += f'<input type="hidden" name="execution_id" value="{e(row["id"])}"><label><input required type="checkbox" name="ack" value="yes"> I confirm all four orders, accept maximum loss, and will manage exits manually.</label>'
    if row['mode']=='LIVE':
        html += '<label>Type PLACE LIVE ORDERS<input required name="live_ack" autocomplete="off" pattern="PLACE LIVE ORDERS"></label>'
    html += f'<button id="intraday-go" data-wait="{wait}" data-start="{str(row["state"]=="REVIEW").lower()}">Confirm basket / resume fills</button></form><button type="button" id="intraday-dismiss">Close window</button><small>Closing this window stops automatic entry continuation, not existing broker orders. Use EXECUTION to reconcile or manage recovery.</small></dialog>'
    return html


STYLE = '''<style>
#nifty-intraday{font-size:12px;padding:12px 16px}#nifty-intraday h2{font-size:18px;margin:0 0 8px}#nifty-intraday h3{font-size:14px;margin:10px 0 6px}#nifty-intraday p{margin:6px 0;line-height:1.4}#nifty-intraday .metric{padding:7px;min-height:0}#nifty-intraday .metric strong{font-size:13px}#nifty-intraday .metrics{gap:6px;grid-template-columns:repeat(auto-fit,minmax(135px,1fr))}#nifty-intraday button,#nifty-intraday input,#nifty-intraday select{font-size:12px;padding:7px 10px}#nifty-intraday th,#nifty-intraday td{font-size:12px;padding:7px;text-align:left}#nifty-intraday .intraday-scroll{overflow-x:auto}.intraday-target{border:1px solid #b8deda;background:#f5fcfb;border-radius:8px;padding:10px;margin:10px 0}#intraday-entry-dialog{width:min(850px,94vw);border:1px solid #bad4d5;border-radius:12px;padding:16px}#intraday-entry-dialog::backdrop{background:#132b4266}#intraday-confirm{display:grid;gap:9px}#intraday-progress{font-weight:700;color:#075c60}
</style>'''

SCRIPT = r'''<script>(()=>{
const dialog=document.getElementById('intraday-entry-dialog');if(!dialog)return;
const form=document.getElementById('intraday-confirm'),button=document.getElementById('intraday-go'),status=document.getElementById('intraday-progress');
let timer=null,busy=false,remaining=Number(button.dataset.wait);dialog.showModal();
const countdown=setInterval(()=>{button.disabled=remaining>0;button.textContent=remaining>0?'Review risk · '+remaining+'s':'Confirm all 4 legs / resume fills';remaining--;if(remaining<0)clearInterval(countdown);},1000);button.disabled=remaining>0;
document.getElementById('intraday-dismiss').onclick=()=>dialog.close();dialog.addEventListener('close',()=>clearTimeout(timer));
async function send(start,values){if(busy||!dialog.open)return;busy=true;button.disabled=true;
try{const response=await fetch('/nifty-2/intraday/'+(start?'start':'advance'),{method:'POST',body:values,credentials:'same-origin'});
if(!response.ok)throw Error('Request failed. Reconcile before continuing.');const data=await response.json();
if(data.error)throw Error(data.error);button.dataset.start='false';status.textContent=data.state+' · '+data.message;
data.legs.forEach((leg,i)=>{dialog.querySelector('[data-fill="'+i+'"]').textContent=leg.filled+' / '+leg.quantity;dialog.querySelector('[data-order="'+i+'"]').textContent=leg.status+' / '+(leg.order_id||'Not sent');});
if(!data.done&&dialog.open)timer=setTimeout(()=>send(false,values),5000);
else button.disabled=data.state==='OPEN';
}catch(error){status.textContent=error.message+' No automatic retry. Check EXECUTION.';button.disabled=false;}finally{busy=false;}}
form.addEventListener('submit',event=>{event.preventDefault();if(busy)return;clearTimeout(timer);clearInterval(countdown);
send(button.dataset.start==='true',new URLSearchParams(new FormData(form)));});
})();</script>'''


def render(view, now, session, maximum_lots):
    e = lambda value: escape(str(value), quote=True)
    config = view['settings']['config']
    heartbeat = view['heartbeat']
    enabled = view['settings']['monitor_enabled']
    cutoff = ist(now).replace(hour=int(config['hard_exit_ist'][:2]), minute=int(config['hard_exit_ist'][3:5]), second=0, microsecond=0)
    minutes = max(0, int((cutoff-ist(now)).total_seconds()//60))
    timing = entry_timing(config, now, session)
    html = '<section id="nifty-intraday"><h2>NIFTY Intraday Basket Manager</h2>'
    html += '<p role="status"><strong>Manual basket entry</strong> · Automatic entry is disabled. <b>Exit monitor is DRY RUN · orders are not sent by the monitor.</b> Manage exits manually.</p>'
    html += basket_controls(view, now, maximum_lots)
    html += '<div class="metrics">'
    for label, value in [('IST clock', ist(now).strftime('%d %b %H:%M:%S')),
                         ('Market session', session.get('status', 'UNKNOWN')),
                         ('Entry timing only', timing.replace('_', ' ')),
                         ('Hard exit', f"{config['hard_exit_ist']} IST · {minutes} min remaining"),
                         ('Monitor', 'STARTED · 60 seconds' if enabled else 'STOPPED'),
                         ('Last check', heartbeat.get('last_finished') or 'Not run'),
                         ('Next due', heartbeat.get('next_check') if enabled else 'Routine monitoring stopped'),
                         ('Last result', heartbeat.get('status') or 'Not run')]:
        html += f'<div class="metric"><small>{e(label)}</small><strong>{e(value or "Unavailable")}</strong></div>'
    html += '</div><div class="actions">'
    action = 'stop' if enabled else 'start'
    html += f'<form method="post" action="/nifty-2/intraday/{action}"><button>{"Stop" if enabled else "Start"} dry-run monitor</button></form>'
    html += '<form method="post" action="/nifty-2/intraday/check"><button>Check now · no orders</button></form></div>'
    html += '<small>Stopping routine checks does not suppress the 14:40 exit-required alert. No position is closed by this dry-run monitor. Refresh the page to see updated status.</small>'
    if heartbeat.get('error_type'):
        html += '<p role="alert">Monitor error: '+e(heartbeat['error_type'])+'. Check connection and reconcile existing executions.</p>'
    html += '<details><summary>Intraday configuration · this profile</summary><form method="post" action="/nifty-2/intraday/save"><div class="fields">'
    html += '<fieldset><legend>Default lots</legend>'
    for lots in config['allowed_lots']:
        disabled = lots > maximum_lots
        html += f'<label><input type="radio" name="default_lots" value="{lots}"'+(' checked' if lots==config['default_lots'] else '')+(' disabled' if disabled else '')+f'> {lots}'+(' · above current risk limit' if disabled else '')+'</label>'
    html += '</fieldset>'
    for key, label, kind in [('profit_target_inr','Profit target (₹)','number'),('loss_trigger_inr','Loss trigger (₹)','number'),
                             ('entry_start_ist','Entry starts (IST)','time'),('entry_end_ist','Entry ends (IST)','time'),('hard_exit_ist','Mandatory exit (IST)','time')]:
        attrs = ' min="0.01" step="0.01"' if kind == 'number' else ' max="14:40"' if key == 'hard_exit_ist' else ''
        html += f'<label>{label}<input required type="{kind}" name="{key}" value="{e(config[key])}"{attrs}></label>'
    html += '<label>Target scaling<select name="target_scaling_mode">'+''.join(
        f'<option value="{mode}"'+(' selected' if config['target_scaling_mode']==mode else '')+'>'+label+'</option>'
        for mode,label in [('PER_SETUP','Fixed per setup'),('PER_LOT','Multiply by lots')])+'</select></label>'
    html += '</div><button>Save intraday configuration</button><p>Existing setup targets stay frozen. A loss trigger is not a guaranteed maximum loss. PAPER configuration only at this stage.</p></form></details>'
    html += '<h3>Registered intraday setups</h3>'
    if not view['setups']:
        html += '<p>No intraday setups registered. Existing positional trades are not automatically adopted. Review the four selected contracts above to register a new basket.</p>'
    else:
        html += '<div style="overflow-x:auto"><table><thead><tr>'+''.join('<th>'+x+'</th>' for x in ['Setup','Mode','Lots','Net P&L','Profit / loss triggers','Status','Exit reason','Last observation'])+'</tr></thead><tbody>'
        for row in view['setups']:
            m, mark = row['mandate'], row['observation']
            pnl = mark.get('net_pnl')
            verified = mark.get('quote_verified') and pnl is not None
            values = [row['strategy_id'], row['mode'], m['selected_lots'], f'₹{pnl:,.2f}' if verified else 'UNKNOWN / STALE',
                      f"₹{m['effective_profit_target']:,.2f} / ₹{m['effective_loss_trigger']:,.2f}", row['status'],
                      (row['exit_reason']+' · NOT SENT') if row['exit_reason'] else 'None', mark.get('checked_at') or 'Not checked']
            html += '<tr>'+''.join('<td>'+e(v)+'</td>' for v in values)+'</tr>'
        html += '</tbody></table></div>'
    return html+'</section>'+STYLE+SCRIPT
