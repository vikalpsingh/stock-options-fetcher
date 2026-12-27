// Best-Fit is a research view. Only the existing review ticket may start an order.
const incomeModes=['BALANCED','CONSERVATIVE','OPPORTUNITY'];
let incomePrefs=null,incomeResult=null,incomeBook=null,incomeBusy=false;
const objectives={
 BALANCED:'Balance joint path safety with net reward and risk.',
 CONSERVATIVE:'Prefer higher historical protection and lower stress loss.',
 OPPORTUNITY:'Compare incremental credit with additional touch exposure.'
};
function incomeLabel(c){
 const i=c.income;
 return '<p class="incomeLabel">'+esc(i.mode)+' INCOME · '+(c.researchPick?'Research pick':'Selected basket')+
  ' · Joint no-touch '+pct(i.joint)+' · Score '+n(i.score)+'/100</p>';
}
function incomeLayout(pick,plot,history){
 const pane=document.createElement('div');
 pane.id='incomePane';
 pane.innerHTML='<h3>Best-fit iron condor</h3><div id="incomeModes" role="group" aria-label="Income research mode">'+
  incomeModes.map(k=>'<button data-income="'+k+'" disabled>'+k+'</button>').join('')+'</div>'+
  '<p id="incomeGoal">Loading research preferences…</p><div class="row"><button id="fitScan" disabled>GENERATE BEST-FIT IC</button><button class="light" id="fitCompare" disabled>COMPARE ALL MODES</button></div>'+
  '<details id="incomeOptions"><summary>Income plan, path limits and weights</summary><div class="grid">'+
  '<label>History (years)<select id="fitYears">'+[1,2,3,5].map(k=>'<option>'+k+'</option>').join('')+'</select></label>'+
  '<label>Holding sessions<select id="fitHorizon">'+[5,10,15,20].map(k=>'<option>'+k+'</option>').join('')+'</select></label>'+
  '<label>Conservative minimum %<select id="fitSafe"><option>90</option><option>95</option></select></label>'+
  '<label>Opportunity minimum %<input id="fitFloor" type="number" min="0" max="100" placeholder="Optional"></label>'+
  '<label>Planning capital ₹<input id="fitCapital" type="number"></label><label>Monthly objective ₹<input id="fitTarget" type="number"></label>'+
  '<label>Extra spot shock ±%<input id="fitShock" type="number" step=".5"></label></div>'+
  '<p>Weights in % · path, reward/risk, margin efficiency, liquidity and stress. Each row must total 100.</p>'+
  incomeModes.map(k=>'<label>'+k+'<input id="fit'+k+'" placeholder="40,30,15,15"></label>').join('')+
  '<button id="fitSave" class="light">Save research settings</button></details>'+
  '<p id="fitNote" role="status"></p><div id="fitPick"></div>';
 pick.querySelector('h2').after(pane);
 el('incomeOptions').oninput=()=>{
  resetIncome();
  if(current?.income)invalidate();
  el('fitNote').textContent='Research settings changed. Generate again.';
 };
 el('deskBoard').insertAdjacentHTML('beforebegin','<details id="incomePlan"><summary>Monthly income plan</summary><div id="incomeTotals"></div><small>Planning only. Closed net uses estimated costs. Open MTM is separate. No income quota.</small></details>');
 plot.querySelector('#levelKey').after(Object.assign(document.createElement('div'),{id:'incomeAdvice'}));
 el('deskBoard').insertAdjacentHTML('afterend','<details id="incomeComparison" hidden><summary>Compare all modes · one market snapshot</summary><div id="fitTable"></div></details>');
 history.insertAdjacentHTML('afterbegin','<section id="modeStats"></section>');
 el('fitScan').onclick=()=>runIncome();
 el('fitCompare').onclick=()=>runIncome(null,true);
 el('fitSave').onclick=()=>runIncome(null,false,true);
 for(const b of pane.querySelectorAll('[data-income]'))b.onclick=()=>runIncome(b.dataset.income);
 api('income-settings').then(r=>{incomePrefs=r;populateIncome();}).catch(e=>el('incomeGoal').textContent=e.message);
}
function populateIncome(){
 const p=incomePrefs.settings;
 for(const [key,v] of Object.entries({Years:p.years,Horizon:p.horizon,Safe:p.conservative,Floor:p.opportunity,Capital:p.capital,Target:p.target,Shock:p.shock,...p.weights}))el('fit'+key).value=v??'';
 for(const b of el('incomeModes').children){
  b.setAttribute('aria-pressed',String(b.dataset.income===p.mode));b.disabled=false;
 }
 el('fitScan').disabled=el('fitCompare').disabled=false;
 const floor=p.mode==='BALANCED'?80:p.mode==='CONSERVATIVE'?p.conservative:p.opportunity;
 el('incomeGoal').textContent=objectives[p.mode]+' '+(floor?'Joint ≥ '+floor+'%':'Report joint frequency')+' · '+p.horizon+' sessions.';
 updateIncomePlan();
}
function resetIncome(){
 incomeResult=null;
 if(!el('fitPick'))return;
 el('fitPick').replaceChildren();el('fitNote').textContent='';el('incomeAdvice').textContent='';
 el('incomeComparison').hidden=true;
}
async function runIncome(next,compare=false,saveOnly=false){
 if(!incomePrefs||incomeBusy||!preferencesReady||el('ticket').open)return;
 incomeBusy=true;
 const revisionAtStart=revision;
 const p=incomePrefs.settings;
 const settings={mode:next||p.mode,years:+val('fitYears'),horizon:+val('fitHorizon'),conservative:+val('fitSafe'),
  opportunity:val('fitFloor')===''?null:+val('fitFloor'),capital:+val('fitCapital'),target:+val('fitTarget'),shock:+val('fitShock'),
  weights:Object.fromEntries(incomeModes.map(k=>[k,val('fit'+k).split(',').map(Number)]))};
 try{
  el('incomePane').setAttribute('aria-busy','true');
  if(Object.keys(settings).some(k=>k==='weights'
      ?incomeModes.some(name=>JSON.stringify(settings.weights[name])!==JSON.stringify(p.weights[name]))
      :settings[k]!==p[k])){
   incomePrefs=await api('income-settings',{save:{revision:incomePrefs.revision,settings}});
   populateIncome();
  }
  if(revisionAtStart!==revision)return;
  resetIncome();
  if(saveOnly){invalidate();el('fitNote').textContent='Research settings saved. Generate again.';return;}
  if(el('serialEntry').checked){invalidate();el('fitNote').textContent='Turn off optimized sequential entry to use Best-Fit hedge-first review.';return;}
  el('strategy').value='BOTH';el('holding').value='POSITIONAL';
  el('incomeComparison').open=compare;
  el('fitNote').textContent='Checking listed strikes, joint paths and stage risk…';
  await load('scan',{find:true,condor:true,side:'BOTH',best_fit:true,premium_comparisons:false});
  if(!incomeResult)el('fitNote').textContent=el('message').textContent;
 }catch(e){el('fitNote').textContent=e.message;}
 finally{incomeBusy=false;el('incomePane').removeAttribute('aria-busy');}
}
function displayIncome(result){
 incomeResult=result;
 const p=result.settings,selected=result.winners[p.mode];
 if(market.condor_history)showStudy(market.condor_history);
 const hint=market.regime==='SIDEWAYS'?'Range-bound · research Balanced.':market.regime?.includes('STRONG')?'Strong direction · compare a protected directional spread or no trade.':'Uncertain conditions · consider Conservative or no trade.';
 el('incomeAdvice').textContent='Advisory · '+hint+' Mode stays '+p.mode+'.';
 el('fitNote').textContent=result.verified+' margin checks · '+p.horizon+' sessions · '+(result.limited?'Limited broker shortlist. ':'')+'Historical paths are not option POP.';
 const reasons=k=>Object.keys(result.reasons[k]).join(' · ')||'No verified candidate';
 const rows=[
  ['Short PE / CE',c=>['PE','CE'].map(k=>n(c.budget.sides[k].short)).join(' / ')],
  ['PE / CE OTM',c=>pct(c.income.pe_otm)+' / '+pct(c.income.ce_otm)],
  ['PE / CE widths',c=>['PE','CE'].map(k=>n(c.budget.sides[k].width)).join(' / ')],
  ['PE / CE no-touch',c=>pct(c.income.pe_safe)+' / '+pct(c.income.ce_safe)],
  ['Joint no-touch',c=>pct(c.income.joint)],['Gross credit',c=>cash(c.credit)],['Net credit / max profit',c=>cash(c.profit)],
  ['Max expiry loss',c=>cash(c.loss)],['Worst stage',c=>cash(c.stage_loss)],['Peak margin',c=>cash(c.margin)],['Final margin',c=>cash(c.final_margin)],['Estimated immediate exit P&L',c=>cash(c.income.liquidation_net)],
  ['Reward/risk',c=>n(c.ratio)],['Stress loss',c=>cash(c.income.stress.loss)],['Research score',c=>n(c.income.score)+'/100']
 ];
 const winners=incomeModes.map(k=>result.winners[k]);
 const b=winners[0],o=winners[2];
 const delta=b&&o?'<p>Opportunity minus Balanced · Net '+cash(o.profit-b.profit)+' · Historical touch '+n(b.income.joint-o.income.joint)+' pp · Max loss '+cash(o.loss-b.loss)+' · Margin '+cash(o.margin-b.margin)+' · Reward/risk '+n(o.ratio-b.ratio)+' · Stress loss '+cash(o.income.stress.loss)+'. Touch frequency is not loss probability.</p>':'';
 el('fitTable').innerHTML=table(['Metric',...incomeModes],[
  ['Eligibility',...winners.map(c=>c?'Eligible for review':'NO TRADE')],
  ...rows.map(([name,f])=>[name,...winners.map(c=>c?esc(f(c)):'—')]),
  ['Selection',...incomeModes.map(k=>result.winners[k]?'<button data-fit="'+k+'">Select '+k+' basket</button>':'<details><summary>Why no trade?</summary>'+esc(reasons(k))+'</details>')]
 ])+delta+'<details><summary>PATH-ONLY VALIDATION · purged walk-forward</summary><p>Expanding training history, non-overlapping decisions. Threshold-based strike distances only. No historical premium or options P&amp;L claims.</p>'+
 table(['Mode','Samples','In-sample joint','Observed joint','Mean PE / CE distance'],Object.entries(result.walk).map(([k,w])=>[k,w.count,pct(w.forecast),pct(w.realized),pct(w.pe)+' / '+pct(w.ce)]))+'</details>';
 el('incomeComparison').hidden=false;
 el('fitTable').onclick=e=>{if(e.target.dataset.fit)selectIncome(e.target.dataset.fit);};
 el('fitPick').innerHTML=selected?'<button id="selectFit">SELECT BASKET</button>'+incomeEvidence(selected):'<strong class="bad">NO TRADE · '+esc(p.mode)+'</strong><p>'+esc(reasons(p.mode))+'</p>';
 if(selected){
  el('selectFit').onclick=()=>selectIncome(p.mode);
  strikes();choose(selected);show({...selected,researchPick:true},'Research pick');
 }else{
  el('bestBasket').textContent='No verified Best-Fit basket. Compare modes or refresh the market.';
  chart();
 }
 el('decision').textContent=p.mode+' INCOME · '+(selected?'Research pick':'NO TRADE');
 say(el('decision').textContent+' · '+stamp(market.asof));
 updateIncomePlan();
}
async function selectIncome(name){
 const c=incomeResult?.winners[name];
 if(!c||incomeBusy||el('ticket').open)return;
 incomeBusy=true;
 try{
  if(name!==incomePrefs.settings.mode){
   incomePrefs=await api('income-settings',{save:{revision:incomePrefs.revision,settings:{...incomePrefs.settings,mode:name}}});
   populateIncome();
  }
  el('fitPick').innerHTML=incomeEvidence(c);
  await load('preview',{policy:c.policy,symbols:c.symbols,expiry:c.expiry,side:'BOTH',quick:true});
  if(current?.income)el('bestBasket').scrollIntoView({block:'center'});
 }catch(e){el('fitNote').textContent=e.message;}
 finally{incomeBusy=false;}
}
function incomeEvidence(c){
 const i=c.income;
 return metrics({'Joint path':pct(i.joint),'Net credit':cash(c.profit),'Reward/risk':n(c.ratio),'Stress loss':cash(i.stress.loss)})+
 '<details><summary>Score '+n(i.score)+' / 100 · '+i.windows+' paths · '+esc(i.quality)+'</summary><p>Highest weighted score among verified candidates. Research ranking only.</p>'+
 table(['Component','Points','Weight'],Object.entries(i.parts).map(([k,v],j)=>[esc(k),n(v),j<4?pct(i.weights[j]):'½ resilience']))+
 '<p>Instantaneous modeled MTM after estimated costs. Columns add IV percentage points. This is separate from expiry loss and current MTM.</p>'+
 table(['Spot Δ','IV','+2','+5','+10'],i.stress.rows.map(([delta,...values])=>[n(delta),...values.map(cash)]))+'</details>';
}
function updateIncomePlan(){
 if(!incomePrefs||!el('incomePlan'))return;
 const p=incomePrefs.settings,h=incomeBook?.mode===mode()?incomeBook:null;
 const total=k=>h&&h.active.every(x=>Number.isFinite(x[k]))?h.active.reduce((a,x)=>a+x[k],0):null;
 el('incomePlan').querySelector('summary').textContent=mode()+' · Monthly plan '+cash(p.target)+' / '+cash(p.capital)+' · '+pct(p.target/p.capital*100)+' · Closed net '+cash(h?.net);
 el('incomeTotals').innerHTML=metrics({'Closed net':cash(h?.net),'Open gross MTM':cash(total('unrealized')),'Target remaining':h?cash(Math.max(0,p.target-h.net)):'—','Basket margin at entry':cash(total('margin')),'Kite balance':cash(market?.funds),'Open index risk':cash(market?.risk),'Remaining risk':cash(market?.remaining)});
}
function incomeHistory(h,active){
 incomeBook={mode:mode(),net:h.monthly_net,active:active.filter(r=>r.state!=='CLOSED')};
 updateIncomePlan();
 if(!el('modeStats'))return;
 el('modeStats').innerHTML='<h3>'+mode()+' · Income mode history</h3><small>Closed baskets with fills · estimated costs · sampled touches only. Test setups excluded.</small>'+
 table(['Mode','N','Net','Win %','Avg win','Avg loss','Expectancy','PF','Drawdown','Mean ROM','Mean minutes','Mean credit','Entry slippage','Incomplete','Joint at entry','Observed hits','Regimes / exits'],
 Object.entries(h.income_modes||{}).map(([k,x])=>[k,x.count,cash(x.net),pct(x.win_rate),cash(x.avg_win),cash(x.avg_loss),cash(x.expectancy),n(x.profit_factor),cash(x.drawdown),pct(x.rom),n(x.minutes),cash(x.credit),cash(x.execution_slippage),pct(x.incomplete),pct(x.joint),n(x.observed_hits),esc(x.count?JSON.stringify([x.regimes,x.reasons]):'—')]));
}

