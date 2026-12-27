let checksBusy=false;
if(!plusDesk){
 el('pauseManual').onchange=e=>refreshChecks(e.target.checked?'pause-manual':'resume-manual');
 el('dailyAutoLimit').onchange=e=>refreshChecks('limit-'+e.target.value);
}
el('startChecks').onclick=()=>refreshChecks(plusDesk&&el('checkMail').checked?'start-mail':'start');
el('stopChecks').onclick=()=>refreshChecks('stop');

async function refreshChecks(command){
 if(checksBusy)return;
 checksBusy=true;
 const start=el('startChecks'),stop=el('stopChecks'),status=el('checkStatus');
 start.disabled=stop.disabled=true;
 if(!plusDesk){el('pauseManual').disabled=el('dailyAutoLimit').disabled=true;updateReview();}
 try{
  const s=await api('schedule',{command});
  if(!Array.isArray(s.rows))throw Error('Schedule unavailable');
  if(!plusDesk){
   if(typeof s.manual_paused!=='boolean'||![0,1].includes(s.auto_limit))throw Error('Entry settings unavailable');
   el('pauseManual').checked=s.manual_paused;
   el('dailyAutoLimit').value=String(s.auto_limit);
   el('entryStatus').textContent=s.manual_paused?'New manual entries paused. ':'Manual review required. ';
   el('pauseManual').disabled=el('dailyAutoLimit').disabled=false;
   updateReview();
  }
  start.disabled=s.running;
  stop.disabled=!s.running;
  if(s.running)el('checkMail').checked=s.email;
  el('mailChoice').hidden=!(plusDesk&&s.can_mail&&!s.running);
  const state=!s.running?'Stopped':!s.master?'Paused by scheduler':!s.window?'Waiting for entry hours':'Running';
  status.textContent=[state,s.running?(s.email?'Screen + email':'Screen only'):'',
   s.rows[0]?stamp(s.rows[0].time)+' · '+s.rows[0].state:'No checks yet'].filter(Boolean).join(' · ');
  start.textContent=s.bank_mail?'Start + email':'Start';
  const panel=el('opportunity'),row=s.rows[0];
  panel.replaceChildren();
  if(row?.actionable){
   const b=row.basket;
   panel.innerHTML='<p class="good"><b>Eligible at scan · '+esc(b.expiry)+' · '+b.lots+' lot(s)</b></p>'+
    metrics({'Net premium':cash(b.profit),'Target':cash(b.target),'Max loss':cash(b.loss),
             'Worst entry stage':cash(b.stage_loss),'Margin':cash(b.margin)})+
    '<p>'+b.legs.map(l=>esc(l.transaction_type+' '+l.quantity+' '+l.tradingsymbol)+' @ '+cash(l.price)).join(' · ')+'</p>'+
    '<button>Recheck for review</button> <small>Indicative prices only. Verify fresh risk before confirming.</small>';
   panel.querySelector('button').onclick=()=>recheckBasket(b);
  }
  el('checkHistory').innerHTML=s.rows.length?table(['Checked','Result','Basket at scan','Net','Max loss'],
   s.rows.map(({time,state,basket:b})=>[stamp(time),esc(state),b?esc(b.legs.map(l=>l.transaction_type+' '+l.quantity+' '+l.tradingsymbol).join(' · ')):'—',cash(b?.profit),cash(b?.loss)])):'No checks yet';
 }catch(e){
  if(!plusDesk)el('entryStatus').textContent='Settings unconfirmed. Refresh before trading. ';
  status.textContent=e.message;
  el('opportunity').replaceChildren();
  stop.disabled=false;
 }finally{checksBusy=false;}
}

async function recheckBasket(b){
 const p=b.policy;
 if(plusDesk&&plusDirty&&!confirm('Replace unsaved changes with this scheduled basket for review?'))return;
 if(!preferencesReady||p.revision!==settingsRevision){
  el('checkStatus').textContent='Settings changed or still loading. Reload and wait for a current check.';
  return;
 }
 invalidate();
 lastScan=null;
 el('auto').checked=false;
 if(el('serialEntry'))el('serialEntry').checked=false;
 for(const k of riskKeys)el(k).value=p.risk[k]??'';
 for(const [key,value] of Object.entries({lots:b.lots,holding:p.holding,basis:p.basis,target:p.value,
    capital:p.capital||0,stop:b.stop,strategy:b.side,...movementDefaults}))el(key).value=value;
 el('expiry').replaceChildren(new Option(b.expiry,b.expiry));
 syncTarget();
 if(plusDesk)openPlus('bestBasket');
 el('bestBasket').scrollIntoView({block:'center'});
 await load('scan',{find:true,condor:!!p.positional,side:'BOTH',compare:plusDesk},b);
}
