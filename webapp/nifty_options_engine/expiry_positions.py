"""Expiry view and verified execution selection; no broker calls."""
from html import escape
import json


def filter_controls(positions,executions=(),mode='LIVE',*,overview=''):
    from trade_protected_execution import basket_remaining
    groups=[]
    for r in executions:
        if r.get('mode')!=mode or r.get('state') not in {'OPEN','HEDGE_FILLED','SHORT_CLOSED_HEDGE_OPEN'} or r.get('origin')=='NIFTY3':continue
        legs=[l for l in r['legs'] if basket_remaining(r,l)>0]
        rows=[p for p in positions if any(p['tradingsymbol']==l['payload']['tradingsymbol'] for l in legs)]
        if len(rows)!=len(legs) or any(abs(p['quantity'])!=basket_remaining(r,l) for p in rows for l in legs if p['tradingsymbol']==l['payload']['tradingsymbol']):continue
        groups.append(dict(id=r['id'],symbols=[p['tradingsymbol'] for p in rows]))
    options='<option value="">All expiries</option>'+''.join('<option>'+escape(x)+'</option>' for x in sorted({str(p['expiry']) for p in positions if p.get('expiry')}))
    return ('<style>'
        '#active-positions .expiry-overview{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:6px 9px;margin:6px 0 4px;background:#f3faf9;border:1px solid #cde3e1;border-radius:12px}'
        '#active-positions .expiry-picker{flex:0 1 210px;min-width:170px;margin:0;font-size:12px;font-weight:600;color:#486471}'
        '#active-positions .expiry-picker select{display:block;width:100%;margin-top:2px;padding:5px;min-height:32px;background:#fff;font-size:14px;color:#153c49}'
        '#active-positions .expiry-metrics{flex:1;display:grid;grid-template-columns:repeat(4,minmax(90px,1fr));gap:10px}'
        '#active-positions .expiry-metric{padding:2px 9px;border-left:1px solid #d7e7e5;min-width:0}'
        '#active-positions .expiry-metric span{display:block;font-size:11px;color:#526b78;margin-bottom:4px}'
        '#active-positions .expiry-metric strong{font-size:17px;line-height:1.2;font-variant-numeric:tabular-nums;color:#173c49;overflow-wrap:anywhere}'
        '#active-positions .expiry-metric.profit{background:#e4f5ec;border-radius:8px;border-left-color:transparent}'
        '#active-positions .expiry-metric.profit strong{color:#137044}'
        '#active-positions .expiry-metric.loss{background:#fff0ee;border-radius:8px;border-left-color:transparent}'
        '#active-positions .expiry-metric.loss strong{color:#b12f36}'
        '#active-positions #expiry-close-groups{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}'
        '@media(max-width:600px){#active-positions .expiry-picker{flex-basis:100%}#active-positions .expiry-metrics{grid-template-columns:repeat(2,minmax(100px,1fr))}#active-positions .expiry-metric strong{font-size:18px}}'
        '</style><div class="expiry-overview"><label class="expiry-picker" for="position-expiry">Position expiry<select id="position-expiry">'+options+'</select></label><div id="expiry-position-summary" class="expiry-metrics" role="status" aria-live="polite" aria-atomic="true"></div></div>'
        '<small>Filtered P&amp;L is broker position P&amp;L before closing costs. See each expiry panel for modelled payoff before fees. Risk metrics above remain account-wide.</small>'
        +overview+'<div id="expiry-close-groups" data-groups="'+escape(json.dumps(groups),quote=True)+'" class="actions">'
        '<button type="button" id="select-expiry-all">Select all visible</button><button type="button" id="select-expiry-pe">Select PE pair</button><button type="button" id="select-expiry-ce">Select CE pair</button><button type="button" id="review-selected-close">Close positions</button><button type="button" id="resume-selected-close" hidden>Resume close status</button></div><p id="selected-close-note" role="status"></p>'
        '<dialog id="selected-close-dialog" style="width:min(760px,94vw);max-height:85vh;overflow:auto;border:1px solid #aacdcb;border-radius:12px;padding:20px"><h3>Review selected position closure</h3><p>Manage risk deliberately. Closing can realise a loss. Buy back shorts and verify fills before selling protective hedges. Prices may change; displayed P&amp;L is not guaranteed.</p><div style="overflow-x:auto"><table><thead><tr><th>Contract</th><th>Close action</th><th>Quantity</th><th>CMP</th><th>Est. P&amp;L</th><th>Order status</th></tr></thead><tbody id="selected-close-legs"></tbody></table></div><p id="selected-close-pnl"></p><small>CMP-based LIMIT orders may remain unfilled. Combined P&amp;L is estimated before costs, not booked profit. Recheck permits up to 1% adverse movement; larger changes require review.</small><label><input type="checkbox" id="manual-close-ack">I manually verify these LIVE quantities, including excess longs, and authorize short-first closure of all selected legs.</label><p id="selected-close-status" role="status"></p><pre id="selected-close-response" style="white-space:pre-wrap;max-height:160px;overflow:auto"></pre><button type="button" id="cancel-selected-close">Cancel</button> <button type="button" id="refresh-selected-close">Refresh quotes</button> <button type="button" id="submit-selected-close" disabled>Submit close orders</button></dialog>')


def filter_script():
    return '''<script>(()=>{const root=document.getElementById('active-positions'),get=id=>root.querySelector('#'+id),select=get('position-expiry');
const table=root.querySelector('.positions-table');
if(table) for(const row of table.tBodies[0].rows) for(const cell of row.cells)
    cell.dataset.label=table.tHead.rows[0].cells[cell.cellIndex].textContent;
const refresh=document.getElementById('nifty-market-refresh'),key='nifty2.positions.refresh';
refresh?.addEventListener('submit',event=>{
    const button=get('refresh-positions');
    try{sessionStorage.setItem(key,JSON.stringify({expiry:select.value,focus:event.submitter===button}));}catch{}
    if(button){button.disabled=true;button.textContent='Refreshing positions…';}
});
try{
    const saved=JSON.parse(sessionStorage.getItem(key));
    sessionStorage.removeItem(key);
    if(saved){
        if([...select.options].some(o=>o.value===saved.expiry))select.value=saved.expiry;
        else get('selected-close-note').textContent='Selected expiry no longer available. Showing all expiries.';
        if(saved.focus)requestAnimationFrame(()=>root.scrollIntoView());
    }
}catch{}
const choices=()=>[...root.querySelectorAll('.close-position-choice')];
function update(){let count=0,total=0,known=true,longs=0,shorts=0;for(const row of root.querySelectorAll('[data-position-expiry]')){row.hidden=!!select.value&&row.dataset.positionExpiry!==select.value;if(row.hidden)continue;count++;const p=row.dataset.positionPnl;if(p===''||!Number.isFinite(Number(p)))known=false;else total+=Number(p);const q=Number(row.dataset.positionQty);if(q>0)longs+=q;else shorts-=q;}for(const r of root.querySelectorAll('[data-match-expiry]'))r.hidden=!!select.value&&r.dataset.matchExpiry!==select.value;const summary=get('expiry-position-summary');summary.replaceChildren();const fmt=n=>n.toLocaleString('en-IN',{maximumFractionDigits:2});for(const [label,value,tone] of [['Open positions',fmt(count),''],['BUY quantity',fmt(longs),''],['SELL quantity',fmt(shorts),''],['Total P&L · '+(select.value||'All expiries'),known?(total>0?'+':total<0?'−':'')+'₹'+fmt(Math.abs(total)):'UNKNOWN',known&&total>0?'profit':known&&total<0?'loss':'']]){const card=document.createElement('div');card.className='expiry-metric '+tone;const caption=document.createElement('span'),number=document.createElement('strong');caption.textContent=label;number.textContent=value;card.append(caption,number);summary.append(card);}summary.setAttribute('aria-label',(select.value||'All expiries')+' position summary');}
function updateHedgeAlerts(){
 const rows=choices();
 const any=rows.some(c=>c.checked&&!c.closest('tr').hidden);
 for(const alert of root.querySelectorAll('[data-hedge-row]')){
   const choice=rows[Number(alert.dataset.hedgeRow)];
   alert.hidden=!choice||choice.closest('tr').hidden||(any&&!choice.checked);
 }
}
function updatePayoff(){
 updateHedgeAlerts();
 const visible=choices().filter(c=>!c.closest('tr').hidden);
 const selected=visible.filter(c=>c.checked);
 for(const panel of root.querySelectorAll('details.pf')){
   const rows=visible.filter(c=>c.closest('tr').dataset.payoffKey===panel.dataset.key);
   const picked=rows.filter(c=>c.checked);
   panel.hidden=!rows.length||!!selected.length&&!picked.length;
   let kind='';
   if(picked.length){
     kind=picked.length===rows.length?'ALL':'CUSTOM';
     for(const side of ['PE','CE']){
       if(rows.every(c=>c.checked===c.value.endsWith(side))){kind=side;break;}
     }
   }
   panel.dispatchEvent(new CustomEvent('payoff-selection',{detail:{kind,indices:rows.flatMap((c,i)=>c.checked?[i]:[])}}));
 }
}
choices().forEach(c=>c.addEventListener('change',updatePayoff));
select.onchange=()=>{choices().forEach(c=>c.checked=false);update();updatePayoff();};
for(const [id,kind] of [['select-expiry-all',''],['select-expiry-pe','PE'],['select-expiry-ce','CE']])get(id).onclick=()=>{choices().forEach(c=>c.checked=!c.closest('tr').hidden&&(!kind||c.value.endsWith(kind)));updatePayoff();get('selected-close-note').textContent='Selected '+choices().filter(c=>c.checked).length+' contracts.';};
const dialog=get('selected-close-dialog'),submit=get('submit-selected-close'),status=get('selected-close-status'),ack=get('manual-close-ack');let timer=null,poll=null,review=null,busy=false,seconds=10,version=0;
async function api(action,payload){const response=await fetch('/nifty-2/selected-close/'+action,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({payload:JSON.stringify(payload)})});const data=await response.json();if(data.error)throw Error(data.error);return data;}
function show(data){get('selected-close-pnl').textContent='Combined estimated P&L before costs: '+(data.estimated_pnl==null?'UNKNOWN':'INR '+Number(data.estimated_pnl).toFixed(2));get('selected-close-legs').replaceChildren();for(const l of data.legs){const tr=document.createElement('tr');for(const value of [l.symbol,l.side+' close @ '+(l.price==null?'Awaiting quote':Number(l.price).toFixed(2)),l.quantity,l.cmp==null?'UNKNOWN':Number(l.cmp).toFixed(2),l.estimated_pnl==null?'UNKNOWN':Number(l.estimated_pnl).toFixed(2),(l.blocker||l.status)+' '+l.filled+'/'+l.quantity]){const td=document.createElement('td');td.textContent=value;tr.append(td);}get('selected-close-legs').append(tr);}get('selected-close-response').textContent=data.note+'\\n'+data.legs.map(l=>l.symbol+' · '+l.status+' · Kite order '+(l.order_id||'not submitted')).join('\\n');}
function stop(){version++;if(timer)clearInterval(timer);if(poll)clearInterval(poll);timer=null;poll=null;submit.disabled=true;}
get('cancel-selected-close').onclick=()=>dialog.close();dialog.addEventListener('close',stop);
ack.onchange=()=>submit.disabled=busy||seconds>0||!review||review.state!=='REVIEW'||!ack.checked;
get('review-selected-close').onclick=async()=>{stop();review=null;seconds=10;ack.checked=false;const symbols=choices().filter(c=>c.checked&&!c.closest('tr').hidden).map(c=>c.value);if(!symbols.length){get('selected-close-note').textContent='Select at least one position.';return;}if(!dialog.open)dialog.showModal();show({note:'Selected positions; awaiting broker verification.',legs:choices().filter(c=>c.checked&&!c.closest('tr').hidden).map(c=>({symbol:c.value,side:Number(c.closest('tr').dataset.positionQty)<0?'BUY':'SELL',quantity:Math.abs(Number(c.closest('tr').dataset.positionQty)),price:null,status:'VERIFYING',filled:0}))});status.textContent='Verifying broker quantities and executable prices…';const generation=version;busy=true;try{const data=await api('review',{symbols});if(generation!==version)return;review=data;show(data);if(data.state!=='REVIEW'){status.textContent='Positions loaded. Resolve quote issues below, then Refresh quotes.';return;}status.textContent='Review risk and manual quantities: 10 seconds';timer=setInterval(()=>{seconds--;status.textContent=seconds?'Review risk and manual quantities: '+seconds+' seconds':'Review complete. Confirm manual quantities, then Submit.';submit.disabled=seconds>0||!ack.checked;if(!seconds){clearInterval(timer);timer=null;}},1000);}catch(e){status.textContent=e.message;}finally{busy=false;}};
get('refresh-selected-close').onclick=()=>{if(busy)return;if(review&&['ACTIVE','REVIEW_REQUIRED','CLOSED'].includes(review.state)){check();return;}get('review-selected-close').onclick();};
const resume=get('resume-selected-close');resume.hidden=!sessionStorage.getItem('nifty2-manual-close');resume.onclick=()=>{stop();review={id:sessionStorage.getItem('nifty2-manual-close')};dialog.showModal();submit.disabled=true;check();poll=setInterval(check,10000);};
async function check(){if(busy||!review)return;busy=true;try{const d=await api('status',{id:review.id});review=d;show(d);status.textContent=d.state==='ACTIVE'?'Orders active — checking Kite every 10 seconds. Hedges wait for confirmed short fills.':d.state;if(d.state==='CLOSED'){sessionStorage.removeItem('nifty2-manual-close');resume.hidden=true;}if(d.state==='CLOSED'||d.state==='REVIEW_REQUIRED'){clearInterval(poll);poll=null;}}catch(e){status.textContent=e.message+' No automatic order retry.';clearInterval(poll);poll=null;}finally{busy=false;}}
submit.onclick=async()=>{if(submit.disabled||busy||!review||review.state!=='REVIEW'||!ack.checked)return;busy=true;submit.disabled=true;sessionStorage.setItem('nifty2-manual-close',review.id);resume.hidden=false;try{const d=await api('submit',{id:review.id,confirmed:true});review=d;show(d);status.textContent=d.state==='ACTIVE'?'Orders active — checking Kite every 10 seconds. Hedges wait for confirmed short fills.':d.state;get('cancel-selected-close').textContent='Hide status (orders remain active)';get('selected-close-note').textContent='Close review '+review.id+' — keep this popup open for hedge continuation.';if(d.state==='ACTIVE')poll=setInterval(check,10000);}catch(e){status.textContent=e.message+' No automatic retry; reconcile before creating another review.';}finally{busy=false;}};
update();updateHedgeAlerts();})();</script>'''
