function quickGates(c){
 const q=c.quick;
 const labels={otm:'OTM DISTANCE',profit:'MINIMUM NET PROFIT',margin:'MARGIN AVAILABLE',loss:'MAXIMUM LOSS'};
 return '<div class="quickGates">'+Object.entries(labels).map(([key,label])=>{
  const result=q?.checks[key]||'UNAVAILABLE';
  return '<div>'+label+'<br><strong class="'+(result==='PASS'?'good':result==='FAIL'?'bad':'')+'">'+result+'</strong></div>';
 }).join('')+'</div>';
}
function quickTerms(c){
 const q=c.quick;
 if(!q)return '';
 return quickGates(c)+'<p>'+Object.entries(q.ranges).map(([s,r])=>s+' '+pct(r.actual)+' ('+r.minimum+'–'+r.maximum+'%)').join(' · ')+
 '</p><p>BUY at option LTP · SELL at LTP +1%, rounded up. LIMIT orders may remain open.</p>'+
 metrics({'Projected net':cash(c.profit),'Configured minimum':cash(q.configured_floor),'Net floor':cash(q.floor),'Max deterioration':cash(q.deterioration),'Max loss':cash(c.loss),'Peak funding':cash(q.peak),'Protective premium':cash(q.premium)})+
 '<small>Entry '+q.entry_seconds+'s · Hedge-only '+q.hedge_seconds+'s from consent. Timeouts do not cancel orders.</small>';
}
function quickPanel(c){
 if(plusDesk||c.policy.serial)return;
 const root=el('bestBasket'),button=el('placeBasket');
 const safety=document.createElement('details');
 safety.open=!!market.research;
 safety.innerHTML='<summary>Execution Safety</summary><p>'+esc(c.blocks.join(' · ')||'Review required')+'</p>';
 root.querySelector('.scroll')?.remove();
 if(c.quick)safety.innerHTML+=metrics({'Usable balance':cash(market.funds),'Cash for premiums':cash(c.quick.cash),'Collateral':cash(market.collateral),'Utilised debits':cash(market.debits),'Stage cap':cash(Math.min(c.stage_cap,c.quick.partial_cap))});
 safety.append(...root.childNodes);
 button.remove();
 root.innerHTML='<strong>QUICK BASKET EXECUTION</strong><p>'+esc([document.querySelector('main').dataset.profile,mode(),c.strategy_type,c.expiry,c.lots+' lot(s)'].join(' · '))+'</p>'+
 (c.quick?quickTerms(c):quickGates(c))+
 '<p class="'+(c.quick&&c.eligible?'good':'bad')+'">'+(market.research?'RESEARCH ONLY':c.quick&&c.eligible?'READY FOR REVIEW':c.quick?'BLOCKED':'Refresh strict LIMIT checks')+'</p>'+
 table(['Side','Contract','Qty',market.research?'LTP / depth':'LIMIT'],c.legs.map(l=>[esc(l.transaction_type),esc(l.tradingsymbol)+' · '+n(l.strike)+' '+esc(l.option_type),l.quantity,c.quick||market.research?cash(l.price):'—']))+
 '<button class="light" id="testKite">TEST KITE CONNECTIVITY</button><p role="status" id="testResult"></p>';
 root.append(button,safety);
 if(c.income)root.insertAdjacentHTML('afterbegin',incomeLabel(c));
 setupTestButton(c);
 if(!c.quick&&!market.research){
  const refresh=document.createElement('button');
  refresh.textContent='Check strict LIMIT prices';
  refresh.onclick=()=>load('preview',{policy:c.policy,expiry:c.expiry,symbols:c.symbols,quick:true});
  button.before(refresh);
  // Verify only the selected result. Do not rerank the scan or alter other cards.
  const seq=revision;
  refresh.disabled=true;
  api('preview',{policy:c.policy,expiry:c.expiry,symbols:c.symbols,quick:true}).then(r=>{
   if(seq!==revision||current!==c||!r.selected?.quick||r.selected.id!==c.id)return;
   market=r.market;
   show(r.selected,'Selected basket');updateReview();chart();
  }).catch(()=>{if(seq===revision&&current===c)refresh.textContent='Retry strict LIMIT checks';})
    .finally(()=>{refresh.disabled=false;});
 }
 el('testKite').onclick=async e=>{
  const b=e.currentTarget,out=el('testResult');
  b.disabled=true;
  try{
   const r=await api('connectivity',{symbols:c.symbols,lots:c.lots,expiry:c.expiry});
   out.textContent=Object.entries(r.checks).map(([k,v])=>({auth:'KITE AUTH',contracts:'CONTRACTS',quotes:'QUOTES',margin:'MARGIN PREVIEW'}[k])+' '+(v?'PASS':'FAIL')).join(' · ')+' · ZERO LIVE ORDERS SUBMITTED';
  }catch{out.textContent='Connectivity unavailable. No orders submitted.';}
  finally{b.disabled=false;}
 };
}

function startQuickClock(c){
 const button=el('confirm'),id=ticket;
 const ready=()=>el('ack').checked&&(!c.live_test_day||el('realTestAck')?.checked);
 const start=document.createElement('button');
 start.id='startQuick';start.textContent='START 10-SECOND COUNTDOWN';start.disabled=true;
 button.before(start);button.hidden=true;
 el('ticket').onchange=()=>{start.disabled=!ready();};
 start.onclick=async()=>{
  if(!ready()||ticket!==id)return;
  start.disabled=true;el('ticket').onchange=null;
  start.textContent='Verifying approval…';
  try{await api('countdown',{id,ack:true,test_ack:el('realTestAck')?.checked===true});}
  catch(err){if(ticket===id)el('orderFeedback').textContent=err.message;return;}
  if(!el('ticket').open||ticket!==id)return;
  const end=performance.now()+10000;
  const tick=()=>{
   if(!el('ticket').open||ticket!==id||!ready()||document.hidden){
    clearInterval(timer);el('ticket').close();return;
   }
   const seconds=Math.max(0,Math.ceil((end-performance.now())/1000));
   start.textContent='Submitting in '+seconds+'s';
   if(!seconds){
    clearInterval(timer);start.remove();button.disabled=false;button.click();
   }
  };
  timer=setInterval(tick,150);tick();
 };
 el('ticket').showModal();
}

