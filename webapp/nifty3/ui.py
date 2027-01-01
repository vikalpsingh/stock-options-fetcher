"""Compact NIFTY 3.0 page. Provider values are rendered as text, never HTML."""
from html import escape
from .probability_ui import HTML as PROBABILITY_HTML, CSS as PROBABILITY_CSS, SCRIPT as PROBABILITY_SCRIPT


from desk_theme import desk_header


def render(navigation, account=""):
    header = desk_header(account, navigation, "nifty3")
    return ('''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>NIFTY-Research</title>
<style>[hidden]{display:none!important}body{margin:0;background:#eef6f7;color:#193743;font:14px system-ui}main{max-width:1400px;margin:auto;padding:18px}nav{display:grid!important;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));padding:8px;border:1px solid #b8dfe6;border-radius:16px;background:linear-gradient(110deg,#f8fdff,#ecfffa);box-shadow:0 8px 22px #1648560d}nav a{text-align:center;font-weight:700;font-size:13px;background:linear-gradient(110deg,#e3f3ff,#ecfcff)}nav a[aria-current=page]{background:linear-gradient(110deg,#145469,#087b79);color:white;box-shadow:0 4px 12px #14687530}label:has(input[type=checkbox]){flex-direction:row;align-items:center}nav,.actions{display:flex;flex-wrap:wrap;gap:8px}nav a,button{padding:9px 14px;border:1px solid #b8d6dc;border-radius:7px;background:#e5f7fa;color:#17465a;text-decoration:none}section{background:white;border:1px solid #cce0e3;border-radius:10px;padding:16px;margin:12px 0}h1{font-size:24px}h2{font-size:17px;margin:0 0 12px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:12px}label{display:flex;flex-direction:column;gap:5px}input,select{padding:9px;border:1px solid #b8d6dc;border-radius:5px;max-width:100%}button{cursor:pointer;background:#087b79;color:white}button:disabled{background:#e4ebee;color:#63747c;cursor:not-allowed}#notice{padding:10px;background:#fff3d7}#error{color:#a32222;white-space:pre-wrap}.table{overflow:auto}table{width:100%;border-collapse:collapse}th,td{padding:9px;text-align:left;border-bottom:1px solid #e0ebed}small{color:#58727c}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}.metric{padding:9px 11px;background:#f4f9fa;border:1px solid #dbe9ec;border-radius:7px}.metric strong{display:block;font-size:18px;margin-top:3px}.metric small{font-size:11px}.section-head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px}.loss strong{color:#b22c32}.profit strong{color:#087b62}dialog{width:min(740px,90vw);max-height:80vh;overflow:auto;border:1px solid #b8d6dc;border-radius:12px;padding:20px;color:#193743}dialog::backdrop{background:#142b3d88}dialog li{margin:8px 0}#risk-status{font-size:12px;margin:8px 0}
/* Consistent spacing and sizing for the NIFTY3 workspace. */
*{box-sizing:border-box}body{line-height:1.45;background:#f2f6f8}main{padding:16px 20px 28px}
h1{font-size:22px;margin:18px 0 10px;letter-spacing:-.35px}
section{padding:16px 18px;margin:12px 0;border-color:#dce6eb;box-shadow:0 2px 8px #19374305}
h2{font-size:16px;margin-bottom:12px;letter-spacing:-.15px}p{margin:8px 0}p:empty{display:none}
[data-clean="stop"],#stop-entry,#exit-stop{background:#a62422;color:white;border-color:#a62422}
#notice{border:1px solid #eadfbd;border-radius:8px;font-size:12px;padding:9px 12px}
.grid{gap:12px 16px;align-items:end}.grid>*,.metrics>*{min-width:0}
label{font-size:12px;font-weight:600;color:#455f70;gap:6px}
input:not([type=checkbox]),select{width:100%;height:38px;padding:7px 10px;background:#fff;color:#193743;font:inherit;font-size:13px;border-color:#cbdbe3;border-radius:6px}
input[type=checkbox]{flex:0 0 auto;width:16px;height:16px;accent-color:#087b79}
button{min-height:38px;font:600 12px system-ui;line-height:1.3;padding:9px 14px;white-space:normal}
button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #4babbc;outline-offset:2px}
.actions{align-items:center}.section-head h2{margin:0}.section-head{margin-bottom:12px}
.configuration-panel>.grid:first-of-type{grid-template-columns:repeat(4,minmax(0,1fr))}
.configuration-panel .risk-heading{font-size:12px;text-transform:uppercase;letter-spacing:.6px;color:#58727c;border-top:1px solid #e5edf1;padding-top:14px;margin:14px 0 9px}
.configuration-panel .risk-grid{grid-template-columns:repeat(3,minmax(0,1fr));padding:12px;background:#f5f9fa;border:1px solid #e2ebee;border-radius:8px}
.configuration-panel details{border:1px solid #e2ebee;border-radius:8px;padding:10px 12px;background:#fbfdfe}
summary{cursor:pointer;font-size:12px;font-weight:600;color:#365968}details[open]>summary{margin-bottom:10px}
.configuration-panel .config-actions{border-top:1px solid #e5edf1;padding-top:12px;margin-top:12px;justify-content:flex-end}
#save,#preview,#refresh,#details,#live-info{background:#f4f9fa;color:#17616c;border-color:#c7dfe4}
.configuration-panel small{font-size:11px}.metric{padding:10px 12px}.metric strong{font-size:17px;font-variant-numeric:tabular-nums}
th{font-size:11px;color:#58727c;background:#f7fafb}td{font-size:12px;font-variant-numeric:tabular-nums}
dialog{padding:18px;width:min(800px,94vw)}dialog>label{margin:9px 0}dialog .actions{gap:8px;margin-top:12px}
@media(max-width:900px){.configuration-panel>.grid:first-of-type,.configuration-panel .risk-grid{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:12px}.grid{gap:10px 12px}}
@media(max-width:540px){main{padding:8px}section{padding:12px;margin:10px 0}h1{font-size:20px}.configuration-panel>.grid:first-of-type,.configuration-panel .risk-grid{grid-template-columns:1fr}.configuration-panel .config-actions{display:grid;grid-template-columns:1fr}.actions button{flex:1 1 140px}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}dialog{padding:12px}nav a{min-width:0;font-size:12px}}
</style></head><body>'''+header+'''
<h1>NIFTY-Research · Basket execution</h1><p id="notice">PAPER by default; explicit LIVE activation required. LIVE LIMIT entry is available after explicit activation and fresh risk checks. Automated exits are not activated.</p>
<section><h2>Market & system status</h2><div class="actions"><strong id="system">Loading profile…</strong><button id="refresh">Refresh Status</button><button id="disable">Disable New Entries</button></div><p id="error" role="alert"></p></section>
<section aria-label="Expiry and directional guidance"><h2>Expiry &amp; NIFTY2 direction</h2><p><strong>NIFTY expiry: Tuesday, or the previous trading day on an exchange holiday.</strong> Use the broker-listed expiry. New positions need at least 20 calendar days to expiry; next week is usually ineligible.</p><p id="nifty2-direction">Generate or refresh a preview to load NIFTY2 PE/CE permissions.</p><button type="button" id="direction-pair" hidden></button><p>Strategy suggestions are not order approval. Closed markets, missing evidence and broker risk checks still block entry.</p></section><section class="configuration-panel"><h2>Strategy configuration</h2><div class="grid"><label>Strategy<select id="strategy"><option>IRON_CONDOR</option><option>BULL_PUT_SPREAD</option><option>BEAR_CALL_SPREAD</option></select></label><label>Listed expiry<select id="expiry"></select></label><label>Lots<select id="lots"><option>1</option><option>2</option><option>4</option><option>6</option></select></label><label>Execution mode<select id="execution_mode"><option>PAPER</option><option>LIVE</option></select></label><label>OTM points<input id="otm_points" type="number" min="500"></label><label>Minimum OTM %<input id="min_otm_pct" type="number" min="2" step="0.1"></label><label>Hedge width<input id="hedge_width" type="number" min="100" step="100"></label></div><p><small>Both OTM limits apply: the larger of points or spot Ã— percentage. Hedges remain further OTM.</small></p><h3 class="risk-heading">Entry risk limits</h3><div class="grid risk-grid"><label>Portfolio loss cap ₹<input id="portfolio_loss_cap" type="number" min="1"></label><label>Minimum net credit after costs ₹<input id="min_net_credit" type="number" min="1"></label><label>Maximum loss per lot ₹<input id="max_loss_per_lot" type="number" min="1"></label></div><details style="margin-top:14px"><summary>Advanced selection &amp; manual exit plan</summary><p><small>Trend-adjusted: threatened wing moves 100 points outward. Expected-move adjustment applies only to Adaptive PAPER mode. Profit target remains a feasibility check; targets and loss triggers do not place automatic exit orders.</small></p><div class="grid"><label>Strike selection<select id="strike_selection"><option>FIXED_OTM</option><option>TREND_ADJUSTED</option><option>VOLATILITY_ADAPTIVE</option></select></label><label id="adaptive-setting" hidden>Expected-move adjustment<select id="adjustment_factor"><option value="0.05">5%</option><option value="0.1">10%</option><option value="0.15">15%</option></select></label><label>Minimum DTE (20–45)<input id="min_dte" type="number" min="20"></label><label>Planned profit target ₹ (feasibility check)<input id="profit_target" type="number" min="1"></label><label>Planned loss trigger ₹ (no automatic exit)<input id="loss_trigger" type="number" min="1"></label><label>Scaling<select id="scaling"><option>PER_SETUP</option><option>PER_LOT</option></select></label><label>New entries<select id="entries_enabled"><option value="true">Enabled for preview</option><option value="false">Disabled</option></select></label></div></details><div class="actions" style="margin-top:12px"><label id="live-setting" hidden><input id="activate-live" type="checkbox">Enable LIVE orders for this profile</label></div><p><small>Entry window: full verified exchange trading session · Manual exits required. Saved configuration values are preserved.</small></p><div class="actions config-actions"><button id="save">Save configuration</button><button id="generate">Generate Basket</button><button id="preview">Validate &amp; Preview</button></div><details style="margin-top:12px"><summary>Testing &amp; availability</summary><div class="actions"><label><input type="checkbox" id="test-rejection">Closed-market rejection test (simulated, no Kite orders)</label><button id="live-info" type="button">LIVE availability</button></div></details></section>
<section><h2>Generated option basket</h2><div class="table"><table><thead><tr><th>Action</th><th>Contract</th><th>Strike</th><th>Expiry</th><th>Quantity</th><th>LIMIT</th><th>LTP</th><th>Valuation / basis</th><th>Depth</th><th>Quote time</th></tr></thead><tbody id="legs"></tbody></table></div></section>
<section><h2>Dynamic Strike Adjustment</h2><p id="dynamic-decision">Generate a basket to compare configurations. Adaptive mode is PAPER-only.</p><div id="dynamic-comparison" class="table"></div><p id="delta-search-status"></p><div id="delta-candidates" class="table"></div></section><section id="readiness-card"><div class="section-head"><h2>Condor Readiness &amp; Market Insight <small id="readiness-header-score">— awaiting data</small></h2><div class="actions"><button id="refresh-readiness">Refresh IV / VWAP / Greeks</button><button id="gpt-readiness">Get GPT Analysis</button></div></div><div class="metrics"><div class="metric"><small>Readiness · not POP</small><strong id="readiness-score">UNKNOWN</strong></div><div class="metric"><small>Evidence coverage</small><strong id="readiness-coverage">0%</strong></div><div class="metric"><small>Market regime</small><strong id="readiness-regime">UNKNOWN</strong></div><div class="metric"><small>Target feasibility</small><strong id="readiness-feasibility">UNVERIFIED</strong></div></div><p><strong id="readiness-decision">Decision: awaiting evidence</strong></p><p id="readiness-best"></p><p id="readiness-summary">Generate a basket to calculate local indicators. GPT is not required.</p><details><summary>Indicators, thresholds &amp; missing evidence</summary><div class="table"><table><thead><tr><th>Indicator</th><th>Value</th><th>Threshold</th><th>Status</th><th>Points</th></tr></thead><tbody id="readiness-rows"></tbody></table></div><p id="readiness-extra"></p><p id="analytics-assumptions"><strong>Analytics assumptions:</strong> fixed rate 6% · Directional budget ₹5,000 · IV budget ₹3,000.</p></details><details><summary>Market and execution vetoes</summary><ul id="readiness-vetoes"></ul></details><p id="readiness-ai" role="status"></p></section>
<section><div class="section-head"><h2>Margin & risk preview</h2><button id="details" type="button">Model & validation details</button></div><p id="risk-status">Generate and validate a basket.</p><div id="risk" class="metrics"></div><p id="check-summary"></p><button id="place-basket" disabled>Place Basket</button></section>
<dialog id="risk-dialog" aria-labelledby="risk-title"><div class="section-head"><h2 id="risk-title">Model & validation details</h2><button type="button" id="close-details">Close</button></div><p id="model-note"></p><ul id="checks"></ul><p id="expiry-note"></p></dialog>
<dialog id="live-dialog" aria-labelledby="live-title"><h2 id="live-title">Enable LIVE entry</h2><p>Select LIVE, tick Enable LIVE orders and save configuration. Kite Setup LIVE permission must also be enabled. Generate a fresh basket, review risk and confirm after ten seconds. BUY fills must be verified before SELL. Automated exits remain unavailable.</p><p>No LIVE setting has been changed and no order has been sent.</p><button type="button" id="close-live">Close</button></dialog>
<dialog id="order-dialog" aria-labelledby="order-title"><div class="section-head"><h2 id="order-title">Review NIFTY basket · PAPER</h2><button id="close-order" type="button">Close</button></div><p>Markets can move in either direction. Review the full possible loss; avoid decisions driven by fear or overconfidence.</p><div class="table"><table><thead><tr><th>Action</th><th>Contract</th><th>Qty</th><th>LTP</th><th>Quoted LIMIT</th></tr></thead><tbody id="order-legs"></tbody></table></div><div id="order-risk" class="metrics"></div><p id="order-basis"></p><button type="button" id="review-direction-pair" hidden></button><div id="pre-submit-checks" role="status" style="padding:10px;background:#f5f9fa;border-radius:6px"></div><p><strong>LIMIT entry:</strong> <span id="entry-policy">Reviewed strikes and prices stay fixed.</span> Orders may remain pending if prices move. BUY hedges first; SELL only after all selected hedges fill. Automated exits are not activated. Stay on this page to monitor entry.</p><label id="override-choice" hidden><input id="strategy-override" type="checkbox">I accept overriding the regime and credit-efficiency filters for this basket only. Mandatory risk checks still apply.</label><label><input id="order-ack" type="checkbox">I reviewed the contracts and maximum loss, authorize the LIMIT pricing policy shown above in the selected mode and will manage exits manually. Profit targets and stops are not automatic.</label><p id="order-phase" role="status">1. BUY hedges → 2. Verify BUY fills → 3. SELL shorts → 4. Verify basket</p><p id="order-status" role="status" aria-live="polite"></p><details><summary>Kite execution console · sanitized status</summary><pre id="kite-console" style="white-space:pre-wrap;max-height:180px;overflow:auto;font-size:12px" aria-live="polite"></pre></details><button type="button" data-clean="stop">Stop all entries &amp; clean</button><button id="check-reservation" hidden type="button">Verify earlier basket</button><button id="stop-entry" type="button" hidden>Stop entry</button><button id="continue-execution" type="button" hidden>Revalidate &amp; continue confirmed basket</button><div class="actions"><button id="refresh-order" type="button">Refresh</button><button id="countdown" type="button">Start 10-second countdown</button><button id="cancel-review" type="button" hidden>Cancel countdown</button><button id="submit-basket" disabled type="button">Submit</button></div></dialog>
<section><div class="section-head"><h2>Active basket monitoring</h2><div class="actions"><button type="button" data-clean="stop">Stop all entries &amp; clean</button><button type="button" data-clean="refresh">Refresh &amp; clean list</button></div></div><p id="stop-note" role="status">Stop entry prevents unsent legs. Orders already sent to Kite may still fill. It does not close positions.</p><div id="saved-entries" class="actions"></div><p>The entry dialog checks broker fills every ten seconds while open. It does not manage existing NIFTY-Positions positions. Automated exits remain unavailable.</p><p>Manual LIVE exit · Review short buybacks first. After all shorts fill, review hedge sales at fresh LIMIT prices. No automatic retries.</p>
<dialog id="exit-dialog"><h2>Close entire basket · LIVE</h2><strong>Profile · '''+escape(account)+'''</strong>
<pre id="exit-summary" style="white-space:pre-wrap"></pre><p id="exit-note" role="status"></p>
<div class="actions"><button id="exit-stop">Stop entry</button><button id="release-empty" hidden>Verify empty attempt &amp; release</button><button id="exit-refresh">Refresh status</button><button id="exit-review" hidden>Review exit</button>
<button id="exit-confirm" hidden>Confirm LIVE exit</button><button id="exit-back">Back</button></div></dialog></section>
<section><h2>Execution event history</h2><p>Generate and Preview never submit orders. Submitted baskets are available through Resume basket; fills and order IDs appear in the entry dialog.</p></section><section><div class="section-head"><h2>Strategy performance · realised fills</h2><button id="refresh-performance" type="button">Refresh diagnostics</button></div><p id="performance-source">Account-scoped PAPER/LIVE results. No historical backtest has been supplied.</p><div id="performance-metrics" class="metrics"></div><p id="performance-baseline"></p><details><summary>Monthly, annual and loss-attribution segments</summary><div id="performance-segments" class="table"></div></details><p id="performance-limits"></p></section><section><h2>Completed baskets</h2><p>No NIFTY-Research completed baskets or performance statistics.</p></section></main>
<script>
(()=>{const $=id=>document.getElementById(id);let state,busy=false,currentPreview=null,timer=null,reviewStarted=0,submitting=false,executionId=null,statusTimer=null,statusBusy=false,priceRefreshBusy=false;
const whole=v=>v==null||v===''?'UNKNOWN':Number.isFinite(Number(v))?Number(v).toLocaleString('en-IN',{maximumFractionDigits:0}):String(v);
const display=v=>typeof v==='number'?whole(v):v;
const fields=['min_dte','portfolio_loss_cap','min_net_credit','max_loss_per_lot','strategy','expiry','lots','otm_points','min_otm_pct','hedge_width','profit_target','loss_trigger','scaling','entries_enabled','execution_mode','strike_selection','adjustment_factor'];
async function api(action,body){const r=await fetch('/nifty3/'+action,{credentials:'same-origin',...(body?{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({payload:JSON.stringify({...body,csrf:state.csrf})})}:{})});const d=await r.json();if(d.error)throw Error(d.error);return d;}
function config(){return {...state.config,...Object.fromEntries(fields.map(k=>[k,k==='entries_enabled'?$(k).value==='true':$(k).value]))};}
function invalidate(){showDirection(null);showDynamic(null);showDeltaSearch(null);showReadiness(null);resetReview();currentPreview=null;$('place-basket').disabled=true;if($('order-dialog').open)$('order-dialog').close(); $('risk').replaceChildren();$('risk-status').textContent='Selection changed; validate again.';$('model-note').textContent='';$('check-summary').textContent='';$('checks').replaceChildren();$('expiry-note').textContent='';$('legs').replaceChildren(); }
function configVisibility(){$('adaptive-setting').hidden=$('strike_selection').value!=='VOLATILITY_ADAPTIVE';$('live-setting').hidden=$('execution_mode').value!=='LIVE';}
let exitId=null,exitReview=null,exitBusy=false,exitTimer;
const stoppedIds=new Set();
function detachEntry(id){
 if(executionId!==id)return;
 clearInterval(statusTimer);statusTimer=null;executionId=null;
 sessionStorage.removeItem('nifty3-entry');
}
async function stopEntry(id,button,note){
 button.disabled=true;
 try{
  const result=await api('execution-stop',{execution_id:id,preview_id:id?undefined:currentPreview?.preview_id,confirmation:true});
  if(id){stoppedIds.add(id);if(executionId===id&&!$('order-dialog').open)detachEntry(id);}
  if(result.execution_id)stoppedIds.add(result.execution_id);
  for(const b of $('saved-entries').querySelectorAll('[data-stop]'))if(b.dataset.stop===id)b.disabled=true;
  consoleEvent(result.note);button.hidden=true;
  if(id&&id===executionId){$('continue-execution').hidden=true;$('order-phase').textContent=result.note;}
  if(id&&exitId===id&&$('exit-dialog').open)await exitAction('close-status');
  note.textContent=result.note;
 }catch(e){note.textContent='Stop not confirmed. '+e.message;}
 finally{button.disabled=stoppedIds.has(id);}
}
$('stop-entry').onclick=()=>stopEntry(executionId,$('stop-entry'),$('order-status'));
$('exit-stop').onclick=()=>stopEntry(exitId,$('exit-stop'),$('exit-note'));
$('release-empty').onclick=async()=>{
 const id=exitId;
 if(!confirm('Verify the original order date in Kite first. I confirmed no order or fill for these contracts. Release this stopped attempt only if current orders, trades and positions are clear?'))return;
 $('release-empty').disabled=true;
 try{
  const r=await api('release-empty',{execution_id:id,confirmation:true});
  detachEntry(id);$('release-empty').hidden=true;$('exit-note').textContent=r.note;
  await exitAction('close-status');
  await cleanMonitoring(false);
 }catch(e){$('exit-note').textContent=e.message;}
 finally{$('release-empty').disabled=false;}
};
function showReservation(conflict){
 const button=$('check-reservation');
 button.hidden=!conflict;
 if(!conflict)return;
 button.textContent='Verify earlier basket '+conflict.id.slice(0,8);
 button.onclick=()=>{
  $('order-dialog').close();
  if(executionId)detachEntry(executionId);
  addExit(conflict.id);
  Array.from($('saved-entries').children).find(b=>b.dataset.exit===conflict.id)?.click();
 };
}
function addExit(id){
 if(!id||Array.from($('saved-entries').children).some(e=>e.dataset.exit===id))return;
 const b=document.createElement('button');b.dataset.exit=id;b.textContent='Close entire basket · '+id.slice(0,8);
 b.onclick=()=>{if(exitBusy)return;exitId=id;$('exit-stop').hidden=false;$('release-empty').hidden=true;$('exit-summary').textContent='';$('exit-dialog').showModal();exitAction('close-status')};
 $('saved-entries').append(b);
 const stop=document.createElement('button');stop.dataset.stop=id;stop.textContent='Stop entry · '+id.slice(0,8);
 stop.onclick=()=>stopEntry(id,stop,$('stop-note'));$('saved-entries').append(stop);
}
async function exitAction(action){
 if(exitBusy||!exitId||!$('exit-dialog').open)return;
 clearTimeout(exitTimer);exitBusy=true;
 const id=exitId,token=exitReview;exitReview=null;
 $('exit-confirm').hidden=$('exit-review').hidden=true;
 $('exit-refresh').disabled=$('exit-back').disabled=true;
 $('exit-note').textContent=action==='close'?'Submitting approved LIMIT orders…':'Checking broker positions and fills…';
 try{
  const d=await api(action,{execution_id:id,review_id:token,confirmation:action==='close'});
  $('exit-stop').hidden=!!d.entry_stopped||d.ready||['OPEN','CLOSED','EXIT_PENDING','PARTIALLY_CLOSED'].includes(d.state);
  $('release-empty').hidden=!d.can_release;
  $('release-empty').disabled=!d.can_release;
  const lines=[id+' · '+d.state+(d.entry_stopped?' · ENTRY STOPPED':''),'Entry maximum loss ₹'+(d.maximum_loss??'unavailable')];
  for(const leg of d.legs)if(leg.remaining)lines.push('Exit '+leg.side+' '+leg.symbol+' · remaining '+leg.remaining+' · entry ₹'+leg.entry+(d.prices?.[leg.symbol]?' · LIMIT ₹'+d.prices[leg.symbol]:''));
  for(const l of d.entry_orders||[])lines.push('Entry '+l.side+' '+l.symbol+' · '+l.status+' · confirmed fills '+l.filled+'/'+l.quantity+(l.note?' · '+l.note:''));
  for(const o of d.orders)lines.push(o.symbol+' · '+o.status+' · filled '+o.filled+'/'+o.quantity+' · '+(o.order_id||'Verify in Kite'));
  $('exit-summary').textContent=lines.join('\\n');
  const label=d.stage==='SHORTS'?'BUY back shorts':'SELL remaining hedges';
  if(d.review_id){
   exitReview=d.review_id;$('exit-confirm').textContent='Confirm LIVE · '+label;$('exit-confirm').hidden=false;
   $('exit-note').textContent='Only the priced legs will be submitted. Review expires in 120 seconds. LIMIT fills are not guaranteed.';
  }else if(d.ready){
   $('exit-note').textContent='Check remaining quantities before continuing.';$('exit-review').textContent='Review · '+label;$('exit-review').hidden=false;
  }else if(['EXIT_PENDING','PARTIALLY_CLOSED'].includes(d.state)){
   $('exit-note').textContent='Waiting for verified fills. Check open orders in Kite.';exitTimer=setTimeout(()=>exitAction('close-status'),5000);
  }else if(d.can_release){
   const until=performance.now()+1000*(d.release_wait||0);
   function tick(){
    if(exitId!==id||!$('exit-dialog').open)return;
    const seconds=Math.ceil((until-performance.now())/1000);
    $('release-empty').disabled=seconds>0;
    $('exit-note').textContent=seconds>0?'Waiting for delayed Kite reports · '+seconds+'s remaining.':'Ready to verify. Confirm no matching orders or fills in Kite for the original trading day.';
    if(seconds>0)exitTimer=setTimeout(tick,500);
   }
   tick();
  }else $('exit-note').textContent=d.state==='CLOSED'?'No remaining basket quantities.':'Reconciliation required. Verify fills and pending orders in Kite.';
 }catch(e){$('exit-note').textContent=e.message+' Verify broker status before continuing.'}
 finally{exitBusy=false;$('exit-refresh').disabled=$('exit-back').disabled=false}
}
$('exit-dialog').oncancel=e=>{if(exitBusy)e.preventDefault()};
$('exit-dialog').onclose=()=>{clearTimeout(exitTimer);exitReview=exitId=null};
$('exit-back').onclick=()=>$('exit-dialog').close();
$('exit-refresh').onclick=()=>exitAction('close-status');
$('exit-review').onclick=()=>exitAction('close-review');
$('exit-confirm').onclick=()=>{if(exitReview)exitAction('close')};
function renderActive(entries){
 const list=$('saved-entries');list.replaceChildren();
 for(const entry of entries){
  const id=entry.execution_id;if(!id)continue;
  if(entry.stopped)stoppedIds.add(id);
  const button=document.createElement('button');
  button.textContent=(entry.stopped?'Stopped · ':'')+(entry.state||'Monitor')+' · '+id.slice(0,8);
  button.onclick=()=>{executionId=id;$('order-dialog').showModal();$('countdown').disabled=true;$('submit-basket').disabled=true;
    $('stop-entry').hidden=!!entry.stopped||entry.state==='OPEN'||!!entry.exiting;
    pollExecution();if(statusTimer)clearInterval(statusTimer);statusTimer=setInterval(pollExecution,10000);};
  list.append(button);addExit(id);
  if(entry.stopped||entry.state==='OPEN'||entry.exiting)list.lastElementChild.remove();
 }
 if(!list.childElementCount)list.textContent='No active baskets.';
}
async function cleanMonitoring(stopAll){
 if(stopAll&&!confirm('Stop all unfinished NIFTY-Research entries for this profile? Orders already sent may still fill. Open positions and exits will remain active.'))return;
 const buttons=document.querySelectorAll('[data-clean]');
 buttons.forEach(b=>b.disabled=true);
 try{
  const result=stopAll?await api('stop-and-clean',{confirmation:true}):await api('state');
  if(stopAll){
   resetReview();currentPreview=null;$('place-basket').disabled=true;
   if(executionId)detachEntry(executionId);
   $('order-dialog').close();
  }
  renderActive(result.active||[]);
  $('stop-note').textContent=stopAll?'Stopped '+result.stopped+' entries. Cleared '+result.cleared+' unsubmitted baskets. Check Kite for orders already sent.':'List refreshed. Closed baskets are hidden. Open and unresolved baskets remain visible.';
 }catch(e){$('stop-note').textContent=e.message;$('order-status').textContent=e.message;}
 finally{buttons.forEach(b=>b.disabled=false);}
}
document.querySelectorAll('[data-clean]').forEach(b=>b.onclick=()=>cleanMonitoring(b.dataset.clean==='stop'));
async function load(){state=await api('state');renderActive(state.active||[]);$('analytics-assumptions').textContent='Analytics assumptions: fixed rate 6% · Assumption date '+state.config.analytics_rate_date+' (IST today) · Directional budget ₹5,000 · IV budget ₹3,000. Not an observed market rate.';for(const k of fields)$(k).value=String(state.config[k]);configVisibility();$('system').textContent=state.config.execution_mode+' · '+state.scheduler_status;const data=await api('expiries');$('expiry').replaceChildren();for(const e of data.expiries){const o=document.createElement('option');o.value=e.expiry;o.textContent=e.expiry+' · '+e.dte+' DTE · lot '+e.lot_sizes.join('/')+(e.eligible?'':' · outside policy');$('expiry').append(o);}if(data.expiries.some(e=>e.expiry===state.config.expiry&&e.dte>28&&e.eligible))$('expiry').value=state.config.expiry;else $('expiry').value=data.expiries.find(e=>e.dte>28&&e.dte<=35&&e.eligible)?.expiry||data.expiries.find(e=>e.eligible&&e.dte>28)?.expiry||'';}
async function run(action){if(busy)return;busy=true;$('error').textContent='';try{if(action==='refresh'){await load();invalidate();return;}if(action==='save'){await api('config',{config:config(),live_ack:$('activate-live').checked});$('system').textContent=config().execution_mode+' configuration saved';return;}if(action==='disable'){invalidate();await api('disable',{});await load();return;}invalidate();$('system').textContent='1/3 Connecting to Kite → 2/3 resolving listed strikes → 3/3 calculating combined basket';const d=await api(action,{config:config()});currentPreview=d;showDirection(d);showDynamic(d.dynamic_selection);showDeltaSearch(d.delta_search);showReadiness(d.readiness);$('place-basket').disabled=false;$('system').textContent='Basket ready · '+d.valuation_status+' · '+(d.trend_adjustment?.reason||'');$('legs').replaceChildren();for(const l of d.legs){const tr=document.createElement('tr');for(const k of ['side','symbol','strike','expiry','quantity','limit','ltp','price_basis','depth_quantity','quote_timestamp']){const td=document.createElement('td');td.textContent=display(l[k])??'—';tr.append(td);}$('legs').append(tr);}$('risk-status').textContent=d.valuation_status;$('risk').replaceChildren();
const metrics=[['Max profit',d.maximum_profit,'profit'],['Max loss',d.maximum_loss,'loss'],['POP · expiry model',d.pop_pct,'percent'],['Margin',d.margin,''],['Available margin · Kite',d.available_margin,''],['50% margin limit',d.margin_limit,''],['Available funds · Kite',d.available_funds,''],['Net credit',d.net_credit,''],['Gross credit',d.gross_credit,''],['Est. costs',d.estimated_costs,''],['Profit target',d.target,''],['Loss trigger',d.loss_trigger,''],['Target close debit',d.target_close_debit,'']];
for(const [label,value,type] of metrics){const box=document.createElement('div');box.className='metric '+type;const name=document.createElement('small'),amount=document.createElement('strong');name.textContent=label;amount.textContent=value==null?'UNKNOWN':(type==='percent'?'':'₹')+Number(value).toLocaleString('en-IN',{maximumFractionDigits:0})+(type==='percent'?'%':'');box.append(name,amount);$('risk').append(box);}
$('model-note').textContent=d.pop_basis||'';$('check-summary').textContent=(d.reasons?.length||0)+' validation issues · '+d.config.execution_mode;
$('checks').replaceChildren();for(const reason of d.reasons||[]){const li=document.createElement('li');li.textContent=reason;$('checks').append(li);}$('expiry-note').textContent=d.expires_at?'Preview expires '+d.expires_at+' · '+d.execution_blocker:'';}catch(e){$('error').textContent=e.message;}finally{busy=false;}}
function consoleEvent(message){const box=$('kite-console');const lines=box.textContent.split('\\n').filter(Boolean);lines.push(new Date().toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata'})+' IST · '+message);box.textContent=lines.slice(-80).join('\\n');box.scrollTop=box.scrollHeight;}
let reviewEpoch=0,grantDeadline=0;
function stopTimer(){clearInterval(timer);timer=null;}
function resetReview(){
 $('check-reservation').hidden=true;$('stop-entry').hidden=!executionId&&!submitting;reviewEpoch++;stopTimer();reviewStarted=0;grantDeadline=0;priceRefreshBusy=false;
 $('submit-basket').disabled=true;$('countdown').disabled=false;$('countdown').hidden=false;
 $('cancel-review').hidden=true;$('refresh-order').disabled=false;
 for(const id of ['order-ack','strategy-override']){$(id).checked=false;$(id).disabled=false}
}
function reviewValid(){
 return currentPreview&&(currentPreview.submit_until?performance.now()<grantDeadline:Date.now()<Date.parse(currentPreview.expires_at));
}
function activeReview(epoch){return epoch===reviewEpoch&&$('order-dialog').open&&!executionId}
function expiredReview(message){
 stopTimer();reviewStarted=0;grantDeadline=0;
 $('submit-basket').disabled=true;$('cancel-review').hidden=true;$('countdown').hidden=true;
 $('refresh-order').disabled=false;$('order-status').textContent=message+' Refresh to review again.';
}
function mandatoryReasons(){if(!currentPreview)return ['Refresh basket first.'];if($('test-rejection').checked)return [];const waived=$('strategy-override').checked?currentPreview.strategy_override_reasons||[]:[];const reasons=(currentPreview.reasons||[]).filter(r=>!waived.includes(r));if(currentPreview.capital_check?.allowed!==true)reasons.push(...(currentPreview.capital_check?.reasons||['Capital verification required']));return [...new Set(reasons)];}
function reviewMessages(){
 const raw=mandatoryReasons(),out=new Set(),stale=new Set();
 for(const r of raw){
   const quote=r.match(/^(NIFTY[A-Z0-9]+)(?: quote freshness:|: quote older than)/);
   if(quote){stale.add(quote[1]);continue;}
   if(r.includes('current spot timestamp:')){out.add('NIFTY spot is stale. Refresh for a new Kite quote.');continue;}
   if(r.startsWith('Maximum loss per lot exceeds')||r.startsWith('Maximum loss exceeds configured per-lot')){
     const c=currentPreview.config,loss=currentPreview.maximum_loss;
     out.add(loss==null?'Maximum loss unavailable. Refresh executable quotes.':'Loss per lot INR '+Math.ceil(loss/c.lots).toLocaleString('en-IN')+' exceeds INR '+(c.max_loss_per_lot??10000).toLocaleString('en-IN')+'. Try narrower hedges and regenerate.');continue;
   }
   if(r==='Current portfolio risk requires verification'&&raw.some(x=>x.startsWith('Portfolio risk:')))continue;
   out.add(r);
 }
 if(stale.size)out.add('Refresh Kite quotes ('+(currentPreview.entry_quote_seconds||15)+' seconds maximum age) for '+[...stale].join(', '));
 return [...out];
}
function showPreSubmitChecks(){const box=$('pre-submit-checks');box.replaceChildren();const reasons=reviewMessages();const title=document.createElement('strong');title.textContent=reasons.length?'Not ready: '+reasons.length+(reasons.length===1?' check needs attention':' checks need attention'):'Preview checks passed. Final server checks still apply.';box.append(title);if(currentPreview?.trend_advisory){const note=document.createElement('p');note.textContent='Trend evidence expired. Entry can proceed without directional confirmation.';box.append(note);}if(reasons.length){const list=document.createElement('ul');for(const reason of reasons){const li=document.createElement('li');li.textContent=reason;list.append(li);}box.append(list);}}
function confirmationIssue(){
 return $('order-ack').checked?'':'Confirm the pricing policy, loss and manual exits.';
}
function readyToSubmit(){
 if(!reviewValid()||!currentPreview.submit_until)return expiredReview(mandatoryReasons().length?'Entry blocked by the checks above.':'Price window expired.');
 const seconds=Math.ceil((grantDeadline-performance.now())/1000);
 const blocked=mandatoryReasons().length>0;
 $('submit-basket').disabled=blocked||!!confirmationIssue()||submitting;
 $('submit-basket').textContent='Submit · '+seconds+'s';
 $('order-status').textContent=blocked?'Resolve the highlighted checks.':confirmationIssue()||'Review refreshed limits and submit before expiry.';
}
async function reviewTick(epoch){
 if(!activeReview(epoch)||priceRefreshBusy)return;
 const remaining=Math.max(0,Math.ceil((10000-(performance.now()-reviewStarted))/1000));
 $('order-status').textContent=(cmpTerms()?'Placing LIVE at CMP in ':'Checking prices in ')+remaining+'s · No orders sent';
 if(remaining)return;
 stopTimer();
 if(cmpTerms()){
  if(document.hidden||!reviewValid())return expiredReview('Countdown ended outside the active review.');
  $('cancel-review').hidden=true;$('stop-entry').hidden=false;
  $('order-status').textContent='Submitting at CMP. Waiting for Kite confirmation.';
  await submitReviewed(true);
  return;
 }
 priceRefreshBusy=true;
 $('order-status').textContent='Checking latest Kite prices, margin and risk…';
 try{
  const old=currentPreview;
  const d=await api('review-prices',{preview_id:old.preview_id});
  if(!activeReview(epoch))return;
  if(d.preview_id!==old.preview_id||!d.submit_until||!d.prices_refreshed_at)throw Error('Invalid review response.');
  const windowMs=Date.parse(d.submit_until)-Date.parse(d.prices_refreshed_at);
  if(!(windowMs>0&&windowMs<=30000))throw Error('Invalid price window.');
  // Server enforces its own deadline. A local monotonic clock avoids browser clock skew.
  grantDeadline=performance.now()+windowMs;
  const changed=d.cmp_terms?.max_loss!==old.cmp_terms?.max_loss||d.maximum_loss!==old.maximum_loss||d.legs.some((leg,i)=>['symbol','side','quantity','limit'].some(k=>leg[k]!==old.legs[i]?.[k]));
  if(changed)$('order-ack').checked=false;
  if((d.strategy_override_reasons||[]).some(reason=>!(old.strategy_override_reasons||[]).includes(reason)))$('strategy-override').checked=false;
  currentPreview=d;showDirection(d);renderOrder();
  $('cancel-review').hidden=true;$('refresh-order').disabled=false;
  $('order-ack').disabled=false;$('strategy-override').disabled=false;
  $('order-basis').textContent=changed?'Prices or risk changed. Review the new values and confirm again.':'Latest LIMIT prices verified.';
  timer=setInterval(readyToSubmit,250);readyToSubmit();
 }catch(e){if(activeReview(epoch))expiredReview(e.message)}
 finally{if(epoch===reviewEpoch)priceRefreshBusy=false}
}
$('test-rejection').onchange=()=>{resetReview();if($('order-dialog').open)$('order-dialog').close();};
function cmpTerms(){return $('test-rejection').checked?null:currentPreview?.cmp_terms;}
function renderOrder(){if(!currentPreview)return;
const terms=cmpTerms();
$('countdown').textContent=terms?'Place LIVE at CMP after 10 seconds':'Start 10-second countdown';
$('entry-policy').textContent=terms?'CMP on unsent legs only. BUY at current asks, SELL at current bids for your quantity. Up to 1% adverse movement per leg. Approved maximum expiry loss ₹'+terms.max_loss.toLocaleString('en-IN',{maximumFractionDigits:2})+'. Strikes stay fixed.':'Reviewed strikes and prices stay fixed.';
$('override-choice').hidden=!(currentPreview.strategy_override_reasons||[]).length||$('test-rejection').checked;
if($('override-choice').hidden)$('strategy-override').checked=false;
$('order-title').textContent=$('test-rejection').checked?'SIMULATED rejection test — no broker orders':'Review NIFTY basket · '+currentPreview.config.execution_mode;$('order-legs').replaceChildren();for(const leg of currentPreview.legs){const tr=document.createElement('tr');for(const key of ['side','symbol','quantity','ltp','limit']){const td=document.createElement('td');td.textContent=['limit','ltp'].includes(key)&&leg[key]!=null?Number(leg[key]).toFixed(2):display(leg[key])??'UNKNOWN';tr.append(td);}$('order-legs').append(tr);}$('order-risk').replaceChildren();for(const [label,value,pct] of [['Maximum profit (after estimated costs)',currentPreview.maximum_profit,false],['Maximum theoretical loss',currentPreview.maximum_loss,false],['Available margin · Kite',currentPreview.available_margin,false],['Allowed margin · 50%',currentPreview.margin_limit,false],['Required basket margin',currentPreview.margin,false],['Available funds · Kite',currentPreview.available_funds,false],['POP · expiry model',currentPreview.pop_pct,true]]){const box=document.createElement('div');box.className='metric';const name=document.createElement('small'),amount=document.createElement('strong');name.textContent=label;amount.textContent=value==null?'UNKNOWN':(pct?'':'₹')+Number(value).toLocaleString('en-IN',{maximumFractionDigits:2})+(pct?'%':'');box.append(name,amount);$('order-risk').append(box);}$('order-basis').textContent=currentPreview.valuation_status+' · '+'See Model & validation details.';$('order-status').textContent='Review the basket, acknowledge the risk and start the countdown.';if(!$('order-dialog').open)$('order-dialog').showModal();showPreSubmitChecks();}
$('place-basket').onclick=async()=>{if(executionId){$('order-dialog').showModal();await pollExecution();return;}if(busy||submitting)return;
 resetReview();
 if(currentPreview&&!currentPreview.submit_until&&reviewValid()){renderOrder();return}
 $('order-dialog').showModal();await $('refresh-order').onclick();};
$('refresh-order').onclick=async()=>{if(submitting||busy||statusBusy||priceRefreshBusy)return;if(executionId){consoleEvent('Existing execution: refreshing broker status only. No new basket created.');await pollExecution();return;}const cfg=currentPreview?.config||config();resetReview();const epoch=reviewEpoch;currentPreview=null;$('countdown').disabled=true;$('refresh-order').disabled=true;$('place-basket').disabled=true;busy=true;$('order-status').textContent='Refreshing quotes, contracts, margin and risk…';try{const d=await api('preview',{config:cfg});if(!activeReview(epoch))return;currentPreview=d;showDirection(d);$('order-ack').checked=false;$('strategy-override').checked=false;$('place-basket').disabled=false;renderOrder();consoleEvent('Preview loaded. Complete confirmation and start countdown; prices refresh after countdown, then Submit is available for 30 seconds.');}catch(e){$('order-status').textContent=e.message;consoleEvent('Refresh failed: '+e.message);}finally{busy=false;$('refresh-order').disabled=false;}};
$('countdown').onclick=async()=>{
 if(!currentPreview||currentPreview.submit_until||executionId||busy||reviewStarted||priceRefreshBusy)return;
 if(confirmationIssue()){$('order-status').textContent=confirmationIssue();return}
 if(cmpTerms()&&mandatoryReasons().length){showPreSubmitChecks();$('order-status').textContent='Resolve the highlighted checks first.';return}
 const epoch=++reviewEpoch;
 priceRefreshBusy=true;$('countdown').hidden=true;$('cancel-review').hidden=false;
 $('refresh-order').disabled=true;$('order-ack').disabled=true;$('strategy-override').disabled=true;
 $('order-status').textContent='Starting server countdown…';
 try{
  const started=await api('review-start',{preview_id:currentPreview.preview_id,place_after_countdown:!!cmpTerms(),cmp_max_loss:cmpTerms()?.max_loss});
  if(!activeReview(epoch))return;
  if(started.started!==true){
   priceRefreshBusy=false;resetReview();$('countdown').hidden=true;
   $('order-status').textContent=started.conflict?.message||'Countdown did not start.';
   $('order-phase').textContent='No order submitted.';
   showReservation(started.conflict);
   return;
  }
  currentPreview.expires_at=started.expires_at;reviewStarted=performance.now();priceRefreshBusy=false;
  timer=setInterval(()=>reviewTick(epoch),200);reviewTick(epoch);
 }catch(e){if(activeReview(epoch)){priceRefreshBusy=false;expiredReview(e.message)}}
};
$('cancel-review').onclick=()=>{$('order-dialog').close()};
for(const id of ['order-ack','strategy-override'])$(id).onchange=()=>{
 showPreSubmitChecks();
 if(currentPreview?.submit_until&&grantDeadline)readyToSubmit();
 else $('order-status').textContent=confirmationIssue()||'Start the countdown to recheck prices.';
};
$('close-order').onclick=()=>$('order-dialog').close();$('order-dialog').addEventListener('close',()=>{if(stoppedIds.has(executionId))detachEntry(executionId);resetReview()});
$('submit-basket').onclick=()=>submitReviewed(false);
async function submitReviewed(direct){if(confirmationIssue()){$('order-status').textContent=confirmationIssue();return;}if(mandatoryReasons().length){showPreSubmitChecks();return;}if((!$('test-rejection').checked&&currentPreview?.capital_check?.allowed!==true)||submitting||!reviewStarted||performance.now()-reviewStarted<10000||!reviewValid()||(!direct&&!currentPreview.submit_until)||!$('order-ack').checked)return;submitting=true;$('stop-entry').hidden=$('test-rejection').checked;consoleEvent('Confirmed basket submitted for server validation; BUY hedges first.');$('submit-basket').disabled=true;if(timer)clearInterval(timer);timer=null;try{const result=await api($('test-rejection').checked?'test-rejection':'place',{preview_id:currentPreview.preview_id,strategy_override:$('strategy-override').checked,override_ack:$('strategy-override').checked,confirmation:true,execution_mode:currentPreview.config.execution_mode,live_ack:$('order-ack').checked,manual_exit_ack:$('order-ack').checked,cmp_entry:!!cmpTerms(),cmp_max_loss:cmpTerms()?.max_loss,idempotency_key:currentPreview.preview_id});consoleEvent(result.note||result.progress_message||result.state||'Response received');if(result.state==='CLOSED'){$('order-status').textContent=result.note||'Entry closed.';$('stop-entry').hidden=true;$('refresh-order').disabled=false;return;}
if(result.execution_id){executionId=result.execution_id;addExit(executionId);sessionStorage.setItem('nifty3-entry',JSON.stringify({id:executionId,csrf:state.csrf}));pollExecution();statusTimer=setInterval(pollExecution,10000);}else $('order-status').textContent=result.note||result.status||'No execution confirmation received.';}catch(e){consoleEvent(e.message);$('order-status').textContent=e.message;}finally{submitting=false;reviewStarted=0;grantDeadline=0;$('countdown').disabled=true;if(!executionId){$('refresh-order').disabled=false;$('stop-entry').hidden=true;$('order-ack').disabled=false;$('strategy-override').disabled=false;}}};
$('continue-execution').onclick=async()=>{if(!executionId||statusBusy)return;statusBusy=true;$('continue-execution').disabled=true;try{const d=await api('execution-continue',{execution_id:executionId,confirmation:true});$('order-phase').textContent=d.progress_message||d.state;$('continue-execution').hidden=!d.can_continue||!(d.hedges_filled||d.can_resume_hedges);}catch(e){$('order-status').textContent=e.message+' No automatic retry was made.';}finally{statusBusy=false;$('continue-execution').disabled=false;pollExecution();}};
async function pollExecution(){if(!executionId||statusBusy)return;statusBusy=true;try{const id=executionId,d=await api('execution-status',{execution_id:id});
 if(id!==executionId)return;
 if(d.state==='REVIEW'||d.state==='CLOSED'){
  clearInterval(statusTimer);statusTimer=null;
  $('continue-execution').hidden=true;$('stop-entry').hidden=d.state==='CLOSED';
  $('order-status').textContent=d.note||'Basket closed.';
  $('order-phase').textContent=d.state==='REVIEW'?'Entry blocked before Kite submission.':'Basket closed.';
  showReservation(d.conflict);
  if(d.state==='CLOSED')detachEntry(id);
  return;
 }
 if(d.entry_stopped)stoppedIds.add(id);
 $('stop-entry').hidden=stoppedIds.has(id)||d.all_filled||d.phase==='EXIT';
 if(stoppedIds.has(id)){d.can_continue=false;if(!$('order-dialog').open){detachEntry(id);return;}}
 consoleEvent(d.state+' · '+d.legs.map(l=>l.side+' '+l.contract+' '+l.status+' '+l.filled+'/'+l.quantity+' · order '+(l.order_id||(l.status==='SUBMISSION_UNKNOWN'?'receipt unknown':'no order ID'))).join(' | '));$('order-legs').replaceChildren();for(const leg of d.legs){const tr=document.createElement('tr');for(const value of [leg.side,leg.contract,leg.filled+' / '+leg.quantity,leg.average??'UNKNOWN',leg.status+' · '+(leg.order_id||(leg.status==='SUBMISSION_UNKNOWN'?'receipt unknown':'no order ID'))]){const td=document.createElement('td');td.textContent=display(value);tr.append(td);}$('order-legs').append(tr);}$('order-phase').textContent=d.progress_message||d.state;$('continue-execution').hidden=!d.can_continue||!(d.hedges_filled||d.can_resume_hedges);$('order-status').textContent=d.state+' · '+(d.note||'Broker orders and fills checked')+(d.all_filled?' · All legs verified filled.':' · Checking again in 10 seconds.');$('close-order').textContent=d.all_filled?'Done — all legs filled':'Hide status (orders remain active)';if(d.all_filled){clearInterval(statusTimer);statusTimer=null;sessionStorage.removeItem('nifty3-entry');}else if(d.can_continue&&(d.can_resume_hedges||(d.hedges_filled&&d.legs.some(l=>l.side==='SELL'&&l.status==='NOT_SUBMITTED')))){const advanced=await api('execution-continue',{execution_id:executionId,confirmation:true});$('order-phase').textContent=advanced.progress_message||advanced.state;}}catch(e){$('order-status').textContent='Status unavailable: '+e.message+' No order retry was made.';}finally{statusBusy=false;}}
function showDeltaSearch(d){$('delta-candidates').replaceChildren();$('delta-search-status').textContent=d?('PAPER delta/wing search · '+(d.selected?'Selected first risk-verified candidate':'NO TRADE')+' · '+(d.reasons||[]).join('; ')+' · '+(d.ranking_basis||'')):'VOLATILITY_ADAPTIVE uses verified delta bands and dynamic listed hedge widths; PAPER only.';if(!d)return;const table=document.createElement('table');const rows=[['Candidate','Width','Contracts','Net credit ₹','Max loss ₹','Margin ₹','PE / CE delta %'],...(d.top_candidates||[]).map((c,i)=>[i+1,whole(c.width),c.legs.map(l=>l.side+' '+l.symbol).join(' / '),whole(c.net_credit),whole(c.maximum_loss),whole(c.margin),whole(100*c.short_deltas.PE)+' / '+whole(100*c.short_deltas.CE)])];for(const row of rows){const tr=document.createElement('tr');for(const v of row){const td=document.createElement('td');td.textContent=v;tr.append(td);}table.append(tr);}$('delta-candidates').append(table);}
function showDirection(d){
 const g=d?.directional_guidance;
 const kind=g?.strategy==='BULL_PUT_SPREAD'?'PE':g?.strategy==='BEAR_CALL_SPREAD'?'CE':'';
 for(const id of ['direction-pair','review-direction-pair']){
   const button=$(id);
   button.hidden=!kind||d.config.strategy===g.strategy||!!executionId;
   button.textContent='Review '+kind+' SELL + protective BUY only'+(d?.config?.strike_selection==='VOLATILITY_ADAPTIVE'?' (trend-adjusted)':'');
   button.onclick=async()=>{
     if(!kind||busy||submitting||executionId||priceRefreshBusy||currentPreview!==d)return;
     $('strategy').value=g.strategy;
     if($('strike_selection').value==='VOLATILITY_ADAPTIVE')$('strike_selection').value='TREND_ADJUSTED';
     configVisibility();
     await run('preview');
     if(!currentPreview||currentPreview.config.strategy!==g.strategy)return;
     resetReview();
     renderOrder();
     consoleEvent('New '+kind+' pair preview. Review both legs, credit and loss before countdown.');
   };
 }
$('nifty2-direction').textContent=g?('NIFTY2 '+g.regime+' · PE sell: '+g.pe_status+' · CE sell: '+g.ce_status+' · Suggested strategy: '+g.strategy+' · '+g.reason):'Direction unavailable — refresh preview.';}
function showDynamic(d){$('dynamic-comparison').replaceChildren();$('dynamic-decision').textContent=d?d.decision+' · '+d.regime+' · '+d.selection_mode+' · Credit efficiency '+whole(d.credit_efficiency_pct)+'% · '+d.reasons.join('; '):'Generate a basket to compare configurations. Adaptive mode is PAPER-only.';if(!d)return;const table=document.createElement('table');const rows=[['Measure','Original','Adjusted'],['Contracts',(d.original_strikes||[]).map(x=>x.join(' ')).join(' / '),(d.adjusted_strikes||[]).map(x=>x.join(' ')).join(' / ')],...['net_credit','maximum_profit','maximum_loss','margin'].map(k=>[k.replaceAll('_',' '),whole(d.original?.[k]),whole(d.adjusted?.[k])]),['Expected move','—',whole(d.expected_move)]];for(const row of rows){const tr=document.createElement('tr');for(const value of row){const td=document.createElement('td');td.textContent=value;tr.append(td);}table.append(tr);}$('dynamic-comparison').append(table);}
function indicatorValue(p,a){
if(!a)return whole(p.value);
if(p.name==='Expiry IV / volatility acceleration'){const v=a.expiry_iv;if(!v)return 'Unavailable — see data diagnostics';return 'ATM IV '+whole(v.atm_iv)+'% · 5m Î” '+whole(v.change_5m)+' pp · 15m Î” '+whole(v.change_15m)+' pp · 60m Î” '+whole(v.change_60m)+' pp · Forward '+whole(v.forward?.price)+' · '+v.quality+' · '+v.asof;}
if(p.name==='Futures VWAP / opening range'){const v=a.futures;if(!v)return 'Unavailable — see data diagnostics';return v.symbol+' · VWAP '+whole(v.vwap)+' · LTP '+whole(v.ltp)+' · Range '+whole(v.opening_low)+'–'+whole(v.opening_high)+' · '+v.regime+' · '+v.quality+' · '+v.asof;}
if(p.name==='Combined Greeks'){const v=a.greeks;if(!v)return 'Incomplete — every leg needs verified IV';return 'Forward Î” '+whole(v.forward_delta)+' · Î“ '+whole(v.gamma)+' · Î˜/day ₹'+whole(v.theta_per_day)+' · Vega/pp ₹'+whole(v.vega_per_pp)+' · Worst scenario ₹'+whole(v.worst_loss);}
return whole(p.value);
}
function showReadiness(r){$('readiness-rows').replaceChildren();$('readiness-vetoes').replaceChildren();$('readiness-ai').textContent='';$('readiness-header-score').textContent=r?whole(r.observed_points)+'/100 observed'+(r.readiness_score==null?' · INCOMPLETE':''):'— awaiting data';$('readiness-score').textContent=r?whole(r.observed_points)+'/100 observed'+(r.readiness_score==null?' · INCOMPLETE':''):'UNKNOWN';$('readiness-decision').textContent=r?.decision_label||'Decision: awaiting evidence';$('readiness-best').textContent=r?(r.decision_summary+' '+r.best_case_summary):'';$('readiness-coverage').textContent=(r?.evidence_coverage_pct||0)+'%';$('readiness-regime').textContent=r?.market_regime||'UNKNOWN';$('readiness-feasibility').textContent=r?.feasibility?.status||'UNVERIFIED';if(!r){$('readiness-summary').textContent='Generate or refresh indicators for the selected basket.';$('readiness-extra').textContent='';return;}$('readiness-summary').textContent=r.data_quality+' · Candle '+(r.data_asof||'unavailable')+' · Calculated '+r.asof+' · '+r.strategy_recommendation+' · Not execution approval. Observed points '+whole(r.observed_points)+'/100; incomplete evidence is not a valid score.';for(const p of r.score_breakdown){const tr=document.createElement('tr');for(const v of [p.name,indicatorValue(p,r.analytics),p.threshold,p.status,p.points==null?'UNKNOWN':whole(p.points)+'/'+whole(p.max_points)]){const td=document.createElement('td');td.textContent=v;tr.append(td);}$('readiness-rows').append(tr);}for(const reason of [...r.market_vetoes,...r.execution_vetoes,...r.data_issues,...(r.analytics?.diagnostics||[])]){const li=document.createElement('li');li.textContent=reason;$('readiness-vetoes').append(li);}$('readiness-extra').textContent='BB width '+whole(r.indicators.bollinger_width)+'% · BB percentile '+whole(r.indicators.bollinger_percentile)+' · Target capture '+(r.feasibility.target_capture_pct==null?'UNKNOWN':whole(r.feasibility.target_capture_pct)+'%')+' · Thresholds are research hypotheses, not proven trading probabilities.';}
$('refresh-readiness').onclick=()=>run('preview');$('gpt-readiness').onclick=()=>{$('readiness-ai').textContent='GPT readiness interpretation is not integrated yet. Local indicators and vetoes remain available; no order was submitted.';};
$('details').onclick=()=>$('risk-dialog').showModal();$('close-details').onclick=()=>$('risk-dialog').close();$('live-info').onclick=()=>$('live-dialog').showModal();$('close-live').onclick=()=>$('live-dialog').close();
$('refresh-performance').onclick=async()=>{const button=$('refresh-performance');button.disabled=true;try{const r=await api('performance');$('performance-source').textContent=r.account_mode+' · '+r.status+' · '+r.submitted_records+' registered records';$('performance-metrics').replaceChildren();for(const [label,key] of [['Closed trades','total_trades'],['Net P&L ₹','net_pnl'],['Expectancy / trade ₹','net_expectancy'],['Win rate %','win_rate_pct'],['Average net win ₹','average_net_win'],['Average net loss ₹','average_net_loss'],['Net profit factor','profit_factor'],['Closed-trade drawdown ₹','maximum_drawdown_inr'],['Charges ₹','charges'],['Consecutive losses','maximum_consecutive_losses']]){const box=document.createElement('div');box.className='metric';const small=document.createElement('small'),value=document.createElement('strong');small.textContent=label;value.textContent=whole(r.summary[key]);box.append(small,value);$('performance-metrics').append(box);}$('performance-baseline').textContent='Illustrative legacy target ₹'+whole(r.baseline.target)+' / stop ₹'+whole(r.baseline.stop)+': break-even win rate '+whole(r.baseline.breakeven_before_costs_pct)+'% before costs; '+whole(r.baseline.breakeven_after_costs_pct)+'% with ₹'+whole(r.baseline.illustrative_cost)+' costs. Not measured returns.';$('performance-limits').textContent=r.limitations.join(' ')+' Excluded: '+Object.entries(r.excluded).map(([k,v])=>k+': '+v).join(', ');$('performance-segments').replaceChildren();const table=document.createElement('table');for(const values of [['Segment','Group','Trades','Net P&L ₹','Expectancy ₹'],...Object.entries(r.segments).flatMap(([category,groups])=>Object.entries(groups).map(([group,x])=>[category,group,whole(x.total_trades),whole(x.net_pnl),whole(x.net_expectancy)]))]){const tr=document.createElement('tr');for(const v of values){const td=document.createElement('td');td.textContent=v;tr.append(td);}table.append(tr);}$('performance-segments').append(table);}catch(e){$('performance-source').textContent='Diagnostics unavailable: '+e.message;}finally{button.disabled=stoppedIds.has(id);}};
for(const a of ['save','generate','preview','refresh','disable'])$(a).onclick=()=>run(a);for(const k of fields)$(k).onchange=()=>{configVisibility();invalidate();};load().then(()=>{const saved=JSON.parse(sessionStorage.getItem('nifty3-entry')||'null');if(saved?.csrf===state.csrf&&state.active?.some(e=>e.execution_id===saved.id&&!e.stopped)){executionId=saved.id;$('order-dialog').showModal();$('countdown').disabled=true;pollExecution();statusTimer=setInterval(pollExecution,10000);}}).catch(e=>$('error').textContent=e.message);
})();</script></body></html>''').replace('</style>',PROBABILITY_CSS+'</style>',1).replace('<section id="readiness-card">',PROBABILITY_HTML+'<section id="readiness-card">',1).replace('function showReadiness(r){',PROBABILITY_SCRIPT+'function showReadiness(r){showProbability(r?.probability);',1).encode('utf-8')
