// Presentation only. Review, fills and exit authority stay with the server.
function settlementCoverage(c,d){
 if(!d.settlements?.length)return ' · Expiry coverage unavailable';
 const prices=d.settlements.map(r=>c.spot*(1+r/100));
 const inside=limits=>pct(100*prices.filter(p=>p>limits[0]&&p<limits[1]).length/prices.length);
 const shorts=c.legs.filter(l=>l.transaction_type==='SELL');
 const bounds=[shorts.find(l=>l.option_type==='PE')?.strike??-Infinity,shorts.find(l=>l.option_type==='CE')?.strike??Infinity];
 const roots=[...c.roots].sort((a,b)=>a-b);
 if(roots.length===1&&shorts.length===1)bounds[0]===-Infinity?roots.unshift(-Infinity):roots.push(Infinity);
 return ' · Historical settlement ('+d.expiry_sessions+' sessions, '+prices.length+' windows) inside shorts '+inside(bounds)+
  ' · Inside breakevens '+(roots.length===2?inside(roots):'unavailable')+' · Not model POP or realized wins';
}
function chartBoard(trade,section){
 const board=document.createElement('div');
 board.id='deskBoard';
 board.innerHTML='<section id="deskPlot"><div class="row"><h2>'+(plusDesk?'NIFTY 50':'BANKNIFTY')+' · Completed candles</h2><button class="light" id="deskExpand">Fullscreen</button></div>'+
  '<div class="row" id="layers"></div><div id="levelKey"></div></section><section id="deskPick"><h2>Build a basket</h2></section>';
 trade.prepend(board);
 const plot=el('deskPlot'),pick=el('deskPick');
 for(const name of ['Selected','Active','Watch','Expected','Support','VWAP','Breakevens']){
  el('layers').insertAdjacentHTML('beforeend','<label><input type="checkbox" '+(['Active','Expected'].includes(name)?'':'checked')+' id="layer'+name+'">'+name+'</label>');
  el('layer'+name).onchange=chart;
 }
 plot.insertBefore(panel,el('levelKey'));
 const fallback=el('chart').closest('details');
 plot.append(fallback,el('movement'),section('payoff'));
 el('deskExpand').onclick=async()=>{
  if(document.fullscreenElement)await document.exitFullscreen();
  else try{await plot.requestFullscreen();}catch{plot.classList.toggle('largePlot');}
 };
 el('active').addEventListener('click',event=>{
  const id=event.target.dataset.plotBasket;
  if(!id)return;
  focusBasket=id;
  el('layerSelected').checked=false;el('layerActive').checked=true;
  if(plusDesk)openPlus("bankPanel");else bankView(false);chart();plot.scrollIntoView({block:'start'});
 });
 el('layerActive').onchange=()=>{focusBasket=null;chart();};
 return {plot,pick};
}
function bankLayout(){
 const trade=el('bankTrading'),settings=el('bankSettings'),control=el('configuration');
 const section=id=>el(id).closest('section');
 function fold(id,title,...nodes){
  const holder=document.createElement('details');
  holder.id=id;
  holder.innerHTML='<summary>'+title+'</summary>';
  holder.append(...nodes);
  return holder;
 }
 const header=el('mode').closest('.row');
 header.id='deskHeader';
 header.querySelector('h1').insertAdjacentHTML('afterend','<strong id="bankPulse">Awaiting market data</strong>');
 settings.append(fold('automationSettings','Manual entry and scheduled checks',section('autoEntry'),section('startChecks')),
  fold('diagnostics','LIVE activation and diagnostics',section('checkLive'),el('steps')),fold('discipline','Trading plan and reminders',el('tradeFocus')));
 el('bankSettingsTab').onclick=()=>{
  settings.hidden=!settings.hidden;
  el('bankSettingsTab').setAttribute('aria-expanded',String(!settings.hidden));
 };
 const history=section('journal');
 history.id='bankHistory';history.hidden=true;trade.after(history);
 el('bankHistoryTab').onclick=()=>bankView(false,false,false,true);
 const {plot,pick}=chartBoard(trade,section);
 const row=control.querySelector('.row');
 for(const extra of Array.from(row.querySelectorAll('small')).slice(1))extra.remove();
 row.querySelector('small').textContent='Hard limits · ₹10,000 per lot / ₹25,000 total · >20 sessions and ≤45 calendar days';
 el('generateCondor').textContent='GENERATE BEST BASKET';
 el('generateCondor').onclick=()=>chosenSide()==='BOTH'?generateCondor():load('scan',{find:true,side:chosenSide()});
 const advanced=fold('advancedScan','Advanced configuration and scanners',...Array.from(control.children).slice(4));
 control.append(advanced);
 const common=document.createElement('div');
 common.className='grid';
 common.append(el('otm').parentElement,el('gap').parentElement);
 advanced.before(common);
 control.querySelector('h3').hidden=true;
 pick.append(control,el('configNote'),section('bestBasket'));
 incomeLayout(pick,plot,history);
 pick.prepend(el('decision'));
 plot.querySelector('.row').insertAdjacentHTML('afterend','<details id="deskEvidence"><summary>Direction and confirmation</summary><div id="deskSignal"></div></details>');
 advanced.append(el('resetCondor'));
 // Keep the selected preview above the comparison list at all widths.
 const options=el('premiumChoices');
 const alternativeHost=document.createElement('section');
 alternativeHost.append(options);
 trade.append(alternativeHost);
 const actions=document.createElement('div');
 actions.className='row';
 for(const [side,label] of [['PE','PE spread'],['CE','CE spread'],['BOTH','Balanced condor']]){
  const button=document.createElement('button');
  button.className='light';button.textContent=label;
  button.onclick=()=>{
   el('strategy').value=side;
   if(side==='BOTH'){el('optimizer').value='BALANCED';el('optimizer').onchange();}
   else load('scan',{find:true,side});
  };
  actions.append(button);
 }
 row.after(actions);
 advanced.append(el('rescan'));
 el('matchNote').previousElementSibling?.matches('.row')&&el('matchNote').previousElementSibling.remove();
 const note=el('serialEntry').closest('label').nextElementSibling;
 note.hidden=true;
 el('serialEntry').addEventListener('change',()=>{note.hidden=!el('serialEntry').checked;});
 el('bestBasket').after(el('comparison'));
 const plan=el('matchNote').previousElementSibling;
 if(plan?.classList.contains('note'))advanced.append(plan);
 el('deskExpand').textContent='Expand chart';
 const management=el('bankManagement');
 const managed=document.createElement('div');
 for(const id of ['modeHeading','bankPair','pairSummary','bankFeedback','active']){
  const node=el(id);
  managed.append(id==='bankPair'?node.closest('.row'):node);
 }
 management.querySelector('div').after(managed);
 el('bankInventory').before(el('bankWhole'));
 const selector=section('ranking');
 selector.querySelector('h2').textContent='Compare alternatives';
 selector.append(fold('manualLegs','Manual strikes and PAPER exit settings',el('controls'),el('preview').parentElement));
 trade.append(selector,fold('riskDetails','Costs, risk and execution checks',section('risk')),
  fold('evidenceDetails','Market snapshot and technical evidence',section('overview')));
 el('review').hidden=true;
 el('recalc').textContent='Recalculate historical movement';
 settings.insertAdjacentHTML('beforeend','<label>Straddle move coefficient<input id="moveFactor" type="number" value="0.8" min="0.01" step="0.01"></label>');
 el('moveFactor').onchange=chart;
 const profile=el('optimizer').onchange;
 el('optimizer').onchange=()=>{
  const [otm,p]=({BALANCED:[4,90],CONSERVATIVE:[5,95],HIGHER_CREDIT:[3,80]})[val('optimizer')];
  el('otm').value=otm;el('percentile').value=p;
  profile();
 };
}
let focusBasket=null;
function activeLevels(){
 const lines=[];
 if(!el('layerActive').checked)return lines;
 for(const row of bankRows){
  if((focusBasket&&row.id!==focusBasket)||row.state==='CLOSED')continue;
  for(const l of row.strikes||[])lines.push([l.strike,mode()+' '+l.side+' '+l.kind,'#9463cd']);
  if(focusBasket){
   for(const p of row.profile?.roots||[])lines.push([p,'Active BE','#e5a646']);
   if(row.entry_spot)lines.push([row.entry_spot,'Entry ref.','#599aba']);
  }
 }
 return lines;
}
function bankLayers(levels){
 if(plusDesk)alignment(current);
 const enabled=k=>el('layer'+k).checked;
 const lines=[],key=[];
 function add(price,title,color,style=2){
  if(Number.isFinite(price))lines.push({price,title,color,lineStyle:style});
 }
 // The shared chart already draws the current spot line.
 for(const [price,title,color] of levels){
  if(/^(BUY|SELL|Breakeven|Spot)/.test(title))continue;
  add(price,title,color);
 }
 if(enabled('Active')){
  const r=bankRows.find(row=>row.id===focusBasket);
  if(r)key.push(esc(mode()+' · '+r.id+' · '+r.expiry+' · Review '+stamp(r.opened)+' · Entry reference '+n(r.entry_spot)));
 }
 if(enabled('Expected')){
  const days=market.condor_sessions??market.sessions??(watchLevels().length?study.expiry_sessions:null);
  const coefficient=Number(val('moveFactor'));
  const b=days>0&&market.straddle>0&&coefficient>0?market.straddle/(coefficient*Math.sqrt(days)):null;
  for(const [name,move] of [['ATM IV',market.iv>0?market.spot*market.iv/100/Math.sqrt(252):null],[plusDesk?'Straddle ask approximation':'Straddle approximation',b]]){
   const h=watchLevels().length?study.horizon:null;
   key.push(esc(name+' · daily ±'+n(move)+' · study ±'+n(move&&h?move*Math.sqrt(h):null)+' · expiry ±'+n(move&&days?move*Math.sqrt(days):null)));
   if(move>0)for(const f of [-1,-.55,.55,1])add(market.spot+move*f,name+' '+(f>0?'U':'L')+(Math.abs(f)===1?2:1),'#d3a6fc',1);
  }
 }
 let zones=null;
 if(enabled('Selected')&&current){
  if(current.income)key.push(incomeLabel(current));
  for(const leg of current.legs){
   const put=leg.option_type==='PE',buy=leg.transaction_type==='BUY',title=leg.transaction_type+' '+leg.option_type;
   const color=buy?'#579df2':put?'#14ad82':'#ec525b';
   add(leg.strike,title,color,buy?2:0);
   const distance=leg.strike-current.spot,pc=100*distance/current.spot;
   const touch=watchLevels().length?100*study.windows.filter(w=>w[put?1:0]>=(put?-pc:pc)).length/study.count:null;
   const watch=watchLevels().length?study.levels[leg.option_type]:null;
   const offset=watch?leg.strike-(watch.strike??watch.reference):null;
   key.push('<span style="border-color:'+color+'">'+esc(title+' '+n(leg.strike)+' · '+n(distance)+' pts ('+pct(pc)+') · Δ '+n(leg.delta,3)+' · '+cash(leg.price)+' · Touch '+pct(touch)+(plusDesk?' · Watch gap '+n(offset):''))+'</span>');
  }
  if(enabled("Breakevens"))for(const p of current.roots)add(p,'Breakeven','#f7b95f',1);
  if(current.legs.length===4&&current.roots.length===2){
   zones=[...current.legs.map(l=>l.strike),...current.roots].sort((a,b)=>a-b);
   key.push('Expiry only · green maximum profit, teal inside breakevens, red beyond hedges. Intraday MTM can differ.');
  }
 }
 el('levelKey').innerHTML=key.join(' ');
 panel.contentWindow.postMessage({type:'layers',lines,zones},'*');
}
if(plusDesk)plusLayout();else bankLayout();
function bankExitText(id,wing){
 const r=bankRows.find(row=>row.id===id);
 if(!r)return '';
 const legs=r.strikes.filter(l=>!wing||l.kind===wing).sort((a,b)=>a.qty-b.qty);
 return mode()+' · '+id+' · '+r.expiry+'\n'+legs.map(l=>(l.qty<0?'BUY ':'SELL ')+Math.abs(l.qty)+' '+l.symbol+
  ' · estimated '+cash(r.prices?.[l.symbol])).join('\n')+'\nBasket net '+cash(r.net)+' · Max loss before exit '+cash(r.profile?.loss)+'\n';
}
function bankMonitorCard(r){
 if(!r.strikes?.length)return '';
 const debit=r.strikes.every(l=>Number.isFinite(r.prices?.[l.symbol]))?
  -r.strikes.reduce((sum,l)=>sum+l.qty*r.prices[l.symbol],0):null;
 const capture=r.profile?.peak>0&&Number.isFinite(r.net)?100*r.net/r.profile.peak:null;
 const action=r.state!=='OPEN'||!r.covered||capture===null?'Review risk and reconcile fills':
  r.stop>0&&r.net<=-r.stop?'Review basket close · stop reached':
  r.holding==='POSITIONAL'&&r.dte<=(r.exit_days||7)?'Review basket close · time window':
  capture>=55?'Review profit booking · ≥55% captured':'Monitor · no stop or profit signal';
 return metrics({'Entry lots':r.lots??'—','LIMIT close debit estimate':cash(debit),'Expiry peak':cash(r.profile?.peak),'Profit captured':pct(capture)})+
  '<p>'+esc(action)+' · Advisory only</p><button class="light" data-plot-basket="'+esc(r.id)+'">View on chart</button>';
}
