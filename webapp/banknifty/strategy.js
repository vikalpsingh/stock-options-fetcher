let settingsRevision=0,configuredSelection=false,preferencesReady=false;
const riskKeys=['per_lot','pe','ce','basket','exit_debit','gap','otm'];
const plusDesk=!!el('selection');
const movementDefaults={years:2,sessions:10,percentile:90};
for(const [key,value] of Object.entries(movementDefaults))el(key).value=value;
// A running server can still have the previous Python template in memory
// while serving the latest JS from disk. Keep the width choice visible.
if(!plusDesk&&!el('width_mode')){
 const label=document.createElement('label');
 label.textContent='Balanced hedge widths';
 const widths=document.createElement('select');
 widths.id='width_mode';
 widths.append(new Option('Auto · 100–900 points','AUTO'),new Option('Fixed · use selected gap','FIXED'));
 label.append(widths);
 el('generateCondor').before(label);
}
if(!plusDesk)riskKeys.push('width_mode');
if(plusDesk)riskKeys.push('selection','delta_min','delta_max','exit_minutes','exit_days');
let positional=false;
const wingKeys=['pe_otm','ce_otm','pe_gap','ce_gap','imbalance'];
riskKeys.push('optimizer',...wingKeys);
if(plusDesk)riskKeys.push('width_mode','capture','min_credit','cons_min','cons_max','high_min','high_max');
const balancedChoice='BALANCED_IRON_CONDOR';
function chosenSide(){return val('strategy')===balancedChoice?'BOTH':val('strategy');}
function riskInputs(){
 return Object.fromEntries(riskKeys.map(k=>[k,['selection','optimizer','width_mode'].includes(k)?val(k):k==='exit_debit'&&(perLot()||!val(k))?null:Number(val(k))]));
}
function note(s){el('configNote').textContent=s;}
function clearRanking(){
 ranked=[];scanMatch=null;showMatch();
 el('ranking').replaceChildren();el('list').replaceChildren();
}
function showBudgets(c){
 const b=c.budget, cfg=b.requested;
 configuredSelection=c.policy.configured===true;
 const lots=el('lots');
 for(const o of lots.options){
  const blocked=Array.isArray(c.allowed_lots)&&!c.allowed_lots.includes(+o.value);
  o.disabled=false;
  o.hidden=false;
  o.textContent=o.value+(blocked?' · blocked':market.research?' · research':'');
 }
 const horizon=plusDesk&&c.condor&&study?' · '+study.horizon+' study sessions vs '+(c.condor.sessions??'unknown')+' remaining'+(study.horizon===c.condor.sessions?'':' · HORIZON MISMATCH'):watchLevels().length?' · '+study.horizon+' sessions vs '+c.dte+' calendar DTE (different horizons)':'';
 const rows=Object.entries(b.sides).map(([side,w])=>'<article><b>'+side+' spread · '+pct(w.otm)+' OTM</b><p>SELL '+n(w.short)+' / BUY '+n(w.hedge)+' · '+n(w.width)+' pts</p>'+
  '<p>Gross '+cash(w.credit)+' · Fees '+cash(w.fees)+' · Slip '+cash(w.slippage)+'<br>Net '+cash(w.net)+' · Max loss '+cash(w.loss)+'</p>'+
  '<small>Requested '+cash(w.requested)+' · Effective '+cash(w.limit)+'</small><p class="'+(w.excess>1e-7?'bad':'good')+'">'+
  (w.excess>1e-7?'RISK LIMIT EXCEEDED by '+cash(w.excess):'Within spread limit')+'</p></article>').join('');
 el('budgets').innerHTML='<div class="choices">'+rows+'</div>'+metrics({
  'Effective / lot':cash(b.per_lot),'Effective basket cap':cash(b.basket_limit),'Max loss / lot':cash(c.loss/c.lots),
  'Net target':cash(c.target),...(perLot()?{'Target / lot':cash(c.target/c.lots),'Maximum net / lot':cash(c.profit/c.lots),'Exit debit ceiling (pts)':b.exit_ceiling==null?'Unreachable':n(Math.floor(b.exit_ceiling*100)/100,2)}:{'Early exit vs target':b.early_profit==null||!c.target?'—':b.early_profit>=c.target?'Meets target':'Below target','Early exit net':b.early_profit==null?'Optional':cash(b.early_profit)}),'Basket max loss':cash(c.loss),'Max net expiry profit':cash(c.profit),
  'Income feasibility':(c.target>0&&c.profit>=c.target)?'Within maximum':'TARGET NOT FEASIBLE','Eligible lots':market.research?'Research only':c.allowed_lots?.join(', ')||(c.eligible?String(c.lots):'None')})+
  '<small>'+esc((configuredSelection?'Configured':'Manual / classic')+' · Requested '+(cfg.selection==='DELTA'?'|Δ| '+cfg.delta_min+'–'+cfg.delta_max:cfg.otm+'%')+' / '+cfg.gap+' pts · Requested basket '+cash(cfg.basket)+
  (perLot()?' · Debit ceiling uses net credit less the target, divided by quantity. A target is not a forecast.':' · Early exit net assumes the entered debit after estimated costs.')+horizon)+'</small>'+
  '<p class="'+(c.eligible?'good':'bad')+'">'+esc(c.eligible?'Eligible for review':'NO TRADE · '+c.blocks.join(' · '))+'</p>';
}
function perLot(){return val('basis')==='INR_PER_LOT';}
function syncTarget(){
 el('targetLabel').textContent=perLot()?'Target ₹ / lot':['INR_NET_PROFIT','EARLY_EXIT_REALIZED_NET_PROFIT','MAX_NET_EXPIRY_PROFIT_TARGET'].includes(val('basis'))?'Net target ₹':'Target (%)';
 el('exit_debit').parentElement.hidden=perLot();
 el('capital').disabled=val('basis')!=='PCT_ALLOCATED_CAPITAL';
}
function findSpreads(){
 clearRanking();
 configuredSelection=true;
 if(!(Number(val('target'))>0)){invalidate();note('Enter a positive profit target to scan PE and CE spreads.');return;}
 load('scan',{find:true,side:'BOTH',initial:true});
}
el('rescan').onclick=el('spreads').onclick=findSpreads;
function recalcRisk(){
 clearRanking();
 if(market&&symbols().every(Boolean))load('preview');
 else load('preview',{derive:true});
}
function deriveStrikes(){
 clearRanking();configuredSelection=true;
 load('preview',{derive:true});
}
el('derive').onclick=deriveStrikes;
el('find').onclick=()=>{configuredSelection=true;load('scan',{find:true});};
el('riskAgain').onclick=recalcRisk;
el('configuration').oninput=()=>{invalidate();clearRanking();note('Unsaved changes · preview only until reviewed.');};
for(const k of riskKeys){
 el(k).onchange=()=>{if(plusDesk&&(positional||k==='optimizer'||wingKeys.includes(k)||!['selection','otm','gap','delta_min','delta_max','per_lot','pe','ce','basket','exit_debit'].includes(k))){note('Settings changed. Generate to replace strikes or recalculate the current selection.');return;}if(positional||k==='optimizer'||wingKeys.includes(k))generateCondor();else if(perLot()&&!plusDesk&&(ranked.length||!market||!symbols().every(Boolean)))findSpreads();else if(['otm','gap','selection','delta_min','delta_max'].includes(k))deriveStrikes();else recalcRisk();};
}
for(const k of ['basis','target','capital','stop']){
 el(k).onchange=()=>{
  if(k==='basis'){el('target').value='';syncTarget();invalidate();note('Enter the target in the selected units.');el('target').focus();return;}
  if(plusDesk&&positional)recalcRisk();else if(positional)generateCondor();else if(perLot())findSpreads();else recalcRisk();
 };
}
el('strategy').onchange=()=>{
 positional=val('strategy')===balancedChoice;
 if(positional){note('Generate to apply these settings.');return;}
 deriveStrikes();
};
el('saveConfig').onclick=async()=>{
 const button=el('saveConfig');
 button.disabled=true;
 try{
  const result=await api('preferences',{...policy(),save:true,side:chosenSide(),expiry:val('expiry')});
  settingsRevision=result.revision;
  if(plusDesk)plusDirty=false;
  note('Saved for this Kite profile. Active positions retain their own settings.');
  if(!plusDesk&&positional)generateCondor();else recalcRisk();
 }catch(e){note(e.message);}finally{button.disabled=false;}
};
function generateCondor(restore=false){
 el('strategy').value=plusDesk?balancedChoice:'BOTH';
 if(!plusDesk)el('holding').value='POSITIONAL';
 load('scan',{find:true,condor:true,side:'BOTH',restore});
}
{
 el('generateCondor').onclick=()=>{generateCondor();if(plusDesk)openPlus('ranking');};
 el('resetCondor').onclick=()=>{
  for(const [key,value] of Object.entries({optimizer:'BALANCED',lots:1,gap:600,otm:4,pe:15000,ce:15000,basket:25000,per_lot:10000,
   target:7000,basis:'INR_NET_PROFIT',exit_debit:'',imbalance:.05,pe_gap:0,ce_gap:0,pe_otm:0,ce_otm:0,...movementDefaults}))el(key).value=value;
  if(!plusDesk){el('width_mode').value='AUTO';el('basis').value='INR_PER_LOT';}
  if(plusDesk){
   for(const [key,value] of Object.entries({gap:200,otm:3,target:55,basis:'PCT_MAX_NET',holding:'POSITIONAL',
    width_mode:'AUTO',exit_minutes:20,exit_days:7,selection:'OTM',min_credit:0,capture:55,cons_min:.08,cons_max:.12,high_min:.15,high_max:.22,delta_min:.10,delta_max:.18}))el(key).value=value;
  }
  el('expiry').replaceChildren();syncTarget();generateCondor();
 };
}
async function startDesk(){
 try{
  const r=await api('preferences');
  settingsRevision=r.revision;
  const s=r.settings;
  if(r.revision){
   for(const k of riskKeys)el(k).value=s.risk[k]??(k==='exit_debit'?'':el(k).value);
   el('strategy').value=s.side;el('lots').value=s.lots;
   el('basis').value=s.basis;el('target').value=s.value;el('capital').value=s.capital||'';el('stop').value=s.stop;
   el('capital').disabled=s.basis!=='PCT_ALLOCATED_CAPITAL';
   el('expiry').replaceChildren(new Option(s.expiry,s.expiry));
   note('Loaded saved preferences for this Kite profile.');
  }
  if(plusDesk){
   if(!r.revision){
    for(const [key,v] of Object.entries({otm:3,basis:'PCT_MAX_NET',target:55,width_mode:'AUTO',capture:55,cons_max:.12,high_min:.15,high_max:.22}))el(key).value=v;
   }
   el('holding').value=s.holding||'POSITIONAL';
  }
  if(!plusDesk&&!r.revision){
   el('otm').value=4;el('strategy').value='BOTH';el('basis').value='INR_PER_LOT';el('target').value=7000;
  }
  syncTarget();
  preferencesReady=true;
  // Opening the desk never writes back the strategy used by scheduled checks.
  if(!plusDesk)el('optimizer').value='BALANCED';
  if(plusDesk && r.revision && ['PE','CE'].includes(s.side)){
   await load('scan',{find:true,side:s.side,restore:true});
  }else generateCondor(!!r.revision);
 }catch(e){say('Unable to load strategy preferences. '+e.message);}
}

function spreadStrikes(c){
  return c.legs.filter(l=>l.transaction_type==='SELL').map(short=>{
   const hedge=c.legs.find(l=>l.transaction_type==='BUY'&&l.option_type===short.option_type);
   return '<div class="row"><b>SELL '+n(short.strike)+' '+short.option_type+' @ '+cash(short.price)+'</b><b>BUY '+n(hedge.strike)+' '+hedge.option_type+' @ '+cash(hedge.price)+'</b></div>';
  }).join('');
}
function renderCondors(){
 const bands=plusDesk?{CONSERVATIVE:[+val('cons_min'),+val('cons_max')],BALANCED:[+val('delta_min'),+val('delta_max')],HIGHER_CREDIT:[+val('high_min'),+val('high_max')]}:{CONSERVATIVE:[.08,.12],BALANCED:[.10,.18],HIGHER_CREDIT:[.15,.22]};
 const cards=Object.entries(bands).map(([key,[lo,hi]])=>{
  const c=key===val('optimizer')?ranked[0]:[...ranked].sort((a,b)=>Number(b.eligible)-Number(a.eligible)||Number(!!a.budget.blocks.length)-Number(!!b.budget.blocks.length)||b.profiles[key]-a.profiles[key])[0];
  if(!c)return '';
  const d=c.condor,h=d.history,g=d.greeks;
  const conflict=d.deltas.some(x=>x!=null&&(Math.abs(x)<lo||Math.abs(x)>hi));
  const history=h?'P'+h.percentile+' · '+h.count+' windows · '+h.start+' – '+h.end+' · '+h.horizon+' sessions · '+(d.sessions!==h.horizon?'Horizon mismatch · ':'')+
   (plusDesk?'Selected no-touch '+pct(100-h.touch)+' · PE touch '+pct(h.put_touch)+' · CE touch '+pct(h.call_touch)+(h.aligned?' · Outside watch levels':' · Inside watch boundary')+' · ':'')+'Candidate touch '+pct(h.touch)+' · Worst breach '+n(h.breach)+' pp · Watch no-touch '+pct(h.joint)+' · '+stamp(h.asof):'Historical alignment unavailable';
  const idx=ranked.indexOf(c);
  return '<article class="'+(key===val('optimizer')?'matched':'')+'"><strong>'+key.replace('_',' ')+' IRON CONDOR</strong>'+
   (!plusDesk&&key==='BALANCED'&&c.policy.risk.optimizer==='BALANCED'&&c.policy.risk.width_mode==='AUTO'?
    '<p>Auto widths · PE '+n(c.budget.sides.PE.width)+' pts · CE '+n(c.budget.sides.CE.width)+' pts<br>'+
    (c.eligible?'Highest eligible net premium':market.research?'Indicative net premium':'Blocked net premium')+' '+cash(c.profit)+
    ' · Max loss / lot '+cash(c.loss/c.lots)+'</p>':'')+
   (plusDesk?'<div>Profile fit '+n(c.profiles[key],1)+'/100 · '+esc(market.quality)+' · '+c.dte+' DTE</div>':'')+
   '<p>'+esc(c.expiry)+' · '+(d.sessions??'Unknown')+' sessions · '+c.lots+' lot(s) · '+esc(c.regime)+'</p>'+spreadStrikes(c)+
   metrics({'Gross premium':cash(c.credit),'Costs incl. slip':cash(c.costs),'Net maximum':cash(c.profit),'Max loss':cash(c.loss),
   'PE risk':cash(c.budget.sides.PE.loss),'CE risk':cash(c.budget.sides.CE.loss),'Margin':cash(c.margin),'Expiry POP':c.pop==null?'Unavailable':pct(c.pop),
   'Reward / risk':n(c.ratio),'Target':c.target==null?'Unknown':c.target>0&&c.profit>=c.target?'Within maximum':'TARGET NOT FEASIBLE'})+
   '<small>Target '+cash(c.target)+' · '+(c.target>0&&c.target<=c.profit?'Closing debit ≤ '+n(Math.floor(100*(c.profit-c.target)/c.legs[0].quantity)/100)+' pts':'Review income target')+
   (plusDesk?'<br>Long Δ PE / CE '+c.legs.filter(l=>l.transaction_type==='BUY').map(l=>n(l.delta,3)).join(' / '):'')+
   '<br>Short Δ PE / CE '+d.deltas.map(x=>x==null?'Unavailable':n(x,3)).join(' / ')+' · Preferred |Δ| '+lo+'–'+hi+(conflict?' · OTM / delta conflict':'')+
   (d.deltas.every(x=>x!=null)&&Math.abs(Math.abs(d.deltas[0])-Math.abs(d.deltas[1]))>c.budget.requested.imbalance?' · Delta imbalance':'')+
   (c.dte<10||market.regime==='VOLATILITY_EXPANSION'||market.regime?.startsWith('STRONG')||Object.values(c.budget.sides).some(w=>w.otm<1)?' · Watch gamma and IV risk':'')+
   (key==='HIGHER_CREDIT'?' · Higher touch risk':'')+'<br>'+esc(history)+'<br>'+
   ([g.delta,g.gamma,g.theta_per_day,g.vega_per_pp].some(x=>!Number.isFinite(x))?'Basket Greeks unavailable':'Net Δ '+n(g.delta)+' · Γ / pt '+n(g.gamma,4)+' · Θ / day '+cash(g.theta_per_day)+' · Vega / IV point '+cash(g.vega_per_pp))+'</small>'+
   '<p class="'+(c.eligible?'good':'bad')+'">'+esc(c.eligible?mode()+' review available':(market.research?'Research only':'NO TRADE')+' · '+(plusDesk?compactBlocks(c):c.blocks.join(' · ')))+'</p>'+
   (!plusDesk?'<small>Worst entry stage '+cash(c.stage_loss)+' / '+cash(c.stage_cap)+
    (c.stage_loss>c.stage_cap?' · Review narrower listed hedges or fewer lots, then save and regenerate.':'')+
    '</small><div class="bad" data-activation-note></div>':'')+
   testButton(idx)+
   '<button class="light" data-candidate="'+idx+'">View '+(plusDesk?key.replace('_',' '):'payoff')+'</button> <button data-spread="BOTH" data-index="'+idx+'" disabled>Place Order · '+mode()+'</button></article>';
 });
 const lead=ranked[0];
 const explanation=plusDesk&&lead?'<p><b>'+esc(lead.condor.regime)+' · '+(lead.eligible?mode()+' review available':market.research?'Research only · LIVE blocked':'NO TRADE')+'</b> · '+esc(val('optimizer'))+
  ' · eligible candidates first, then highest profile score · '+Object.entries(lead.components).map(([k,v])=>k+' '+n(v,1)).join(' · ')+
  '</p><small>Research score out of 100. Event evidence unavailable. Historical containment differs from expiry POP. '+esc(lead.warnings.join(' · '))+'</small>':'';
 el('ranking').innerHTML=explanation+'<h3>Condor comparison · profiles can select the same contracts</h3><div class="spreadPair">'+cards.join('')+'</div>';
 if(plusDesk){
  if(!lead)el('ranking').textContent='NO TRADE · '+(market.selection_notes?.join(' · ')||'No listed four-leg candidate');
  else el('ranking').innerHTML+='<details><summary>Ranked finalists and rejection reasons</summary>'+ranked.map((c,i)=>
   '<p><button class="light" data-candidate="'+i+'">'+c.legs.map(l=>n(l.strike)).join(' / ')+'</button> '+n(c.rank,1)+'/100 · '+esc(c.blocks.join(' · ')||'Eligible for review')+'</p>').join('')+'</details>';
 }
 if(plusDesk&&market.directional_comparison){
  const a=market.directional_comparison;
  el('ranking').insertAdjacentHTML('afterbegin','<p class="note">Strong trend · Compare '+(a.side==='PE'?'bull put':'bear call')+' spread · '+
    esc(a.symbols.join(' / '))+' · Net maximum '+cash(a.profit)+' · Loss '+cash(a.loss)+
    ' · Research only. Use the classic scanner for independent risk review.</p>');
 }
 updateSpreadButtons();
}
function manualBlock(){
 if(plusDesk)return '';
 const pause=el('pauseManual');
 return !pause||pause.disabled?'Manual entry settings unverified':pause.checked?'Manual entries paused':'';
}
function testButton(index){
 return el('testBasket')?'<button type="button" class="light" data-test-ic="'+index+'">SETUP TEST</button> ':
  '<a href="/kite-setup">Enable NIFTY+ SETUP TEST in Kite Setup</a> ';
}
function bankCondorActions(c){
 if(c.side!=='BOTH')return '';
 if(plusDesk)return metrics({'Both hedges incl. costs':cash(c.entry_outlay),
  'Worst stage / allowance':cash(c.stage_loss)+' / '+cash(c.stage_cap),
  'Configured stage limit':cash(c.configured_stage_cap),
  'Shared capacity':market.remaining==null?'Unverified':cash(market.remaining)})+
  '<div class="row">'+testButton(ranked.indexOf(c))+'</div>';
 const gap=Number.isFinite(c.margin)&&Number.isFinite(market.funds)?market.funds-c.margin:null;
 return metrics({'Trading sessions · min 21':c.entry_sessions??'Unverified',
  'Available funds':cash(market.funds),'Funds less margin':cash(gap),
  '50% margin ceiling':cash(Number.isFinite(market.margin)?market.margin/2:null),
  'Minimum equity.net':cash(Number.isFinite(c.margin)?2*c.margin:null),
  'Worst stage / cap':cash(c.stage_loss)+' / '+cash(c.stage_cap),
  'Configured stage limit':cash(c.configured_stage_cap),
  'Both hedges incl. costs':cash(c.entry_outlay),
  'PE loss / limit':cash(c.budget.sides.PE.loss)+' / '+cash(c.budget.sides.PE.limit),
  'CE loss / limit':cash(c.budget.sides.CE.loss)+' / '+cash(c.budget.sides.CE.limit)})+
  bankBlockGuide(c)+'<small>Four legs · exact hedge gaps. Margin is an estimate. Order review checks fresh depth, funds and risk.</small>'+
  '<div class="row"><button class="light" data-recheck-ic="'+ranked.indexOf(c)+'">Recheck 4 legs</button>'+
  '<button class="light" data-search-ic>Search allowed widths</button>'+
  '<button class="light" data-test-ic="'+ranked.indexOf(c)+'">SETUP TEST</button></div>'+
  '<small data-activation-note class="bad"></small>';
}
function renderSpreads(){
 if(positional){renderCondors();return;}
 const cards=['PE','CE','BOTH'].map(side=>{
  const rows=ranked.filter(c=>c.side===side);
  const c=(plusDesk&&rows.find(r=>r.id===scanMatch?.id&&r.eligible))||rows.find(r=>r.eligible)||rows[0];
  const heading='<strong>'+({PE:'PE · Bull put spread',CE:'CE · Bear call spread',BOTH:'Iron Condor · PE + CE'})[side]+'</strong>';
  if(!c)return '<article>'+heading+'<p>No priced spread for this selection.</p><button disabled>Place Order</button></article>';
  const strikes=spreadStrikes(c);
  const status=market.research?'Research only':c.eligible?'Eligible':side==='BOTH'&&!plusDesk?'Basket blocked':'No eligible spread';
  const detail=c.eligible?compareWatch(c):plusDesk?compactBlocks(c):c.blocks.join(' · ');
  const metric=metrics({[side==='BOTH'?'Combined premium':'Gross premium']:cash(c.credit),'Expiry POP':c.pop==null?'Unavailable':pct(c.pop),
   'Net profit target':cash(c.target),'Max net profit':cash(c.profit),'Max loss':cash(c.loss),'Required margin':c.margin==null?'Unavailable':cash(c.margin)});
  return '<article><div class="row">'+heading+'<b class="'+(c.eligible?'good':'bad')+'">'+status+'</b></div>'+
   '<small>'+esc(c.expiry)+' · '+c.lots+' lot(s) · '+c.legs[0].quantity+' units / leg · '+mode()+'</small>'+
   strikes+
   metric+bankCondorActions(c)+'<small>'+esc(detail)+'</small><footer><div class="row"><button class="light" data-candidate="'+ranked.indexOf(c)+'">View payoff</button>'+
   '<button data-spread="'+side+'" data-index="'+ranked.indexOf(c)+'" disabled>Place Order · '+mode()+'</button></div></footer></article>';
 });
 el('ranking').innerHTML='<h3>Best PE, CE and Iron Condor</h3><small>Target is a goal after estimated costs. POP models expiry. Order review refreshes all legs.</small>'+
  '<div class="spreadPair">'+cards.join('')+'</div>';
 updateSpreadButtons();
 showMatch();
}
function updateSpreadButtons(){
 for(const button of el('ranking').querySelectorAll('[data-spread]')){
  const c=ranked[+button.dataset.index];
  button.disabled=!!manualBlock()||!c?.eligible||market?.research||mode()==='LIVE'&&!activationReady;
  const hint=button.closest('article')?.querySelector('[data-activation-note]');
  if(hint)hint.textContent=[manualBlock(),mode()==='LIVE'&&!activationReady
    ?'LIVE activation · '+(el('activationStatus').textContent||'Checking…')+' · See LIVE activation above.':''].filter(Boolean).join(' · ');
 }
}
if(!plusDesk)for(const root of ['ranking','bestBasket'])el(root).addEventListener('click',event=>{
 const tab=event.target.closest('[data-check-tab]')?.dataset.checkTab;
 if(['bankLogsTab','bankPnlTab','bankMarketTab'].includes(tab)){
  el(tab).click();
  el('bankTabs').scrollIntoView({block:'start'});
  return;
 }
 if(event.target.closest('[data-search-ic]')){
  el('optimizer').value='BALANCED';
  el('width_mode').value='AUTO';
  generateCondor();return;
 }
});
el('ranking').addEventListener('click',event=>{
 const retry=event.target.closest('[data-recheck-ic]');
 if(retry&&!plusDesk){
  const c=ranked[+retry.dataset.recheckIc];
  if(!c||c.side!=='BOTH'||c.legs.length!==4||c.expiry!==val('expiry'))return;
  choose(c);
  if(JSON.stringify(symbols())!==JSON.stringify(c.symbols)){clearRanking();say('Contracts changed. Scan again.');return;}
  load('preview',{expiry:c.expiry,symbols:c.symbols,policy:c.policy,side:'BOTH'}).then(()=>revealDesk('bestBasket'));
  return;
 }
 const button=event.target.closest('[data-spread]');
 if(!button||button.disabled||manualBlock())return;
 const c=ranked[+button.dataset.index];
 if(!c?.eligible||c.side!==button.dataset.spread||market.research||mode()==='LIVE'&&!activationReady)return;
 configuredSelection=c.policy.configured===true;
 choose(c);
 if(c.expiry!==val('expiry')||JSON.stringify(symbols())!==JSON.stringify(c.symbols)){clearRanking();say('Contracts changed. Scan the spreads again.');return;}
 clearRanking();
 load('review',{expiry:c.expiry,symbols:c.symbols,policy:{...c.policy,auto:plusDesk?el('auto').checked:c.policy.auto}});
});


let scanMatch,matchDeadline,matchTimer;
function showMatch(){
 clearTimeout(matchTimer);
 const text=el('matchNote');
 if(plusDesk){
  renderDrivers();
  el('marketBasket').hidden=true;
  el('marketBasket').replaceChildren();
 }
 text.classList.remove('matched');
 if(positional&&!plusDesk){
  text.textContent=ranked.length?'Selected profile highlighted · review all risk checks before entry.':'';
  return;
 }
 if(!positional)el('ranking').querySelectorAll('.matched').forEach(card=>card.classList.remove('matched'));
 const message=value=>{
  text.textContent=value;
  if(plusDesk)el('marketMatch').textContent=value;
 };
 message('');
 if(!scanMatch)return;
 if(!scanMatch.id){message('WAIT · '+scanMatch.reason);return;}
 const left=matchDeadline-performance.now();
 if(left<=0){message('Quotes expired · scan again for a current match.');return;}
 matchTimer=setTimeout(showMatch,Math.ceil(left));
 if(mode()==='LIVE'&&!activationReady){message('WAIT · LIVE activation checks pending');return;}
 const index=ranked.findIndex(c=>c.id===scanMatch.id&&c.eligible);
 const card=el('ranking').querySelector('[data-index="'+index+'"]')?.closest('article');
 if(!card)return;
 if(!positional)card.classList.add('matched');
 if(plusDesk&&!positional&&!market.research)showMarketBasket(ranked[index],card.querySelector('[data-spread]'));
 text.classList.add('matched');
 const label={PE:'PE spread',CE:'CE spread',BOTH:'Iron Condor'}[ranked[index].side];
 message((plusDesk?'Best eligible · '+label+' · ':'Best directional match · ')+scanMatch.reason+' · Review required');
}
const panel=el('bankPanel');
function publishChart(m){
 if(!m)return;
 panel.contentWindow.postMessage({type:'market',frames:m.frames,spot:m.spot,session:m.session.status,
   quality:m.research?'Historical':m.quality,analysis:m.intelligence},'*');
}
window.addEventListener('message',async event=>{
 if(event.source!==panel.contentWindow||event.origin!=='null')return;
 const message=event.data;
 if(message?.type==='ready'){publishChart(market);chart();}
 if(message?.type==='fallback'){
  el('chart').closest('details').open=true;
  panel.hidden=true;panel.style.display='none';
 }
 if(message?.type==='height'&&Number.isFinite(message.height)){
  panel.style.height=Math.min(2200,Math.max(380,message.height+2))+'px';
 }
 if(message?.type!=='history'||![1,3,6,12,24,36,60].includes(message.months)||
    !['day','week'].includes(message.interval)||!Number.isSafeInteger(message.request))return;
 const epoch=generation;
 let series;
 try{
  series=await api('chart-history',{months:message.months,interval:message.interval,mode:'PAPER'});
 }catch{series={status:'History unavailable. Check Kite historical access.'};}
 if(epoch===generation)panel.contentWindow.postMessage({type:'history',request:message.request,series},'*');
});

