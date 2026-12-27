// Separate test panel. Never invoke the trading ticket, monitor, or LIVE routes.
let rehearsal=null,dryTimer=null,dryBusy=false,hiddenLogs=0;
function setupTestButton(c){
 const b=document.createElement('button');
 b.id='runDry';b.textContent='RUN TEST SETUP';b.className='light';
 el('testKite').after(b);
 b.onclick=()=>{
  let box=el('dryPanel');
  if(!box){
   box=document.createElement('section');box.id='dryPanel';
   box.innerHTML='<h2>TEST SETUP — NO LIVE ORDERS</h2><p>Read Kite data and rehearse hedge-first LIMIT orders. Test results never authorize LIVE trading.</p>'+
    '<div class="row"><label>Scenario<select id="dryScenario"><option value="immediate">Immediate fills</option><option value="pending">Pending BUY orders</option><option value="partial">Partial BUY and SELL fills</option><option value="credit-block">Negative test · credit block</option><option value="risk-block">Negative test · risk block</option></select></label>'+
    '<label>Pending prices<select id="drySource"><option value="quotes">Latest Kite LTP</option><option value="tick">Simulate one tick</option></select></label><button id="dryBegin">Start selected scenario</button></div><p id="dryAlert" role="status"></p><div id="dryReport"></div><div class="row" id="dryActions"></div>'+
    '<h3>TEST SETUP — EXECUTION LOGS</h3><div class="row"><button id="dryCopy" class="light">Copy logs</button><button id="dryDownload" class="light">Download JSON</button><button class="light" id="dryClear">Clear current display</button></div><div id="dryLogs"></div>';
   el('deskBoard').after(box);
   const json=()=>JSON.stringify(rehearsal,null,2);
   el('dryCopy').onclick=async()=>{
    try{await navigator.clipboard.writeText(json());el('dryAlert').textContent='Test report copied.';}
    catch{el('dryAlert').textContent='Clipboard unavailable. Download JSON instead.';}
   };
   el('dryDownload').onclick=()=>{
    if(!rehearsal)return;
    const link=document.createElement('a');
    link.href=URL.createObjectURL(new Blob([json()],{type:'application/json'}));
    link.download=rehearsal.test_run_id+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
   };
   el('dryClear').onclick=()=>{hiddenLogs=rehearsal?.logs.length||0;el('dryLogs').replaceChildren();};
   el('dryBegin').onclick=()=>startRehearsal(current);
  }
  box.scrollIntoView({block:'start'});
  if(!rehearsal||['TEST_CLOSED','CANCELLED','FAILED'].includes(rehearsal.state))startRehearsal(c);
 };
}
function startRehearsal(c){
 if(!c||current!==c||c.policy.serial){el('dryAlert').textContent='Select a standard basket first.';return;}
 runDry('start',{expiry:c.expiry,symbols:c.symbols,policy:c.policy,scenario:val('dryScenario'),price_source:val('drySource')});
}
async function runDry(operation,data={}){
 if(dryBusy)return;
 dryBusy=true;clearInterval(dryTimer);
 el('dryBegin').disabled=true;
 el('dryActions').replaceChildren();
 el('dryAlert').textContent='Running isolated test step…';
 try{
  const params=operation==='start'?data:{test_run_id:rehearsal.test_run_id,version:rehearsal.version};
  rehearsal=await api('dry-run',{...params,operation});
  if(operation==='start')hiddenLogs=0;
  el('dryAlert').textContent='';
  drawDry();
 }catch(e){
  el('dryAlert').textContent='Test request interrupted. Refresh the test run before continuing.';
  if(rehearsal)dryAction('status','Refresh test run');
 }finally{
  dryBusy=false;
  el('dryBegin').disabled=['COUNTDOWN','PENDING','PROPOSAL','ACTIVE','STOPPED'].includes(rehearsal?.state);
  el('drySource').disabled=el('dryScenario').disabled=el('dryBegin').disabled;
 }
}
function dryAction(op,label){
 const b=document.createElement('button');b.textContent=label;b.dataset.dry=op;
 b.onclick=()=>runDry(op);el('dryActions').append(b);
}
function drawDry(){
 const r=rehearsal,state=r.state;
 const closed=state==='TEST_CLOSED';
 el('dryReport').innerHTML='<strong>'+esc(state)+' · '+esc(r.scenario)+' · '+esc(r.source||'Data unavailable')+'</strong> · '+esc(r.test_run_id)+
  '<p class="bad">'+(r.blocks.length?'ENTRY WOULD BE BLOCKED · '+esc(r.blocks.join(' · ')):'')+'</p>'+
  (r.income?'<p>'+esc(r.income.mode)+' INCOME · score '+n(r.income.score)+' · joint no-touch '+pct(r.income.joint)+' · PE '+pct(r.income.pe_otm)+' · CE '+pct(r.income.ce_otm)+' · floor '+cash(r.income.floor)+'</p>':'')+
  (r.checks?quickGates({quick:r}):'')+
  metrics({'Spot':n(r.spot),'Available funds':cash(r.funds),'Peak margin':cash(r.margin),'Projected net':cash(r.net),'Max loss':cash(r.loss),'Estimated costs':cash(r.costs)})+
  (r.mtm!=null?'<p><strong>SIMULATED — NOT REALIZED · '+(closed?'Final P&L ':'MTM ')+cash(r.mtm)+'</strong> · '+esc(r.mark_source)+'</p>':'')+
  (r.positions.length?table(['Test contract','Filled net quantity'],r.positions.map(p=>[esc(p.tradingsymbol),p.quantity])):'')+
  (state==='PROPOSAL'?'<h3>TEST — MODIFY PENDING ORDERS</h3><p>'+(r.price_source==='tick'?'Deterministic one-tick LTP shift.':r.proposal.length?'Kite quotes.':'Fresh LTP unavailable.')+' Confirm or keep to simulate remaining fills.</p>'+
   table(['Contract','Side','Pending','Old LIMIT','Test LTP','New LIMIT','Net change','Risk change'],r.proposal.map(p=>[esc(p.symbol),esc(p.side),p.remaining,cash(p.old),cash(p.ltp),cash(p.price),cash(p.credit),cash(p.risk)])):'')+
  '<details '+(closed||state==='FAILED'?'open':'')+'><summary>Test execution summary</summary>'+metrics(r.summary)+'</details>'+
  '<p><strong>'+(closed?(r.activated?'TEST SETUP COMPLETED · ':'INCOMPLETE TEST CLOSED · '):'')+'REAL KITE ORDERS SUBMITTED: 0 · NO LIVE ORDERS SENT</strong></p>';
 if(state==='READY')dryAction('countdown','Start 10-second test countdown');
 if(state==='BLOCKED')dryAction('continue-blocked','CONTINUE SIMULATION OF BLOCKED BASKET');
 if(['READY','BLOCKED','COUNTDOWN'].includes(state))dryAction('cancel','Cancel test');
 if(state==='PROPOSAL'){
  if(r.proposal.some(p=>p.old!==p.price))dryAction('confirm','CONFIRM ALL TEST MODIFICATIONS');
  dryAction('keep','KEEP TEST PRICES');
 }
 if(state==='ACTIVE')dryAction('mtm','Refresh simulated MTM');
 if(['PENDING','ACTIVE','STOPPED','PROPOSAL'].includes(state))dryAction('close','TEST CLOSE ENTIRE BASKET');
 if(state==='COUNTDOWN'||state==='PENDING'||state==='PROPOSAL'&&r.price_source==='quotes'){
  const end=performance.now()+10000;
  const tick=()=>{
   const left=Math.max(0,Math.ceil((end-performance.now())/1000));
   el('dryAlert').textContent=(state==='COUNTDOWN'?'Simulated entry in ':'Combined test price review in ')+left+'s';
   if(!left)runDry(state==='COUNTDOWN'?'submit':'proposal');
  };
  dryTimer=setInterval(tick,200);tick();
 }
 el('dryLogs').innerHTML=table(['Time','Step','Contract','Action','Qty','LIMIT','Result','Details'],r.logs.slice(hiddenLogs).map(e=>{
  const p=e.payload||{};
  return [esc(stamp(e.time)),esc(e.step),esc(p.tradingsymbol||e.details.symbol),esc(p.transaction_type),n(p.quantity),cash(p.price),
    '<strong>'+esc(e.result)+'</strong>','<details><summary>Details</summary><pre>'+esc(JSON.stringify(e,null,2))+'</pre></details>'];
 }));
}

