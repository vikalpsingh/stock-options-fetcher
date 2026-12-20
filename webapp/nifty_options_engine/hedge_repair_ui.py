"""NIFTY 2.0 manual hedge repair dialog."""
DIALOG = """<style>
#active-positions #repair-ticket{margin:auto;width:min(880px,96vw);max-height:92vh;border:1px solid #b7d5d1;border-radius:14px;padding:12px;color:#163945}
#repair-ticket::backdrop{background:#0d273c70}
#repair-ticket .repair-head,#repair-ticket footer{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
#repair-ticket footer{position:sticky;bottom:-12px;background:white;border-top:1px solid #cdd;padding:8px 0}
#repair-ticket [data-status]{font-weight:650;color:#124c60;margin:6px 0}
#repair-ticket input{width:auto}
#repair-ticket .repair-picker{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0}
#repair-ticket select{width:auto;max-width:100%;padding:6px}
#repair-ticket [data-contract]{margin:4px 0;color:#17485b}
#repair-ticket :is(th,td){padding:5px}
#repair-ticket [hidden]{display:none}
.hedge-alert [data-repair]{padding:6px 10px;font-size:12px}
</style>
<dialog id="repair-ticket" class="pf" aria-labelledby="repair-heading">
<div class="repair-head"><strong id="repair-heading">NIFTY · LIVE protective BUY</strong>
<button type="button" data-close>Close</button></div>
<div class="repair-picker" hidden><label for="repair-strike">BUY hedge strike</label>
<select id="repair-strike"></select><button type="button" data-reprice>Refresh CMP</button></div>
<p data-contract></p><div data-impact></div>
<footer><div role="status" data-status></div>
<label hidden><input type="checkbox"> I approve this LIVE BUY for the uncovered quantity and accept the premium at risk.</label>
<button type="button" data-check hidden>Check Kite status</button>
<button type="button" data-submit hidden disabled>Submit LIVE BUY</button></footer>
</dialog>
<script>(()=>{
 const root=document.querySelector('#active-positions'),popup=root.querySelector('#repair-ticket');
 const find=s=>popup.querySelector(s), ack=find('input[type=checkbox]'),submit=find('[data-submit]'),check=find('[data-check]');
 const message=find('[data-status]'),impact=find('[data-impact]'),contract=find('[data-contract]');
 const picker=find('.repair-picker'),strike=find('#repair-strike'),refresh=find('[data-reprice]');
 let generation=0,id,timer,deadline,source;
 const storage='nifty2.hedge.pending';
 function remember(key){
   const actions=root.querySelector('#expiry-close-groups');
   let resume=actions.querySelector('[data-last-hedge]');
   if(!resume){
     resume=document.createElement('button');resume.type='button';resume.textContent='Last hedge status';
     resume.dataset.lastHedge='yes';actions.append(resume);
   }
   resume.onclick=()=>{reset();id=key;check.hidden=false;poll();};
 }
 async function api(action,payload){
   const response=await fetch('/nifty-2/hedge/'+action,{method:'POST',body:new URLSearchParams({payload:JSON.stringify(payload)})});
   const value=await response.json();
   if(value.error)throw Error(value.error);
   return value;
 }
 function reset(changing=false){
   if(!changing){picker.hidden=true;strike.replaceChildren();}
   strike.disabled=false;refresh.disabled=true;
   clearTimeout(timer);generation++;id=null;
   ack.checked=false;ack.parentElement.hidden=submit.hidden=check.hidden=true;
   submit.disabled=true;check.disabled=false;
   impact.replaceChildren();contract.textContent='';
   message.textContent='Checking positions and quotes…';
   if(!popup.open)popup.showModal();
   popup.scrollTop=0;
   return generation;
 }
 function failure(error){
   message.textContent=error instanceof SyntaxError?'Response unavailable. Check Kite before retrying.':error.message;
 }
 function update(){
   const seconds=Math.max(0,Math.ceil((deadline-performance.now())/1000));
   submit.disabled=seconds>0||!ack.checked;
   submit.textContent=seconds?'Review · '+seconds+'s':'Submit LIVE BUY';
   if(seconds)timer=setTimeout(update,250);
 }
 ack.onchange=()=>{clearTimeout(timer);update();};
 function show(order){
   const filled=order.filled==null?'awaiting fills':order.filled+' / '+order.quantity+' filled';
   message.textContent='Kite · '+order.state+' · ID '+(order.order_id||'unconfirmed')+
     (order.price?' · LIMIT ₹'+order.price+' · '+filled:'')+(order.average?' · Avg ₹'+order.average:'')+
     (order.note?' · '+order.note:'')+(order.terminal?' · Refresh positions to verify coverage.':'');
   check.hidden=!!order.terminal;
   if(order.terminal){
     try{if(sessionStorage.getItem(storage)===id)sessionStorage.removeItem(storage);}catch{}
   }else if(order.state!=='UNRESOLVED')timer=setTimeout(poll,5000);
 }
 async function poll(){
   clearTimeout(timer);
   const seq=generation;
   check.disabled=true;
   try{const result=await api('status',{id});if(seq===generation)show(result);}
   catch(e){if(seq===generation)failure(e);}
   finally{if(seq===generation)check.disabled=false;}
 }
 check.onclick=poll;
 find('[data-close]').onclick=()=>popup.close();
 popup.onclose=()=>{generation++;clearTimeout(timer);};
 for(const event of ['pointermove','pointerdown'])impact.addEventListener(event,e=>window.niftyRepairInspect?.(e));
 root.querySelectorAll('[data-repair]').forEach(button=>button.onclick=()=>{
   source=button.dataset;
   preview();
 });
 strike.onchange=refresh.onclick=()=>preview(strike.value);
 async function preview(target){
   const seq=reset(target!==undefined);
   if(target===''){message.textContent='Choose a listed hedge strike.';return;}
   try{
     const r=await api('preview',{symbol:source.repair,target});
     if(seq!==generation)return;
     strike.replaceChildren(new Option('Choose a strike',''));
     for(const item of r.choices){
       const label=item.strike.toLocaleString('en-IN')+' '+item.kind+' · '+item.distance+' pts'+(item.distance===300?' · Suggested':'');
       strike.add(new Option(label,item.target));
     }
     strike.value=r.target||'';
     picker.hidden=false;
     if(!r.html){message.textContent=r.blocked;return;}
     if(Number(source.units)!==r.quantity)throw Error('Uncovered quantity changed. Refresh positions first.');
     impact.innerHTML=r.html;
     contract.textContent='BUY '+r.target+' × '+r.quantity+' at CMP LIMIT ₹'+r.price+
       ' · Premium at risk ₹'+(r.price*r.quantity).toLocaleString('en-IN',{maximumFractionDigits:2})+
       ' · All positions expiring '+r.expiry+' · Before fees. A LIMIT may remain unfilled.';
     if(r.blocked){
       message.textContent=r.blocked;
       if(r.pending){id=r.pending;check.hidden=false;}
       return;
     }
     id=r.id;deadline=performance.now()+10000;
     message.textContent='Review the remaining exposure. A higher CMP requires another preview.';
     ack.parentElement.hidden=submit.hidden=false;update();
   }catch(e){if(seq===generation)failure(e);}
   finally{if(seq===generation)refresh.disabled=false;}
 }
 submit.onclick=async()=>{
   if(submit.disabled||!ack.checked||!id)return;
   const seq=generation;
   strike.disabled=refresh.disabled=true;
   submit.disabled=true;submit.hidden=ack.parentElement.hidden=true;
   message.textContent='Rechecking coverage and submitting one BUY…';
   remember(id);
   try{sessionStorage.setItem(storage,id);}catch{}
   try{const result=await api('submit',{id,ack:true});if(seq===generation)show(result);}
   catch(e){if(seq===generation){failure(e);check.hidden=false;}}
 };
 try{
   const pending=sessionStorage.getItem(storage);
   if(pending)remember(pending);
 }catch{}
})();</script>"""

