// In-memory rehearsal only. Keep the desk's selection, mode and journals untouched.
(()=>{
 const dialog=el('testBasket'),ack=el('testAck'),submit=el('testConfirm');
 const portfolio=el('testPortfolio'),notice=el('testNotice');
 // Keep the test dialog accessible from both Strategy and P&L.
 const underlying=plusDesk?'NIFTY':'BANKNIFTY';
 const tabs=plusDesk?el('plusTabs'):el('bankTabs');
 tabs.after(dialog);
 if(plusDesk){
  const bar=document.createElement('div');
  bar.className='row';
  tabs.after(bar);
  bar.append(el('testSelected'),notice);
 }else el('bankSettings').append(el('testSelected'),notice);
 let opened=null,review=null,source=null;
 const editor=el('testEditor');
 const fields=['testPh','testPs','testCs','testCh'];
 const selection=['ph','ps','cs','ch'];
 options('testLots',[1,2,3,4].map(i=>[String(i),String(i)]));

 function snapshot(c){
  if(c?.underlying!==underlying||c.side!=='BOTH'||c.legs?.length!==4)return null;
  const legs=c.legs.map(l=>({...l})),qty=legs[0].quantity;
  if(!c.expiry||!Number.isInteger(qty)||qty<=0||new Set(legs.map(l=>l.tradingsymbol)).size!==4||
     !legs.every(l=>l.tradingsymbol?.startsWith(underlying)&&l.expiry===c.expiry&&l.quantity===qty&&
       Number.isFinite(l.price)&&l.price>0&&Number.isFinite(l.strike))||
     ![c.loss,c.profit,c.stage_loss].every(Number.isFinite))return null;
  const leg=(kind,side)=>legs.find(l=>l.option_type===kind&&l.transaction_type===side);
  const ordered=[leg('PE','BUY'),leg('PE','SELL'),leg('CE','SELL'),leg('CE','BUY')];
  if(!ordered.every((l,i)=>l&&(!i||ordered[i-1].strike<l.strike)))return null;
  const blocks=[...c.blocks,manualBlock()];
  if(mode()==='LIVE'&&!activationReady)blocks.push(el('activationStatus').textContent);
  return {legs:ordered,expiry:c.expiry,loss:c.loss,profit:c.profit,margin:c.margin,
          stage:c.stage_loss,blocks:blocks.filter(Boolean),asof:market?.asof};
 }

 // This editor never calls review/enter. Prices and the lot size are frozen
 // when the dialog opens, independent of later changes to the LIVE ticket.
 function editTest(){
  const {chain,expiry,fees,asof,base}=source;
  const manual=el('testUseEntry').checked;
  el('testEntries').hidden=!manual;
  const lots=Number(val('testLots'));
  const rows=fields.map(id=>chain[val(id)]);
  const size=rows[0]?.lot_size,qty=size*lots;
  const invalid=message=>{
   show(null,false);
   el('testState').textContent=message;
  };
  el('testSelection').textContent=expiry+' · '+(Number.isInteger(qty)?n(qty)+' units per leg':'Select all four contracts');
  if(rows.some(r=>!r))return invalid('Choose a priced contract for each leg.');
  if(!Number.isInteger(lots)||lots<1||lots>4||!Number.isInteger(size)||size<=0||
     !rows.every((r,i)=>r.lot_size===size&&r.expiry===expiry&&r.instrument_type===(i<2?'PE':'CE')&&
       Number.isFinite(r.strike)&&(!i||rows[i-1].strike<r.strike)))
   return invalid('Use the same lot size and expiry. Strikes must increase from BUY PE to SELL PE to SELL CE to BUY CE.');
  let indicative=false;
  const legs=rows.map((r,i)=>{
   const buy=i===0||i===3;
   let price=buy?r.ask:r.bid;
   if(!(price>0)){price=r.mark||r.last_price;indicative=true;}
   if(manual)price=Number(val(fields[i].replace('test','entry')));
   return {...r,price,quantity:qty,option_type:r.instrument_type,transaction_type:buy?'BUY':'SELL'};
  });
  if(!legs.every(l=>Number.isFinite(l.price)&&l.price>0&&Number.isFinite(l.tick_size)&&l.tick_size>0)||
     !Number.isFinite(fees)||fees<=0)return invalid('Reference prices or costs unavailable. Refresh market and reopen SETUP TEST.');
  const [ph,ps,cs,ch]=legs;
  const costs=fees*lots+legs.reduce((v,l)=>v+2*l.tick_size*qty,0);
  const profit=(ps.price+cs.price-ph.price-ch.price)*qty-costs;
  const put=ps.strike-ph.strike,call=ch.strike-cs.strike;
  const loss=Math.max(put,call)*qty-profit;
  if(ps.price<=ph.price||cs.price<=ch.price||profit<=0||loss<=0||
     ps.price-ph.price>=put||cs.price-ch.price>=call)
   return invalid('Select two credit spreads with consistent prices and positive net credit after costs.');
  const debit=(ph.price+ch.price)*qty+costs;
  const stage=Math.max(loss,debit,debit+(put-ps.price)*qty,debit+(call-cs.price)*qty);
  const unchanged=base&&legs.every((l,i)=>l.tradingsymbol===base.legs[i].tradingsymbol&&
      l.quantity===base.legs[i].quantity&&l.price===base.legs[i].price);
  const blocks=unchanged?base.blocks:['Edited simulation only. LIVE risk, outstanding orders and margin have not been checked for these legs.'];
  show({legs,expiry,loss,profit,stage,lots,costs,manual,margin:unchanged?base.margin:null,blocks,asof,indicative},false);
 }
 editor.onchange=editTest;
 el('testEntries').oninput=editTest;

 function previewSelection(b){
  // Transfer only contract identifiers and lot count. The server must
  // rebuild all prices, margin and LIVE risk from a new snapshot.
  const ids=[0,1,3,2].map(i=>b.legs[i].tradingsymbol);
  const error=dialog.open?el('testState'):notice;
  if(!preferencesReady||el('ticket').open||!market||market.expiry!==b.expiry||val('expiry')!==b.expiry||
     !b.legs.every(l=>market.chain[l.tradingsymbol]?.lot_size===l.lot_size)||
     !Array.from(el('lots').options).some(o=>Number(o.value)===b.lots)){
   error.textContent='Refresh the matching expiry and select a supported lot count before previewing.';
   return;
  }
  if(dialog.open)dialog.close();
  if(plusDesk)openPlus('bestBasket');else bankView(false);
  el('lots').value=String(b.lots);
  el('strategy').value=plusDesk&&positional?balancedChoice:'BOTH';
  el('manualTrend').checked=false;
  configuredSelection=true;
  const requested=policy();
  load('preview',{symbols:ids,side:'BOTH',expiry:b.expiry,policy:requested},
       {manualTest:true,expiry:b.expiry,symbols:ids,lots:b.lots}).then(()=>revealDesk('bestBasket'));
 }

 const recent=[];
 const toolbar=document.createElement('div');
 toolbar.className='row';
 toolbar.innerHTML='<strong>Simulated baskets</strong><small>Cleared at midnight IST or on reload</small>'+
  '<button type="button" class="light" id="testClearAll">Clear all simulations</button>';
 portfolio.append(toolbar);
 function discard(baskets,message){
  for(const b of baskets){
   const i=recent.indexOf(b);
   if(i<0)continue;
   recent.splice(i,1);
   b.panel.remove();
   if(opened===b)opened=null;
  }
  portfolio.hidden=!recent.length;
  el('testSelected').textContent=opened?'SETUP TEST · Review close':'SETUP TEST · Select legs & quantity';
  notice.textContent=message;
 }
 el('testClearAll').onclick=()=>{
  if(confirm('Clear all SETUP TEST baskets on this page? Kite and PAPER positions will stay unchanged.'))
   discard([...recent],'All simulations cleared.');
 };
 // IST is UTC+05:30 year round. Also check on resume after browser sleep.
 const dayMs=86400000,istOffset=330*60000;
 const day=()=>Math.floor((Date.now()+istOffset)/dayMs);
 let activeDay=day(),midnightTimer;
 function rollover(){
  const today=day(),changed=today!==activeDay;
  activeDay=today;
  if(changed&&(recent.length||dialog.open)){
   review=null;source=null;
   if(dialog.open)dialog.close();
   discard([...recent],'Previous day’s simulations cleared · midnight IST.');
  }
  clearTimeout(midnightTimer);
  midnightTimer=setTimeout(rollover,Math.max(1,(today+1)*dayMs-istOffset-Date.now()));
  return changed;
 }
 rollover();
 window.addEventListener('pageshow',rollover);
 window.addEventListener('focus',rollover);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)rollover();});
 const tone=v=>Number.isFinite(v)?'<strong style="color:'+(v<0?'#b42318':'#08765b')+'">'+cash(v)+'</strong>':'—';
 const pnl=(l,price)=>Number.isFinite(price)?(price-l.price)*l.quantity*(l.transaction_type==='BUY'?1:-1):null;
 function sum(b,marks,side){
  let value=0;
  for(const l of b.legs){
   if(side&&side!==l.option_type)continue;
   const v=pnl(l,marks?.[l.tradingsymbol]?.ltp);
   if(v==null)return null;
   value+=v;
  }
  return value;
 }
 function legTable(b,exit,filled,marks){
  // Hedge buys first on entry. On exit buy back both shorts before releasing either hedge.
  const rows=(exit?[1,2,0,3]:[0,3,1,2]).map((index,i)=>{
   const l=b.legs[index];
   const row=[i+1,i<2?'BUY':'SELL',esc(l.tradingsymbol),n(l.quantity),cash(l.price)];
   if(filled){
    const mark=marks?.[l.tradingsymbol];
    row.push(cash(mark?.ltp),tone(pnl(l,mark?.ltp)),esc(mark?.asof||'—'));
   }else row.push(i<2?'First':'Wait for both buys');
   return row;
  });
  return table(['Step','Side','Contract','Qty','Entry',...(filled?[exit?'Exit LTP':'Kite LTP','Gross P&L','Quote time (IST)']:['Test status'])],rows);
 }
 function paintMarks(b){
  const {panel,marks,closed}=b;
  const gross=sum(b,marks),atClose=sum(b,b.exitMarks);
  const heading=closed?'If still open · current MTM':'Current MTM';
  panel.querySelector('.testMarks').innerHTML=
   '<h4>'+heading+' · '+tone(gross)+'</h4>'+
   '<p>PE '+tone(sum(b,marks,'PE'))+' · CE '+tone(sum(b,marks,'CE'))+
   ' · Estimated net '+tone(gross==null?null:gross-b.costs)+' · Cost reserve '+cash(b.costs)+'</p>'+
   '<small>'+esc(b.label)+' · '+(b.manual?'User-entered prices':'Simulated entry')+' · LTP estimates, no guaranteed fills.</small>'+
   legTable(b,false,true,marks)+
   (closed?'<h4>Simulated exit · frozen gross P&amp;L '+tone(atClose)+'</h4><p>Estimated net '+tone(atClose==null?null:atClose-b.costs)+
    ' · '+esc(b.exitLabel||'Fetching closing prices…')+'</p>'+legTable(b,true,true,b.exitMarks):'');
 }
 async function refreshMarks(closing=null){
  if(rollover())return;
  const batch=recent.filter(b=>!b.rejected);
  if(!batch.length)return;
  const pending=batch.map(b=>{
   b.request=(b.request||0)+1;
   b.label='Refreshing Kite prices…';
   b.marks=null;
   paintMarks(b);
   return [b,b.request];
  });
  let result;
  try{
   result=await api('test-mtm',{symbols:[...new Set(batch.flatMap(b=>b.legs.map(l=>l.tradingsymbol)))]});
  }catch{result=null;}
  for(const [b,request] of pending){
   if(!recent.includes(b))continue;
   const marks={};
   for(const l of b.legs){
    const q=result?.marks?.[l.tradingsymbol];
    if(q?.expiry===b.expiry&&Number.isFinite(q.ltp)&&q.ltp>0)marks[l.tradingsymbol]=q;
   }
   const count=Object.keys(marks).length;
   const label=!result?'Kite prices unavailable. Check the profile and retry.':
    (count<4?'Incomplete prices · '+count+'/4':Object.values(marks).every(q=>q.fresh)?'Live Kite quotes':
    result.regular?'Stale or unverified quotes · indicative only':'Market closed · last available quotes')+
    ' · Checked '+stamp(result.checked);
   // Freeze only the response requested at close, never a later refresh.
   if(b===closing){b.exitMarks=marks;b.exitLabel=label;}
   if(request===b.request){b.marks=marks;b.label=label;}
   paintMarks(b);
  }
 }
 el('monitor').addEventListener('click',()=>refreshMarks());
 function display(b,state){
  const closed=state==='CLOSED',rejected=state==='REJECTED';
  if(!b.panel){
   b.panel=document.createElement('article');
   toolbar.after(b.panel);
   recent.unshift(b);
   if(recent.length>2)recent.pop().panel.remove();
  }
  portfolio.hidden=false;
  b.closed=closed;b.rejected=rejected;
  b.panel.innerHTML='<div class="row"><h3>SETUP TEST · '+state+' · '+esc(b.expiry)+'</h3>'+
   '<button type="button" class="light" data-remove-test>Remove basket</button></div>'+
   '<p>Simulation only · '+(rejected?'First hedge rejected. No fills or short orders.':
   closed?'All four legs closed. Zero remaining quantity.':'Four simulated fills. No broker position.')+'</p>'+
   (rejected?'':'<div class="testMarks" aria-live="polite"></div>');
  b.panel.querySelector('[data-remove-test]').onclick=()=>{
   if(opened===b&&!confirm('Discard this open simulation without recording a simulated exit?'))return;
   discard([b],'Simulation removed.');
  };
  if(!rejected)refreshMarks(closed?b:null);
  if(opened){
   const close=document.createElement('button');
   close.textContent='Review test basket close';
   close.id='testClose';
   close.onclick=()=>show(opened,true);
   b.panel.append(close);
  }
  if(closed){
   const preview=document.createElement('button');
   preview.type='button';
   preview.className='testPreviewClosed';
   preview.textContent='Preview these legs on desk · No order';
   preview.onclick=()=>previewSelection(b);
   b.panel.append(preview);
  }
  el('testSelected').textContent=opened?'SETUP TEST · Review close':'SETUP TEST · Select legs & quantity';
  notice.textContent='SETUP TEST · '+state+' · See '+(plusDesk?'Positions':'P&L')+' for simulated results.';
 }
 function show(b,exit){
  if(el('ticket').open)return;
  editor.hidden=exit||!source;
  review=b?{b,exit}:null;
  ack.checked=false;
  ack.parentElement.hidden=submit.hidden=!b;
  submit.disabled=true;
  el('testReject').hidden=!b||exit;
  el('testPreview').hidden=!b||exit;
  el('testPreview').textContent='Preview in '+mode()+' · No order';
  submit.textContent=exit?'Close test basket':'Place test basket';
  el('testReview').innerHTML=b?
   '<strong>'+esc(b.expiry)+' · '+(exit?'Whole basket exit':'Standard hedge-first entry')+'</strong>'+
   metrics({'Net maximum':cash(b.profit),'Expiry loss':cash(b.loss),'Worst simulated stage':cash(b.stage),'Margin estimate':cash(b.margin)})+
   legTable(b,exit,false)+'<small>'+(b.manual?'User-entered prices':'Scan snapshot · '+esc(stamp(b.asof))+(b.indicative?' · Includes indicative last prices':''))+'</small>'+
   '<p class="bad">Entry checks at selection · '+esc(b.blocks.join(' · ')||'Independent live checks still required')+'</p>':'';
  el('testState').textContent=!b?'Select a priced '+underlying+' iron condor with four matching legs first.':
   exit?'Close all four simulated legs? Both shorts must close before either hedge.':
   'Assumes complete simulated fills in the order shown. This cannot approve a real trade.';
  if(!dialog.open)dialog.showModal();
 }
 function start(c){
  rollover();
  if(dialog.open||el('ticket').open)return;
  if(opened){show(opened,true);return;}
  source=null;
  const base=snapshot(c);
  if(!market?.chain||!market.expiry||market.expiry!==val('expiry')){
   show(null,false);
   el('testState').textContent='Refresh market for the selected expiry before opening SETUP TEST.';
   return;
  }
  const chain=Object.fromEntries(Object.entries(market.chain).filter(([s,r])=>
   s===r.tradingsymbol&&s.startsWith(underlying)&&r.underlying===underlying&&r.expiry===market.expiry));
  source={chain,expiry:market.expiry,fees:market.fees,asof:market.asof,base};
  el('testUseEntry').checked=false;
  for(const input of el('testEntries').querySelectorAll('input'))input.value='';
  fields.forEach((id,i)=>{
   const kind=i<2?'PE':'CE';
   const rows=Object.values(chain).filter(r=>r.instrument_type===kind).sort((a,b)=>a.strike-b.strike);
   const selected=base?.legs[i].tradingsymbol||val(selection[i]);
   el(id).replaceChildren(new Option('Choose strike',''),...rows.map(r=>new Option(n(r.strike)+' '+kind,r.tradingsymbol)));
   el(id).value=selected;
  });
  el('testLots').value=String(base?base.legs[0].quantity/base.legs[0].lot_size:val('lots'));
  editTest();
 }
 el('testSelected').onclick=()=>start(current?.lots===Number(val('lots'))&&
  JSON.stringify(current.symbols)===JSON.stringify(symbols())?current:null);
 for(const root of (plusDesk?['ranking','marketBasket']:['ranking']))el(root).addEventListener('click',event=>{
  const button=event.target.closest('[data-test-ic]');
  if(button){
   if(opened){show(opened,true);return;}
   start(ranked[+button.dataset.testIc]);
  }
 });
 ack.onchange=()=>{submit.disabled=!ack.checked;};
 el('testPreview').onclick=()=>{if(review&&!review.exit&&!opened)previewSelection(review.b);};
 el('testBack').onclick=()=>dialog.close();
 dialog.onclose=()=>{review=null;source=null;};
 el('testReject').onclick=()=>{
  if(rollover()||!review||review.exit||opened)return;
  display(review.b,'REJECTED');
  dialog.close();
  notice.scrollIntoView({block:'center'});
 };
 submit.onclick=()=>{
  if(rollover()||!dialog.open||!review||!ack.checked||review.exit!==(opened!==null))return;
  const {b,exit}=review;
  opened=exit?null:b;
  display(b,exit?'CLOSED':'OPEN');
  dialog.close();
  if(plusDesk)openPlus('active');
  (plusDesk||!el('bankPnl').hidden?portfolio:notice).scrollIntoView({block:'center'});
 };
})();
