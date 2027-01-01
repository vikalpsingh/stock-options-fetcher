'use strict';
const el=id=>document.getElementById(id), val=id=>el(id).value;
const esc=s=>String(s??'—').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const n=(x,d=2)=>Number.isFinite(x)?x.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const cash=x=>Number.isFinite(x)?'₹'+n(x):'—';
const pct=x=>Number.isFinite(x)?n(x)+'%':'—';
const stamp=t=>t?new Date(t).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})+' IST':'—';
const table=(head,rows)=>'<div class="scroll"><table><thead><tr>'+head.map(k=>'<th>'+esc(k)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const metrics=data=>'<div class="metrics">'+Object.entries(data).map(([k,v])=>'<div>'+esc(k)+'<b>'+esc(v)+'</b></div>').join('')+'</div>';
const say=s=>el('message').textContent=s;
const options=(id,rows,preferred)=>{const x=el(id),v=preferred||x.value;x.replaceChildren(...rows.map(([k,label])=>new Option(label,k)));if(rows.some(([k])=>k===v))x.value=v;};
let market,current,ranked=[],revision=0,ticket=null,timer,lastScan;
// The injected scripts register callbacks that use api() and mode().
let generation=0,activationReady=false;
const loadingBadge=el('bnLoading'), pendingLoads=new Map();
const loadingLabels={
 preferences:'Loading strategy settings…', activation:'Checking LIVE readiness…',
 scan:'Comparing baskets…', preview:'Refreshing quotes and risk…', review:'Checking order details…',
 'chart-history':'Loading chart history…', movement:'Calculating historical movement…',
 advisor:'Analyzing market data…', replay:'Running historical replay…', mtm:'Refreshing positions and P&L…'
};
function showLoading(){
 if(!loadingBadge)return;
 loadingBadge.hidden=!pendingLoads.size;
 if(pendingLoads.size){
  const label=Array.from(pendingLoads.values()).at(-1);
  if(loadingBadge.textContent!==label)loadingBadge.textContent=label;
 }
}
const mode=()=>val('mode');
el('mode').value='PAPER';
/* quick */
/* guide */
/* strategy */
function updateReview(){
 showMatch();
 updateSpreadButtons();
 el('review').disabled=!!current?.researchPick||!!manualBlock()||!current?.eligible||(mode()==='LIVE'&&!activationReady);
 if(el('placeBasket'))el('placeBasket').disabled=el('review').disabled;
}
async function api(action,data={}){
 const label=action==='preferences'&&data.save?'Saving strategy settings…':loadingLabels[action];
 if(!loadingBadge||!label)return requestData(action,data);
 const key=Symbol(action);
 pendingLoads.set(key,label);
 showLoading();
 try{return await requestData(action,data);}
 finally{pendingLoads.delete(key);showLoading();}
}
async function requestData(action,data){
 const epoch=generation;
 const response=await fetch('/banknifty/'+action,{method:'POST',body:new URLSearchParams({payload:JSON.stringify({...data,mode:action==='dry-run'?'TEST':mode(),account:document.querySelector('main').dataset.profile})})});
 const result=await response.json();
 if(epoch!==generation)throw Error('Execution mode changed. Refresh the selected mode.');
 if(!response.ok||result.error)throw Error(result.error||'Request failed');
 return result;
}
function policy(){
 return {...(positional?{positional:true}:{}),...(!plusDesk&&positional&&el('serialEntry')?.checked?{serial:true}:{}),revision:settingsRevision,risk:riskInputs(),configured:configuredSelection,manual_trend:el('manualTrend').checked,holding:val('holding'),basis:val('basis'),value:+val('target'),stop:+val('stop'),capital:+val('capital'),lots:+val('lots'),auto:el('auto').checked};
}
function symbols(){
 return ['p','c'].filter(x=>chosenSide()==='BOTH'||val('strategy')===x.toUpperCase()+'E').flatMap(x=>[val(x+'h'),val(x+'s')]);
}
function strikes(){
 const items=Object.values(market.chain);
 for(const x of ['p','c']){
  const kind=x.toUpperCase()+'E',sign=x==='p'?-1:1;
  const list=items.filter(r=>r.instrument_type===kind&&sign*(r.strike-market.spot)>0).sort((a,b)=>sign*(a.strike-b.strike));
  options(x+'s',list.map(r=>[r.tradingsymbol,n(r.strike)+' '+kind]));
  const short=market.chain[val(x+'s')];
  options(x+'h',short?list.filter(r=>(plusDesk?[100,150,200,250,300,400,500]:[100,200,300,400,500,600,700,800,900]).includes((r.strike-short.strike)*sign)&&r.lot_size===short.lot_size).map(r=>[r.tradingsymbol,n(r.strike)+' · '+Math.abs(r.strike-short.strike)+' pts']):[]);
  for(const role of ['s','h'])el(x+role).parentElement.hidden=![kind,'BOTH'].includes(chosenSide());
 }
 el('capital').disabled=val('basis')!=='PCT_ALLOCATED_CAPITAL';
}
function choose(c){
 el('strategy').value=plusDesk&&c.condor?balancedChoice:c.side;
 for(const l of c.legs)el(l.option_type[0].toLowerCase()+(l.transaction_type==='BUY'?'h':'s')).value=l.tradingsymbol;
 strikes();
 for(const l of c.legs)if(l.transaction_type==='BUY')el(l.option_type[0].toLowerCase()+'h').value=l.tradingsymbol;
}
function comparison(rows){
 return '<div class="choices">'+rows.map(c=>'<article><div class="row"><button class="light" data-candidate="'+ranked.indexOf(c)+'">'+
  esc(c.side==='BOTH'?'Iron condor':c.side==='PE'?'Bull put':'Bear call')+'</button><b>'+n(c.score,1)+'/100 · '+(c.aligned?'Aligned':'Review')+'</b></div>'+
  '<small>'+esc(c.expiry)+' · '+c.dte+' DTE · '+(market.research?'Research only':c.eligible?'Eligible for '+mode()+' review':'Blocked')+'</small><p>'+
  c.legs.map(l=>esc(l.transaction_type+' '+l.strike+l.option_type)).join(' · ')+'</p>'+
  '<p>Gross '+cash(c.credit)+' − costs '+cash(c.costs)+' = <b>'+cash(c.profit)+'</b><br>Max loss '+cash(c.loss)+' · R/R '+n(c.ratio)+
  (perLot()?'<br>Net maximum / lot '+cash(c.profit/c.lots)+' · Loss / lot '+cash(c.loss/c.lots)+' · '+(c.profit>=c.target?'Target within maximum':'Target unreachable'):'')+
  '<br>Margin '+cash(c.margin)+' · Net target '+cash(c.target)+'</p><small>'+esc(compareWatch(c))+'</small><p class="bad">'+esc(c.blocks[0]||'')+'</p></article>').join('')+'</div>';
}
function frameRow([key,row]){
 const v=row.values;
 return [esc(key),esc(row.bias),esc(v.price_structure),...[v.EMA20,v.EMA50,v.EMA200,v.RSI14,v.adx14,v.plus_di,v.minus_di,v.ATR14,v.ER5,v.er10].map(x=>n(x)),esc(stamp(row.asof))];
}
let weekendPositions=[];
function refreshWeekendPositions(){
 el('active').querySelectorAll('[data-weekend]').forEach(box=>{
  const legs=weekendPositions[Number(box.dataset.weekend)];
  box.innerHTML=legs?weekendPanel(market?.weekend,legs,'Remaining open legs'):'';
 });
}
function weekendPanel(data,legs,scope){
 if(!legs.length)return '';
 const title='<strong>Weekend theta · '+esc(scope)+'</strong>';
 const rows=legs.map(l=>data?.units?.[l.symbol]);
 if(!data||rows.some((r,i)=>!r||!Number.isFinite(legs[i].qty))){
  return '<div class="weekendRisk">'+title+'<br><small>Unavailable · check session dates, quotes and expiry through reopening. Refresh market for updated estimates.</small></div>';
 }
 const values=data.shocks.map((_,i)=>rows.reduce((v,r,j)=>v+r.values[i]*legs[j].qty,0));
 const label=t=>new Date(t).toLocaleString('en-IN',{weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Kolkata'});
 const cells=data.shocks.map((gap,i)=>{
  const value=values[i];
  return '<div class="'+(gap===0?'thetaBase':'')+'"><small>'+(gap===0?'Flat · theta':(gap<0?'Gap down ':'Gap up +')+gap+'%')+
   '</small><b class="'+(value<0?'bad':'good')+'">'+(value>0?'+':'')+cash(value)+'</b><small>'+n(data.spot*(1+gap/100))+' pts</small></div>';
 });
 return '<div class="weekendRisk">'+title+' · '+label(data.start)+' → '+label(data.end)+' IST'+
  '<div class="metrics">'+cells.join('')+'</div><small>Estimated change from modeled close, before costs. Fixed IV · spot held at '+n(data.spot)+' until close · '+stamp(data.asof)+
  (rows.some(r=>r.proxy)?' · Spot used for missing forwards':'')+(rows.some(r=>r.last)?' · Last traded prices':'')+'. Refresh market to update. Actual reopening P&amp;L may differ.</small></div>';
}
function showMarket(m){
 // Use the exchange session date, never the last quote or the browser's local day.
 const sessionDay=m.session.open_time?new Date(m.session.session_date+'T00:00:00Z').getUTCDay():null;
 for(const [id,day] of [['entryDay',4],['thetaDay',5]]){
  if(sessionDay===day)el(id).setAttribute('aria-current','day');
  else el(id).removeAttribute('aria-current');
 }
 publishChart(m);
 if(!plusDesk)bankDirection(m);
 market=m;refreshWeekendPositions();stage(0,m.quality==='LIVE'?'COMPLETE':'NEEDS REVIEW');
 el('researchNote').hidden=!m.research;
 el('activationDetails').open=!m.research;
 el('scan').textContent=m.research?'Classic research scan':'Classic scanner';
 if(m.research){
  el('researchNote').textContent='Research only · '+m.session.reason+' · '+m.session.last_trading_date+
   ' prices. '+(m.cached?'Saved snapshot · '+stamp(m.asof)+'. ':'')+'No LIVE setup or approval needed to compare baskets. Historical depth or last-traded prices are indicative. Refresh in the next session for executable prices and margin.';
 }
 el('liveNotice').hidden=(m.research||mode()!=='LIVE')&&!m.live_count;
 el('liveNotice').textContent=mode()==='LIVE'?(plusDesk&&!el('auto').checked?'MANUAL EXIT REQUIRED · Verify pending orders in Kite.':'MANUAL EXIT REQUIRED · LIVE · Real Kite orders. Profit and stop levels are advisory. Verify pending orders before leaving.'):'Active LIVE basket detected. Switch to LIVE to reconcile positions.';
 options('expiry',Object.entries(m.dates).map(([k,d])=>[k,k+' · '+d+' DTE']),m.expiry);
 el('overview').innerHTML=metrics({'Quote quality':m.research?'PREVIOUS CLOSE':m.quality,'Spot age':m.spot_time?n((Date.parse(m.asof)-Date.parse(m.spot_time))/1000)+' s':'Missing','15m / hourly / daily':['15minute','60minute','day'].map(k=>m.frames[k]?.bias||'Missing').join(' / '),'NIFTY BANK':n(m.spot)+' · '+pct(m.change),Futures:n(m.future),Regime:m.regime,'15m ADX':n(m.frames['15minute']?.values.adx14),'ATM IV':pct(m.iv),'Daily ±':n(m.daily),'Expiry ±':n(m.move),'Index risk':cash(m.risk),'Remaining':cash(m.remaining),Session:m.session.reason,Quotes:m.quality});
 el('stamp').textContent='Spot · '+stamp(m.spot_time)+' · Futures · '+stamp(m.future_time)+' · 15m · '+stamp(m.frames['15minute']?.asof)+' · Daily · '+stamp(m.frames.day?.asof)+' · '+m.expiry+' · '+m.dte+' DTE · Monthly guard '+m.monthly+' · '+(m.forward?.source||'Forward unavailable');
 if(m.underlying==='NIFTY'){
  const w=m.weights;
  const level=f=>m.daily?n(m.spot+m.daily*f):'—';
  el('overview').innerHTML+=metrics({'Daily move':m.daily?pct(m.daily/m.spot*100):'—','Daily low / high':level(-1)+' / '+level(1),'Lower 50–61%':level(-.61)+' – '+level(-.5),'Upper 50–61%':level(.5)+' – '+level(.61),'VIX observed':stamp(m.vix_time),'Expiry low / high':m.move?n(m.spot-m.move)+' / '+n(m.spot+m.move):'—'});
  el('overview').innerHTML+=metrics({'India VIX':n(m.vix),'Sessions to expiry':m.sessions??'Unknown',['ATM '+n(m.atm)+' straddle · ask']:n(m.straddle),'NIFTY 50 coverage':w.count+'/50','Weight source':w.source||'Unverified · refresh market data','2027 calendar':m.calendar_ready?'NSE checked':'Unverified · 2027 blocked','Advancing weight':w.count===50?pct(w.positive):'Unverified','Declining weight':w.count===50?pct(w.negative):'Unverified'});
 }
 if(plusDesk){compactOverview();renderDrivers();}
 const f=m.futures_metrics;
 const sample=Object.values(m.breadth).filter(Number.isFinite);
 const privateBanks=['HDFCBANK','ICICIBANK','AXISBANK','KOTAKBANK'].map(k=>m.breadth[k]).filter(Number.isFinite);
 el('details').innerHTML=table(['Frame','Bias','Structure','EMA20','EMA50','EMA200','RSI','ADX','+DI','−DI','ATR','ER5','ER10','Completed'],Object.entries(m.frames).map(frameRow))+metrics({...(m.underlying==='NIFTY'?{}:{'Banks up / down':sample.length?sample.filter(v=>v>0).length+' / '+sample.filter(v=>v<0).length+' of '+sample.length:'—',
 'Private sample':privateBanks.length===4?pct(privateBanks.reduce((a,b)=>a+b)/4):'—','PSU sample · SBI':pct(m.breadth.SBIN)}),
 'Futures VWAP':n(f?.vwap),'Futures opening range':n(f?.opening_low)+' – '+n(f?.opening_high),'ATM straddle':n(m.straddle),'Expiry move':m.move?pct(m.move/m.spot*100):'—',...Object.fromEntries(Object.entries(m.breadth).map(([k,v])=>[k,pct(v)]))})+
 (m.underlying==='NIFTY'?'<small>Daily move uses India VIX. Expiry move uses the selected expiry. Sector contributions in percentage points · '+esc(m.weights.asof||'weights unavailable')+'</small>'+table(['NIFTY constituent','Change','Contribution (pp)'],Object.entries(m.weights.contributions).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1])).map(([symbol,impact])=>[esc(symbol),pct(m.breadth[symbol]),n(impact,3)]))+metrics(Object.fromEntries(Object.entries(m.weights.sectors).map(([k,v])=>[esc(k),n(v)]))):
 '<small>Five-bank sample, unweighted. Policy events and official weights unverified. IV annualized over 252 trading days for daily moves and actual days / 365 to expiry.</small>');
 if(plusDesk&&el('details').closest('details').open)loadLongFrames();
 el('broker').innerHTML=m.account_missing?'Kite positions unavailable':m.positions.length?table(['Symbol','Expiry','Qty','Avg','LTP','Broker P&L','Realised','Executable open P&L','State'],m.positions.map(p=>[esc(p.symbol),esc(p.expiry),p.qty,n(p.average),n(p.ltp),cash(p.pnl),cash(p.realised),cash(p.executable),p.qty<0?'<b class="bad">Verify protection</b>':'Unallocated'])):'No open BANKNIFTY options.';
 if(!m.account_missing)el('broker').innerHTML+=weekendPanel(m.weekend,m.positions,'Kite open options');
 el('days').max=m.dte;
}
function legs(c){
 return table(['Action','Contract','Qty','Bid / ask','Depth B / A',market.research?'Indicative price':'LIMIT','Distance','IV','Delta','OI','Volume','As of','Age at scan'],c.legs.map(l=>[esc(l.transaction_type),esc(l.tradingsymbol),l.quantity,n(l.bid)+' / '+n(l.ask),n(l.bid_qty)+' / '+n(l.ask_qty),cash(l.price)+(market.research?' · '+esc(l.source):''),n(l.strike-c.spot)+' · '+pct((l.strike/c.spot-1)*100),pct(l.iv),n(l.delta,3),n(l.oi),n(l.volume),esc(l.asof),l.age==null?'Unknown':n(l.age,1)+' s']));
}
function sequenceSummary(c,selected){
 const plan=c.sequence;
 if(!plan)return '';
 const legs=plan.symbols.map(symbol=>c.legs.find(l=>l.tradingsymbol===symbol));
 const steps=legs.map((l,i)=>'<li>'+esc(l.transaction_type+' '+l.quantity+' '+l.tradingsymbol)+' · '+cash(plan.losses[i])+'</li>').join('');
 return '<div class="sequence"><strong>'+(selected?'Optimized fill order':'Optimized comparison only')+
  '</strong> · Peak '+cash(plan.peak)+' · Standard worst '+cash(plan.standard_peak)+
  '<ol>'+steps+'</ol><small>Maximum modeled expiry loss after each fill, including the full cost reserve.</small></div>';
}
if(el('serialEntry'))el('serialEntry').onchange=()=>generateCondor();
function bankBlockGuide(c){
 const reasons=(c.blocks||[]).join(' ');
 const steps=[];
 const pending=c.blocks.filter(b=>b.startsWith('Outstanding index order'));
 const coverage=c.blocks.filter(b=>/uncovered units|verify NRML|hedge ownership|verified hedge/.test(b));
 if(pending.length)steps.push(esc(pending.join(' · '))+'<br>Check the final status in Kite. Refresh after the order settles.');
 if(coverage.length)steps.push(esc(coverage.join(' · '))+'<br>Verify these positions in P&amp;L.');
 if(market.remaining==null&&/Combined portfolio risk/.test(reasons))steps.push('Shared risk capacity is unknown. The ₹0 allowance blocks submission until the account checks pass.');
 else if(Number.isFinite(market.remaining)&&market.remaining<c.stage_loss)steps.push('Remaining shared capacity '+cash(market.remaining)+' is below peak risk by '+cash(c.stage_loss-market.remaining)+'.');
 if(/calendar unverified/i.test(reasons))steps.push('Check the NSE calendar status in Kite-logs. Refresh market after the exchange feed verifies the expiry.');
 if(c.stage_loss>c.configured_stage_cap||c.budget.blocks.length)steps.push('Search allowed widths for a lower-risk combination. Explicit PE and CE width locks stay in effect.');
 if(/Trend conflict/.test(reasons))steps.push('Current direction · '+esc(market.regime||'Unverified')+'. The iron condor requires SIDEWAYS confirmation.');
 const reserves=Object.entries(market.reserve_by_index||{}).map(([name,value])=>esc(name)+' '+cash(value));
 const notice=c.separate_positions?'<p><strong>LIVE TEST · Existing positions assessed separately</strong> · Risk reserved without allocation records · '+(reserves.join(' + ')||cash(c.separate_reserve))+
  ' · Shared cap '+cash(market.cap)+' · '+(market.remaining==null?'Capacity unverified. LIVE allowance ₹0.':'Remaining '+cash(market.remaining))+
  ' Only unused contracts can enter this basket.</p>':'';
 if(!c.policy?.serial&&c.entry_outlay>c.configured_stage_cap){
  steps.unshift('Both hedge purchases including costs total '+cash(c.entry_outlay)+', exceeding the configured stage limit by '+cash(c.entry_outlay-c.configured_stage_cap)+' before any short fills.');
 }
 const links=(pending.length?'<button type="button" class="light" data-check-tab="bankLogsTab">Kite-logs</button>':'')+
  (coverage.length?'<button type="button" class="light" data-check-tab="bankPnlTab">Check positions</button>':'')+
  (/Trend conflict/.test(reasons)?'<button type="button" class="light" data-check-tab="bankMarketTab">MARKET RISK</button>':'');
 return notice+(steps.length?'<details open><summary>How to resolve entry blocks</summary><ol>'+steps.map(s=>'<li>'+s+'</li>').join('')+'</ol><div class="row">'+links+'</div></details>':'');
}
function bankEntryChecks(c){
 if(plusDesk||c.side!=='BOTH')return '';
 const sessions=c.condor?.sessions??c.entry_sessions;
 const fields={
  'Net after costs / target':cash(c.profit)+' / '+cash(c.target),
  'Max loss / basket cap':cash(c.loss)+' / '+cash(c.budget.basket_limit),
  'Worst stage / cap':cash(c.stage_loss)+' / '+cash(c.stage_cap),
  'Configured stage limit':cash(c.configured_stage_cap),
  'Trading sessions / min':(sessions??'Unverified')+' / 21',
  'Calendar DTE / range':c.dte+' / 20–45',
  'Margin / available funds':cash(c.margin)+' / '+cash(market.funds),
  'Shared capacity':market.remaining==null?'Unverified · LIVE allowance ₹0':cash(market.remaining)
 };
 return '<div class="bankEntryChecks"><strong>Four-leg entry checks</strong>'+metrics(fields)+
  bankBlockGuide(c)+(!c.eligible&&mode()==='LIVE'?'<button type="button" class="light" data-search-ic>Refresh Kite &amp; search allowed widths</button>':'')+sequenceSummary(c,c.policy.serial)+
  '<small>Target uses maximum net expiry profit. Actual profit can be lower. '+
  (c.policy.serial?'Each order waits for the previous fill. Each short requires its own filled hedge.':'Both BUY hedges must fill before short orders.')+'</small>'+
  (c.blocks.length?'<p class="bad">'+esc(c.blocks.join(' · '))+'</p>':'')+'</div>';
}
function show(c,title='Selected basket'){
 const detail=c.legs.map(l=>[esc(l.transaction_type),n(l.strike)+' '+esc(l.option_type),n(l.quantity),cash(l.price),cash(l.quantity*l.price),esc(l.source||'Quoted LIMIT')]);
 el('basketHeading').textContent=title+' · '+c.strategy_type.replaceAll('_',' ');
 el('bestBasket').innerHTML='<div class="row"><strong>'+(c.condor?esc(c.policy.risk.optimizer.replace('_',' '))+' IRON CONDOR · '+(c.condor.sessions??'Unverified')+' sessions · ':'')+esc(c.expiry)+' · '+n(c.dte)+' DTE</strong><button id="placeBasket" disabled>'+(mode()==='LIVE'?'Review LIVE order':'Place PAPER order')+'</button></div>'+
  metrics({'Gross premium':cash(c.credit),'Max profit after costs':cash(c.profit),'Max loss':cash(c.loss),'Expiry POP':c.pop==null?'POP unavailable — incomplete IV evidence':pct(c.pop),'Required margin':cash(c.margin)})+
  table(['Action','Strike','Qty','Premium / unit','Leg premium','Source'],detail)+
  '<small>'+esc(market.research?'Research only · '+market.session.last_trading_date+' prices. ':c.eligible?'Review required. ':'Blocked for entry. ')+
  esc(c.pop_source?'Expiry model after costs · '+c.pop_source+'. ':'POP unavailable without volatility evidence. ')+
  esc(c.margin?(c.saved_margin?'Saved Kite estimate · '+stamp(c.saved_margin):'Kite margin estimate · higher of initial and final.'):'Margin unavailable. Reconnect Kite and refresh.')+'</small>';
 el('bestBasket').innerHTML+=bankEntryChecks(c)+weekendPanel(market.weekend,c.legs.map(l=>({symbol:l.tradingsymbol,qty:l.quantity*(l.transaction_type==='BUY'?1:-1)})),'Selected basket');
 focusBasket=null;el('layerSelected').checked=true;
 current=c;showBudgets(c);
 stage(2,c.aligned?'COMPLETE':'NEEDS REVIEW');stage(3,'COMPLETE');stage(4,c.eligible?'COMPLETE':'BLOCKED');
 el('comparison').textContent=compareWatch(c);
 if(plusDesk)plusPreview(c);
 if(!plusDesk){
  el('placeBasket').textContent='REVIEW & PLACE BASKET · '+mode();
  const cfg=c.budget?.requested;
  const wings=Object.entries(c.budget?.sides||{}).map(([side,w])=>side+' '+pct(w.otm)+' vs '+(cfg[side.toLowerCase()+'_otm']||cfg.otm)+'% requested · '+(cfg.width_mode==='AUTO'&&!cfg[side.toLowerCase()+'_gap']?'AUTO':'Fixed')+' '+w.width+' pts vs '+(cfg[side.toLowerCase()+'_gap']||cfg.gap)+' configured · limit '+cash(w.limit));
  if(c.edge){
   const e=c.edge;
   const parts=Object.entries(e.points).map(([key,v])=>key+' '+(v==null?'unavailable':n(v)+' / '+e.weights[key]));
   el('bestBasket').insertAdjacentHTML('beforeend','<details><summary>Trading Edge · '+n(e.total)+'/100 · '+esc(e.label)+' · rule-based, unvalidated</summary>'+
    '<p>Evidence coverage '+pct(e.coverage)+' · '+esc(parts.join(' · '))+'</p><small>Trend alignment, watch containment, ATM IV vs realized volatility, retained credit, capped reward/risk, breadth and liquidity. No points for unknown inputs, event risk or unvalidated expectancy. Research only. Never grants permission.</small></details>');
  }
  const checks=el('bestBasket').querySelector('.bankEntryChecks');
  if(checks){
   const details=document.createElement('details');
   details.innerHTML='<summary>Stage limits, blockers and execution sequence</summary>';
   details.append(...checks.childNodes);
   checks.append(details);
   checks.insertAdjacentHTML('afterbegin','<strong>Trading sessions · '+esc(String(c.condor?.sessions??c.entry_sessions??'Unverified'))+' / 21</strong>'+
    (c.blocks?.length?'<p class="bad">'+esc(c.blocks[0])+'</p>':''));
  }
  el('bestBasket').insertAdjacentHTML('beforeend','<p>'+esc(wings.join(' | '))+'</p>'+metrics({'Stage / cap':cash(c.stage_loss)+' / '+cash(c.stage_cap),'Target':cash(c.target),'Costs':cash(c.costs),'Funds':cash(market.funds),'Breakevens':c.roots.map(x=>n(x)).join(' / '),'Reward / risk':n(c.ratio)})+
    '<p class="'+(c.eligible?'good':'bad')+'">'+esc(market.research?'RESEARCH ONLY':c.eligible?'READY FOR REVIEW':'BLOCKED')+'</p>');
 }
 if(!plusDesk)quickPanel(c);
 el('placeBasket').onclick=()=>load('review');
 el('risk').innerHTML=legs(c)+metrics({'Gross credit':cash(c.credit),'Costs incl. slip':cash(c.costs),'Fees reserve':cash(c.costs-c.slippage),'Costs / credit':pct(100*c.costs/c.credit),'Risk left after basket':cash(market.remaining==null?null:market.remaining-c.loss),'Slippage reserve':cash(c.slippage),'Max profit':cash(c.profit),'Max loss':cash(c.loss),'Worst entry stage':cash(c.stage_loss),Breakeven:c.roots.map(x=>n(x)).join(' / '),'Margin':cash(c.margin),'50% margin':cash(market.margin/2||null),Funds:cash(market.funds),'Reward/risk':n(c.ratio),'Target net':cash(c.target),'Exit debit ≤':c.target>0&&c.profit>=c.target?cash(c.profit-c.target):'TARGET NOT FEASIBLE','Risk-only lots':c.risk_lots,'Approved selection':c.eligible?c.lots:0});
 if(plusDesk&&c.condor){
  const capture=c.budget.requested.capture/100;
  const feasible=c.target>0&&c.target<=c.profit;
  el('risk').innerHTML+=metrics({'Temporary entry capital incl. reserve':cash(c.entry_outlay),
    'PE loss':cash(c.budget.sides.PE.loss),'CE loss':cash(c.budget.sides.CE.loss),
    'Shared risk available':cash(market.remaining),'Net credit needed at preferred capture':c.target>0?cash(c.target/(c.policy.basis==='PCT_MAX_NET'?c.policy.value/100:capture)):'—',
    'Historical no-touch':c.condor.history?pct(100-c.condor.history.touch):'Unavailable'});
  if(!feasible)el('risk').innerHTML+='<p class="bad">TARGET NOT FEASIBLE · '+cash(c.target)+' unavailable. Maximum modeled net expiry profit '+cash(c.profit)+'.</p>';
 }
 if(plusDesk&&c.condor&&c.profit>0&&c.target>c.profit){
  const optional=Math.floor(c.profit*c.budget.requested.capture/100);
  el('risk').innerHTML+='<small>Optional research target '+cash(optional)+' at '+pct(c.budget.requested.capture)+' of maximum net profit. Saved target unchanged.</small>';
 }
 if(c.condor){
  const prices=new Set([c.spot,...c.legs.map(l=>l.strike)]);
  if(plusDesk){
   for(const shift of [200,300,400,500,800,1000]){prices.add(c.spot-shift);prices.add(c.spot+shift);}
  }else for(let shift=-2000;shift<=2000;shift+=500)prices.add(c.spot+shift);
  const rows=[...prices].sort((a,b)=>a-b).map(price=>[
   n(price),price===c.spot?'Spot':c.legs.filter(l=>l.strike===price).map(l=>l.transaction_type+' '+l.option_type).join(' / ')||n(price-c.spot)+' pts',
   ...[1,5,c.dte].map(day=>cash(projected(c,price,day,0))),...(plusDesk?[3,5,10].map(iv=>cash(projected(c,price,0,iv))):[])
  ]);
  el('risk').innerHTML+='<details id="condorScenarios"><summary>Condor scenarios · T+1, T+5 and expiry</summary>'+
   '<small>Illustrative P&amp;L after estimated costs. T+1 and T+5 hold IV constant. IV shocks use current time. A dash means model inputs are unavailable.</small>'+
   table(['BANKNIFTY','Level','T+1','T+5','Expiry',...(plusDesk?['IV +3 pp','IV +5 pp','IV +10 pp']:[])],rows)+'</details>';
 }
 el('risk').innerHTML+='<details><summary>Combined stress · change from existing mids plus proposed trade after costs</summary>'+
  (c.stress?metrics(Object.fromEntries(Object.entries(c.stress).map(([k,v])=>[k,cash(v)]))):'Insufficient synchronized index futures and option data.')+'</details>';
 el('blocks').textContent=[...new Set([...c.blocks,...(c.warnings||[])])].join(' · ')||'Eligible for '+mode()+' review. Two ticks per leg reserved for round-trip slippage.';
 updateReview();
 chart();payoff();
}
function showPremiumChoices(m,best){
 const panel=el('premiumChoices'),rows=plusDesk&&positional?
  ranked.filter(c=>c.condor&&c.side==='BOTH'&&c.legs.length===4).slice(0,3):m.premium_comparisons;
 if(!panel||!Array.isArray(rows))return;
 panel.hidden=false;
 const intro=plusDesk?'<h3>Iron condors · '+esc(val('optimizer').replaceAll('_',' '))+' · '+esc(m.expiry)+'</h3><p>'+
  (m.research?'Research only · historical prices':best?'Best eligible basket first':'No eligible basket · comparison only')+
  ' · '+esc(mode())+' · '+esc(stamp(m.asof))+' · Selection refreshes all four prices, margin and risk. Confirmation required.</p>':
  '<h3>Higher premium alternatives · '+esc(m.expiry)+'</h3><p>'+
  (m.research?'Historical prices · comparison only. ':'')+
  (el('serialEntry')?.checked?'Fixed rupee targets rank by lowest peak loss first. ':'')+
  'Compares shorts from 3% OTM against your target and expiry loss cap. Your configured distances and risk limits still apply. Select to refresh all four legs and check margin.</p>';
 panel.innerHTML=intro+(rows.length?'<div class="choices">'+rows.map((b,i)=>
  '<article>'+(plusDesk?'<b class="'+(b.eligible?'good':'')+'">'+(m.research?'Research':b.eligible?(b===best?'Best eligible':'Eligible'):'Blocked')+
   ' · Score '+n(b.score)+' · Margin '+cash(b.margin)+'</b><br>':'')+'<strong>'+cash(b.profit)+' maximum net profit</strong>'+
  (plusDesk?'<br>Target '+cash(b.target)+' · '+n(b.lots)+' lot(s) · '+n(b.condor.sessions)+' sessions':'')+
  '<p>Expiry loss '+cash(b.loss)+' · Worst stage '+cash(b.stage_loss)+' / '+cash(b.stage_cap)+'</p>'+
  b.legs.map(l=>esc(l.transaction_type+' '+l.quantity+' '+l.tradingsymbol)+' @ '+cash(l.price)).join('<br>')+
  sequenceSummary(b,el('serialEntry')?.checked)+
  '<p class="'+(b.blocks.length?'bad':'')+'">'+esc((plusDesk?compactBlocks(b):b.blocks.join(' · '))||(m.research?'Research only':'Fresh review required'))+'</p>'+
  (plusDesk&&b.warnings?.length?'<small>'+esc(b.warnings.join(' · '))+'</small><br>':'')+
  '<button class="light" data-premium="'+i+'">'+(m.research||b.blocks.length||(plusDesk&&!b.eligible)?'Recheck four legs':'Review four-leg '+mode()+' order')+'</button></article>').join('')+'</div>':
  '<p>'+(plusDesk?esc(m.selection_notes?.join(' · ')||'No four-leg match for these settings.'):val('basis')==='PCT_MARGIN_RETURN'?'Margin-based targets require an individual preview.':'No priced alternative meets the target and expiry loss cap.')+'</p>');
 panel.onclick=async event=>{
  const button=event.target.closest('[data-premium]');
  if(!button)return;
  const b=rows[Number(button.dataset.premium)];
  configuredSelection=true;
  positional=true;
  el('strategy').value=plusDesk?balancedChoice:'BOTH';
  el('manualTrend').checked=false;
  if(plusDesk)openPlus('bestBasket');
  const review=!m.research&&!b.blocks.length&&(!plusDesk||b.eligible)&&!manualBlock()&&(mode()!=='LIVE'||activationReady);
  await load(review?'review':'preview',{symbols:b.symbols,expiry:b.expiry},b);
 };
}
function invalidate(){
 if(el('premiumChoices'))el('premiumChoices').hidden=true;
 el('bestBasket').textContent='Refresh the basket to review updated prices.';stage(4,'NOT STARTED');stage(5,'NOT STARTED');el('comparison').textContent='';
 el('budgets').replaceChildren();revision++;current=null;ticket=null;clearInterval(timer);el('review').disabled=true;el('ticket').close();
 el('risk').replaceChildren();el('payoff').replaceChildren();el('hover').textContent='Awaiting current preview';
 el('advice').replaceChildren();el('blocks').textContent='Fresh review required';
 if(market&&el('layerSelected'))chart();
 return revision;
}
async function load(action='scan',extra={},expected=null){
 if(!preferencesReady)return;
 if(!plusDesk&&action==='review'&&current?.income&&!extra.policy){
  if(current.researchPick)return;
  extra={...extra,policy:current.policy,symbols:current.symbols,expiry:current.expiry};
 }
 if(!plusDesk&&action==='scan'&&!extra.best_fit)resetIncome();
 clearRanking();
 if(action==='scan'){
  if(!plusDesk)extra.desk_view=true;
  positional=!!extra.condor;
  if(!plusDesk&&positional&&!expected)extra.premium_comparisons=true;
  if(!plusDesk&&positional&&mode()==='LIVE'&&!activationReady&&!el('checkLive').disabled)activation();
  configuredSelection=!!extra.find;
  if(positional)extra.history_settings={years:+val('years'),sessions:+val('sessions'),percentile:+val('percentile')};
 }

 if(action==='scan')el('manualTrend').checked=false;
 const seq=invalidate();stage(4,'NOT STARTED');
 el('bestBasket').textContent='Checking basket…';
 el('decision').textContent='Checking…';
 say('Loading BANKNIFTY · verifying contracts, depth and margin…');
 try{
  const started=performance.now();
  const r=await api(action,{quick:!plusDesk&&action==='preview',policy:policy(),symbols:symbols(),expiry:val('expiry'),side:chosenSide(),check_lots:action==='preview'||action==='scan',...extra,scheduled_id:action==='scan'?expected?.id:undefined});
  if(seq!==revision)return;
  if(r.expired){
   el('expiry').replaceChildren(new Option('Choose a new expiry',''),...Object.keys(r.dates).map(k=>new Option(k,k)));
   throw Error('Saved expiry '+r.expired+' is unavailable. Select a currently listed expiry.');
  }
  showMarket(r.market);
  if(!plusDesk&&r.income){displayIncome(r.income);return;}
  if(r.issue){for(const k of ['ps','ph','cs','ch'])el(k).replaceChildren();displayStudy();throw Error(r.issue);}
  if(action==='scan'){
   if(expected&&r.best!==expected.id)throw Error('Scheduled selection changed. Run a new scan.');
   lastScan={side:val('strategy'),...extra,restore:false};
   ranked=Object.values(r.ranked).flat();
   scanMatch=r.highlight||{reason:'Historical quotes · comparison only'};
   matchDeadline=started+(scanMatch.valid_ms||0);
   if(positional){
    if(market.condor_history)showStudy(market.condor_history);
    else{study=null;el('results').textContent='Historical alignment unavailable';}
    updateApply();
   }
   el('decision').textContent=plusDesk&&!positional&&!market.research?'Scan · '+market.regime.replaceAll('_',' '):r.decision.replaceAll('_',' ');
   const useDirection=plusDesk&&!positional&&!market.research&&!(extra.restore&&extra.compare);
   const best=ranked.find(c=>c.id===(useDirection?scanMatch.id:r.best));
   if(positional&&best&&best!==ranked[0]){
    ranked.splice(ranked.indexOf(best),1);
    ranked.unshift(best);
   }
   showPremiumChoices(market,best);
   renderSpreads();
   el('list').innerHTML=comparison(ranked);
   if(extra.find)note(r.market.selection_notes.join(' · ')||'Exact gap · outward OTM search');
   const pick=best||(positional?ranked[0]:null)||ranked.filter(c=>!extra.find||extra.initial||extra.spreads_only||c.side===val('strategy')).sort((a,b)=>b.rank-a.rank)[0];
   if(pick){strikes();choose(pick);show(pick,best?(market.research?'Best research basket':plusDesk?'Selected scan basket':'Best eligible basket'):plusDesk?'Comparison only · no weighted match':'Comparison only · no qualifying basket');}
   else{for(const key of ['ph','ps','ch','cs'])el(key).replaceChildren();el('bestBasket').textContent='NO TRADE · '+(r.market.selection_notes?.join(' · ')||'No priced basket available for this expiry.');chart();}
  }else{
   if(expected&&(r.selected.expiry!==expected.expiry||
      (expected.manualTest?r.selected.lots!==expected.lots||JSON.stringify(r.selected.symbols)!==JSON.stringify(expected.symbols):
       r.selected.id!==expected.id)))throw Error('Contracts or quantity changed. Scan again.');
   el('decision').textContent=market.research?'RESEARCH · '+r.selected.side:r.selected.eligible?mode()+' · '+r.selected.side:'NO TRADE';
   strikes();choose(r.selected);
   if(extra.derive)note('Configured strikes · verify actual OTM and loss limits below.');
   if(expected&&JSON.stringify(symbols())!==JSON.stringify(expected.symbols))throw Error('Strikes unavailable. Scan again.');
   show(r.selected,expected?.manualTest?'Selected test legs · '+mode()+' preview only':expected?(plusDesk?'Selected iron condor':'Selected premium alternative'):undefined);
   if(expected&&!expected.manualTest){
    const again=document.createElement('button');
    again.className='light';
    again.id='comparePremiumAgain';
    again.textContent='Refresh alternatives';
    again.onclick=()=>{if(plusDesk)openPlus('overview');generateCondor();};
    el('placeBasket').after(again);
    el('bestBasket').scrollIntoView({block:'center'});
   }
   if(r.review)openTicket(r.review,r.selected);
  }
  displayStudy();
  say(market.research?(current?'Research · '+current.strategy_type.replaceAll('_',' ')+' · Estimated net credit '+cash(current.profit)+' · Max loss '+cash(current.loss):'No qualifying research pick · check available quotes and risk limits'):mode()+' · '+stamp(market.asof)+' · '+(current?.blocks[0]||market.blocks[0]||(current?'Check the expiry risk before entry':'NO TRADE')));
 }catch(e){if(seq===revision){
  if(plusDesk&&positional&&action==='scan'){
   el('premiumChoices').hidden=false;
   el('premiumChoices').textContent='Iron condor scan unavailable · '+e.message;
  }
  note(e.message);stage(4,'BLOCKED');el('bestBasket').textContent=e.message;el('decision').textContent='UNVERIFIED';say(e.message);el('blocks').textContent=e.message;
 }}
}
function edit(){
 if(!market)return;
 strikes();chart();load('preview');
}
el('controls').onchange=e=>{if(['ps','ph','cs','ch'].includes(e.target.id)){configuredSelection=false;clearRanking();}edit();};el('auto').onchange=edit;
el('expiry').onchange=()=>positional?generateCondor():perLot()?findSpreads():deriveStrikes();
el('refresh').onclick=()=>{
 activation();
 if(ranked.length&&lastScan)load('scan',lastScan);
 else if(market)recalcRisk();
 else findSpreads();
 monitor(true);
};
el('scan').onclick=()=>load();
el('lots').onchange=()=>{
 if(!plusDesk&&chosenSide()==='BOTH'&&market&&symbols().every(Boolean)&&!ranked.length){
  configuredSelection=true;
  recalcRisk();return;
 }
 if(positional){generateCondor();return;}
 ranked=[];el('ranking').replaceChildren();el('list').replaceChildren();
 if(perLot())findSpreads();else recalcRisk();
};
el('preview').onclick=()=>load('preview');
el('review').onclick=()=>load('review');
document.addEventListener('click',e=>{
 const index=e.target.closest('[data-candidate]')?.dataset.candidate;
 if(index!=null&&ranked[index]){
  const c=ranked[index];
  invalidate();strikes();choose(c);show(c,'Scan preview');
  revealDesk(plusDesk?'bankPanel':'risk');
 }
});
function revealDesk(id){
 if(plusDesk)openPlus(id);
 else {
  if(id==='active')bankView(true);
  for(let node=el(id);node;node=node.parentElement)if(node.tagName==='DETAILS')node.open=true;
  el(id).scrollIntoView({block:'center'});
 }
}
function openTicket(id,c){
 el('startQuick')?.remove();el('ticket').onchange=null;el('ticket').removeAttribute('data-resume-orders');
 ignoredProposal='';ticket=id;serialTicket=c.policy.serial===true;tracking=null;lockTicket(false);clearProposal();
 el('amendControls').hidden=true;el('orderFeedback').textContent='';
 el('orderStatus').replaceChildren();
 el('cancel').textContent='Cancel';
 el('ack').parentElement.hidden=false;
 el('confirm').hidden=false;
 stage(5,'NEEDS REVIEW');
 el('title').textContent=mode()+' · '+c.lots+' lot'+(c.lots===1?'':'s')+' · BUY hedges before SELL';
 el('ackLabel').textContent=mode()==='LIVE'?c.policy.auto?'I authorize LIVE hedge-first entry and automatic whole-basket LIMIT exits at the reviewed target, stop or time rule. Short buybacks must fill before hedge sales.':'I authorize real Kite LIMIT orders for these quantities, including automatic short submission after confirmed hedge fills. I accept the displayed risk and will manage exits manually.':'I approve this simulated action and the displayed risk.';
 const ticketLegs=serialTicket?c.sequence.symbols.map(s=>c.legs.find(l=>l.tradingsymbol===s)):[...c.legs].sort((a,b)=>a.transaction_type.localeCompare(b.transaction_type));
 if(serialTicket){
  el('title').textContent=mode()+' · Optimized four-leg sequence';
  el('ackLabel').textContent='I approve the displayed '+mode()+' sequence, one confirmed fill at a time, including a possible short before the second hedge. I accept the stage risks and will manage incomplete fills and exits.';
 }
 el('terms').innerHTML='<p>'+esc(compareWatch(c))+'</p>'+esc((c.warnings||[]).join(' · '))+table(['Action','Contract','Qty','Option CMP / LTP','LIMIT',...(c.quick?['Bid','Ask','Spread','Quote time']:[])],ticketLegs.map(l=>[esc(l.transaction_type),esc(l.tradingsymbol),l.quantity,cash(l.last_price),cash(l.price),...(c.quick?[cash(l.bid),cash(l.ask),cash(l.ask-l.bid),esc(l.asof)]:[])]))+
 metrics({'Max profit':cash(c.profit),'Max loss':cash(c.loss),'Expiry POP':c.pop==null?'POP unavailable — incomplete IV evidence':pct(c.pop),'Required margin':cash(c.margin)})+
 '<p>'+esc(Object.entries(c.budget.sides).map(([key,w])=>key+' risk '+cash(w.loss)+' / '+cash(w.limit)).join(' · '))+' · Basket cap '+cash(c.budget.basket_limit)+'</p><small>CMP is the last trade. LIMIT prices may remain unfilled.</small><p>Maximum loss '+cash(c.loss)+' · Worst entry stage '+cash(c.stage_loss)+' · Target '+cash(c.target)+' · Stop '+cash(c.stop)+'</p><p>'+(mode()==='LIVE'?'Real money at risk. Stay on this page and verify pending orders in Kite. ':'Simulated fills at executable limits. ')+(c.policy.auto?'Server target, stop and time exits authorized · '+(c.policy.holding==='INTRADAY'?(c.condor&&plusDesk?c.budget.requested.exit_minutes:20)+' minutes before close':(c.condor&&plusDesk?c.budget.requested.exit_days:7)+' DTE'):'You manage exits manually.')+'</p>';
 el('terms').insertAdjacentHTML('afterbegin','<p>'+esc(document.querySelector('main').dataset.profile+' · '+mode()+' · '+c.strategy_type+' · '+c.expiry)+' · Capacity '+cash(market.remaining)+' · Net credit '+cash(c.profit)+' · Oldest quote '+(c.legs.every(l=>Number.isFinite(l.age))?n(Math.max(...c.legs.map(l=>l.age)))+' s':'unverified')+'</p>');
 if(!plusDesk&&!c.quick&&c.side==='BOTH')el('terms').insertAdjacentHTML('beforeend',bankEntryChecks(c));
 if(mode()==='LIVE'&&c.live_test_day){
  el('title').textContent='LIVE TEST · Real Kite orders · 1 lot';
  if(c.separate_positions)el('terms').insertAdjacentHTML('beforeend','<p class="bad">Existing positions assessed separately. Risk reserved without ownership records '+cash(c.separate_reserve)+'. Keep existing hedges in place. Closing this basket leaves those positions open.</p>');
  el('terms').insertAdjacentHTML('beforeend','<label class="bad"><input id="realTestAck" type="checkbox" autocomplete="off"> This is real money. I authorize this one BANKNIFTY basket and will manage its exit in '+(plusDesk?'Positions':'POSITIONS')+'. A rejected attempt counts.</label>');
 }
 el('ack').checked=false;
 if(!plusDesk&&c.quick){
  if(c.income)el('terms').insertAdjacentHTML('afterbegin',incomeLabel(c));
  el('terms').insertAdjacentHTML('afterbegin',quickTerms(c));

  el('confirm').disabled=true;
  return startQuickClock(c);
 }
 const until=performance.now()+10000;
 function update(){
  const left=Math.ceil((until-performance.now())/1000);
  el('confirm').disabled=left>0||!el('ack').checked||!!(c.live_test_day&&!el('realTestAck')?.checked);
  el('confirm').textContent=left>0?'Review '+left+'s':c.live_test_day?'Submit real LIVE TEST basket':'Submit '+mode()+' order';
 }
 update();timer=setInterval(update,200);el('ticket').showModal();
}
function lockTicket(locked){
 el('cancel').disabled=locked;
 el('ticket').oncancel=e=>{if(locked)e.preventDefault();};
}
el('cancel').onclick=()=>el('ticket').close();
el('ticket').onclose=()=>{if(ticket&&el('startQuick'))api('cancel-countdown',{id:ticket}).catch(()=>say('Review closed. Verify session before reopening.'));clearProposal();el('startQuick')?.remove();tracking=null;ticket=null;clearInterval(timer);};
el('confirm').onclick=async()=>{
 if(!ticket||!el('ack').checked||el('confirm').disabled)return;
 const id=ticket;
 ticket=null;tracking=id;clearInterval(timer);lockTicket(mode()==='LIVE');
 el('confirm').disabled=true;el('confirm').hidden=true;
 el('ack').parentElement.hidden=true;
 el('mode').disabled=true;el('cancel').textContent='Close';
 current=null;updateReview();
 el('orderStatus').textContent='Rechecking risk and submitting BUY hedges…';
 try{
  const r=await api('enter',{id,ack:true,serial_ack:serialTicket,auto_ack:plusDesk&&el('auto').checked,
    test_ack:el('realTestAck')?.checked===true});
  say(mode()+' · '+r.state+' · '+r.id);
  if(tracking===id){
   tracking=r.id;
   el('orderStatus').textContent=r.state+' · Checking fills…';
   if(r.status)renderStatus(r.status);
  }
 }catch(e){
  say(e.message);
  lockTicket(false);
  if(tracking===id)el('orderStatus').textContent=e.message+' Verify the order book before retrying.';
 }finally{el('mode').disabled=false;await monitor();}
};
let tracking=null,serialTicket=false;
function orderTable(r){
 return table(['Side','Symbol','Filled','Average','LIMIT','Status',mode()==='LIVE'?'Kite ID':'Simulated ID'],r.orders.map(o=>[esc(o.side),esc(o.symbol),o.filled+'/'+o.quantity,cash(o.average),cash(o.price),esc(o.status),esc(o.order)]));
}
let proposal=null,modifying=false,ignoredProposal='',proposalEpoch=0;
if(!plusDesk){
 el('reprice').textContent='REFRESH PROPOSAL';
 el('applyPrice').textContent='CONFIRM ALL MODIFICATIONS';
 el('proposal').before(Object.assign(document.createElement('strong'),{textContent:' UPDATE PENDING BASKET ORDERS?'}));
 const keep=document.createElement('button');
 keep.textContent='KEEP CURRENT PRICES';keep.className='light';
 keep.onclick=()=>{if(!modifying){ignoredProposal=JSON.stringify(proposal);clearProposal();}};
 el('applyPrice').after(keep);
 const visible=()=>tracking&&el('ticket').open&&!document.hidden&&!el('amendControls').hidden;
 setInterval(()=>{if(visible())amend(false,true);},10000);
 document.addEventListener('visibilitychange',()=>{
  proposalEpoch++;clearProposal();ignoredProposal='';
  if(visible())monitor().then(()=>amend(false,true));
 });
}
function clearProposal(){
 proposal=null;el('proposal').replaceChildren();el('applyPrice').hidden=true;
}
async function amend(confirm,automatic=false){
 if(!plusDesk&&(document.hidden||!el('ticket').open||el('amendControls').hidden))return;
 const epoch=proposalEpoch;
 if(!tracking||modifying||monitoring||mode()!=='LIVE'||(confirm&&!proposal))return;
 const id=tracking;
 modifying=true;
 el('reprice').disabled=el('applyPrice').disabled=true;
 el('orderFeedback').textContent=confirm?'Sending price changes to Kite…':'Refreshing executable quotes and basket risk…';
 try{
  const selected=confirm&&!plusDesk?[...el('proposal').querySelectorAll('input:checked')].map(x=>x.value):undefined;
  const reply=await api('modify',{id,action_confirm:confirm,ack:confirm,proposal,selected});
  if(id!==tracking||epoch!==proposalEpoch||!el('ticket').open)return;
  if(automatic&&JSON.stringify(reply.proposal)===ignoredProposal){el('orderFeedback').textContent='Current prices kept.';return;}
  if(automatic&&proposal){
   if(JSON.stringify(reply.proposal)===JSON.stringify(proposal)){
    el('orderFeedback').textContent='Prices unchanged · next check in 10 seconds';return;
   }
   clearProposal();el('orderFeedback').textContent='STALE · Prices or fills changed. Refresh proposal.';return;
  }
  clearProposal();
  if(reply.proposal){
   proposal=reply.proposal;
   el('proposal').innerHTML=table(['Contract','Remaining','Old LIMIT','New LIMIT'],proposal.changes.map(c=>[esc(c.symbol),c.remaining,cash(c.old),cash(c.price)]))+
    metrics({'Est. max profit':cash(proposal.profit),'Est. max loss':cash(proposal.loss),'Worst entry stage':cash(proposal.stage),'Margin':cash(proposal.margin)});
   if(!plusDesk)el('proposal').innerHTML=table(['Apply','Contract','Side','Filled','Pending','LIMIT','LTP','Bid / ask','New LIMIT','Credit Δ','Loss Δ'],proposal.changes.map(c=>[
    '<input type="checkbox" checked value="'+esc(c.id)+'" aria-label="Modify '+esc(c.symbol)+'">',esc(c.symbol),esc(c.side),c.filled,c.remaining,cash(c.old),cash(c.ltp),cash(c.bid)+' / '+cash(c.ask),cash(c.price),cash(c.impact),cash(-c.impact)]))+
    (proposal.exit?'<p>Manual exit · LIMIT at current depth for the remaining quantity. Credit change is relative to the working exit.</p>':
    metrics({'Projected net':cash(proposal.profit),'Max loss':cash(proposal.loss),'Stage':cash(proposal.stage),'Peak margin':cash(proposal.margin)}));
   el('applyPrice').hidden=false;
  }
  el('orderFeedback').textContent=reply.message||'Review current executable LIMIT prices. Only existing orders will be modified.';
 }catch(e){clearProposal();el('orderFeedback').textContent=e.message;}
 finally{
  modifying=false;
  el('reprice').disabled=el('applyPrice').disabled=false;
  if(confirm)await monitor();
 }
}
el('reprice').onclick=()=>amend(false);
el('applyPrice').onclick=()=>amend(true);
function renderStatus(r){
 stage(5,r.state==='OPEN'?'COMPLETE':r.state==='RECONCILIATION_REQUIRED'?'BLOCKED':'NEEDS REVIEW');
 const working=mode()==='LIVE'&&['HEDGE_PENDING','HEDGE_PARTIAL','SHORT_PENDING','SHORT_PARTIAL'].includes(r.state);
 const exiting=!plusDesk&&r.approval&&['EXIT_PENDING','PARTIALLY_CLOSED'].includes(r.state)&&r.reason==='MANUAL';
 const pending=(working||exiting)&&r.orders.some(o=>o.status==='OPEN'&&o.filled<o.quantity);
 lockTicket(working&&!r.serial&&!r.entry_stop&&!r.approval);
 el('amendControls').hidden=!pending||r.amending||r.serial||(!exiting&&!!r.entry_stop);
 if(r.serial&&working)el('orderFeedback').textContent='Fixed LIMIT sequence. Closing this ticket stops future polling. Orders already in progress can still fill. Manage any incomplete entry.';
 if(!pending||r.amending||(!exiting&&r.entry_stop)||proposal?.changes.some(c=>!r.orders.some(o=>o.order===c.id&&o.status==='OPEN'&&o.quantity-o.filled===c.remaining)))clearProposal();
 if(r.entry_stop)el('orderFeedback').textContent=r.entry_stop+' · See POSITIONS for recovery.';
 if(r.state==='OPEN')el('orderFeedback').textContent='All basket legs filled. You can close this window.';

 const count=side=>{const legs=r.orders.filter(o=>o.side===side);return legs.filter(o=>o.status==='COMPLETE'&&o.filled===o.quantity).length+' / '+legs.length;};
 const progress=!plusDesk&&working?metrics({'Hedges filled':count('BUY'),'Shorts filled':count('SELL'),'Filled credit':cash(r.entry_credit),'Projected net at limits':cash(r.execution_metrics?.projected_net),'Partial risk':cash(r.profile?.loss),'Net floor':cash(r.approval?.floor)})+'<p>'+esc(r.entry_stop||'Pending LIMIT review every 10 seconds')+'</p>':'';
 el('orderStatus').innerHTML=progress+'<h3>'+mode()+' · '+esc(r.state)+'</h3>' +orderTable(r)+'<p>'+esc(r.amend_message||'')+' '+esc(r.reason||'')+'</p>';
}
function positionCurve(profile,r){
 if(!profile)return '';
 const {points,peak,loss,roots}=profile,lo=points[0][0],hi=points.at(-1)[0];
 const x=s=>80+(s-lo)*900/(hi-lo),y=v=>255-(v+loss)*210/(peak+loss||1);
 return '<details><summary>Remaining expiry payoff · Best '+cash(peak)+' · Max loss '+cash(loss)+' · Breakeven '+roots.map(v=>n(v)).join(' / ')+'</summary><div class="scroll">'+svg(
 line(80,y(0),990,y(0),'#7f94a4')+label(2,50,cash(peak))+label(2,255,cash(-loss))+
 path(points.map(([s,v])=>[x(s),y(v)]),'#067a69')+
 [[r.spot,'Spot','#19548b'],...r.strikes.map(l=>[l.strike,l.side+' '+l.kind,l.side==='BUY'?'#067a69':'#c03440']),...roots.map(k=>[k,'BE','#545975']),...(market?watchLevels():[])].filter(([k])=>k>=lo&&k<=hi).map(([k,t,c],i)=>line(x(k),22,x(k),260,c,'3 3')+label(x(k)-14,20+13*(i%5),t+' '+n(k),c)).join('')+
 points.map(([s,v],i)=>label(x(s)-20,275+(i%2)*18,n(s))).join(''))+'</div></details>';
}
let monitoring=false;
async function monitor(readOnly=false){
 if(monitoring||modifying||el("mode").disabled)return;
 monitoring=true;
 try{
  const {active}=await api(readOnly?'mtm':'monitor',serialTicket&&tracking&&el('ticket').open?{serial_id:tracking}:{});
  stage(6,active.length?'COMPLETE':'NOT STARTED');
  const match=active.find(r=>r.id===tracking);
  if(match)renderStatus(match);
  weekendPositions=active.map(r=>r.state==='RECONCILIATION_REQUIRED'?null:r.strikes);
  el('active').innerHTML=active.map((r,index)=>'<div data-managed-expiry="'+esc(r.expiry)+'"><h3>'+esc(r.strategy)+' · '+esc(r.state)+' · '+esc(r.id)+'</h3>'+(r.income?'<p>'+esc(r.income.mode)+' income</p>':'')+
   metrics({'Realised gross':cash(r.realized),'Open gross':cash(r.unrealized),'Estimated costs incl. slippage':cash(r.fees),'Filled entry credit':cash(r.entry_credit),'Entry margin':cash(r.margin),'Expiry / DTE':r.expiry+' / '+r.dte,'Remaining max loss':cash(r.profile?.loss),'Hedges':r.state==='RECONCILIATION_REQUIRED'?'Unverified':!r.strikes.some(l=>l.side==='SELL')?'No filled shorts':r.covered?'Covered':'UNPROTECTED','Portfolio capacity · last scan':cash(market?.remaining),'Spot':n(r.spot),[plusDesk?'Current basket margin':'Last partial funding estimate']:r.funding_update?.peak?cash(r.funding_update.peak)+' · '+stamp(r.funding_update.at):'Unverified','Short distances':r.spot?r.strikes.filter(l=>l.side==='SELL').map(l=>l.kind+' '+n((l.strike-r.spot)*(l.kind==='CE'?1:-1))+' pts').join(' · ')||'—':'—','Net MTM':cash(r.net),'Risk return':pct(r.risk_return_pct),'Margin return':pct(r.margin_return_pct),'Target':cash(r.target),'Stop':cash(r.stop)})+
   (r.entry_stop?'<p class="bad">'+esc(r.entry_stop)+' · Working orders may still fill. Review the basket before closing.</p>':'')+bankMonitorCard(r)+
   '<div data-weekend="'+index+'"></div>'+
   orderTable(r)+
   (!plusDesk&&r.approval&&!r.amending&&r.orders.some(o=>o.status==='OPEN')&&['HEDGE_PENDING','HEDGE_PARTIAL','SHORT_PENDING','SHORT_PARTIAL'].includes(r.state)?
    '<button class="light" data-resume="'+esc(r.id)+'">Review pending orders</button> <button class="exit" data-stopentry="'+esc(r.id)+'">Cancel pending entry orders</button>':'')+
   (!plusDesk&&r.approval&&!r.amending&&r.reason==='MANUAL'&&['EXIT_PENDING','PARTIALLY_CLOSED'].includes(r.state)?
    '<button class="light" data-resume="'+esc(r.id)+'">Review pending exit LIMITs</button>':'')+
   positionCurve(r.profile,r)+
   ((!r.automatic&&r.wings.length===2&&r.state==='OPEN'||r.closing_wing)?(r.closing_wing?[r.closing_wing]:r.wings).map(w=>'<button class="light" data-wing="'+w+'" data-close="'+esc(r.id)+'">Close '+w+' spread</button>').join(' '):'')+
   '<p>'+esc(r.reason||(r.automatic?'Automatic whole-basket exit authorized · monitor pending fills':''))+'</p>'+(r.state==='CLOSED'?'':'<button class="exit" data-close="'+esc(r.id)+'">Close entire '+mode()+' basket</button>')+'</div>').join('')||'No active '+mode()+' baskets.';
  if(plusDesk)bankRows=active;else bankBaskets(active);
  if(market&&el('layerActive').checked)chart();
  refreshWeekendPositions();
  const h=await api('history'),v=h.performance;
  if(!plusDesk)incomeHistory(h,active);
  el('journal').innerHTML=metrics({'Closed':v.total_trades,'Estimated net':cash(v.net_pnl),'Expectancy':cash(v.net_expectancy),'Drawdown':cash(v.maximum_drawdown_inr),'Win rate':pct(v.win_rate_pct),'Profit factor':n(v.profit_factor)})+
    table(['Strategy','Expiry','Opened','Closed','Reason','Net','Risk return'],h.trades.map(r=>[esc(r.strategy),esc(r.expiry),esc(stamp(r.opened)),esc(stamp(r.closed)),esc(r.reason),cash(r.net),pct(r.risk_return_pct)]));
  if(h.segments?.length)el('journal').innerHTML+='<h3>Closed results by strategy · after estimated costs</h3>'+table(['Strategy','Holding','Regime','Count','Average win','Average loss','Expectancy'],h.segments.map(s=>[esc(s.strategy),esc(s.holding||'—'),esc(s.regime||'—'),s.count,cash(s.average_win),cash(s.average_loss),cash(s.expectancy)]));
 }catch(e){if(!plusDesk)bankUnavailable(e.message);say(e.message);if(tracking){lockTicket(false);el('orderFeedback').textContent='Status unavailable. Verify Kite orders. '+e.message;}}finally{monitoring=false;}
}
el('monitor').onclick=()=>monitor(true);
el('active').onclick=async e=>{
 const {close:id,wing,resume,stopentry}=e.target.dataset;
 if(!plusDesk&&mode()==='LIVE'&&(resume||stopentry)){
  if(stopentry){
   if(!confirm('Stop entry and cancel only working entry orders for '+stopentry+'? Filled positions remain open.'))return;
   e.target.disabled=true;
   try{await api('cancel-entry',{id:stopentry,ack:true});}catch(err){say(err.message);}
   await monitor(true);return;
  }
  tracking=resume;serialTicket=false;ticket=null;clearProposal();ignoredProposal='';
  el('ticket').setAttribute('data-resume-orders','');el('title').textContent='BASKET EXECUTION · '+resume;
  el('terms').replaceChildren();el('orderStatus').replaceChildren();el('orderFeedback').textContent='';
  el('ack').parentElement.hidden=el('confirm').hidden=el('amendControls').hidden=true;
  el('cancel').textContent='Close';lockTicket(false);el('ticket').showModal();
  await monitor();return;
 }
 if(!id||!confirm(bankExitText(id,wing)+'Close '+(wing?wing+' spread only':'entire '+mode()+' basket')+'? Shorts close before hedges. '+(mode()==='LIVE'?'I authorize server recovery of this exit while the scheduler is enabled. Entire-basket closure cancels its pending entry orders. Verify completion in Kite.':'')))return;
 e.target.disabled=true;
 try{const r=await api('close',{id,wing,ack:true,background_exit:mode()==='LIVE'});const row=r.active.find(x=>x.id===id);say([row?.state,row?.reason].filter(Boolean).join(' · ')||'Reconcile position');}
 catch(err){say(err.message);}
 if(!plusDesk){el('bankFeedback').textContent=el('message').textContent;bankInventory();}
 await monitor();
};
el('gpt').onclick=async()=>{
 const seq=revision;say('Reviewing verified evidence with GPT…');
 try{const r=await api('advisor',{policy:policy(),expiry:val('expiry')});
 if(seq!==revision)return;
 if(plusDesk)openPlus('advice');
 el('advice').textContent=[r.recommended_strategy,...r.reasons,...r.entry_conditions,...r.invalidation_conditions,...r.risk_vetoes].join(' · ');
 say('Advisory only · expires '+stamp(r.valid_until));}
 catch(e){say(e.message);}
};
el('run').onclick=async()=>{
 try{const samples=JSON.parse(await el('samples').files[0].text());el('report').textContent=JSON.stringify((await api('replay',{samples})).report,null,2);}
 catch(e){say(e.message);}
};

const line=(a,b,c,d,color,dash='')=>'<line x1="'+a+'" y1="'+b+'" x2="'+c+'" y2="'+d+'" stroke="'+color+'" stroke-dasharray="'+dash+'"/>';
const label=(x,y,t,color='#37556d')=>'<text x="'+x+'" y="'+y+'" font-size="12" fill="'+color+'">'+esc(t)+'</text>';
const path=(pairs,color)=>'<polyline fill="none" stroke="'+color+'" stroke-width="2" points="'+pairs.map(p=>p.join(',')).join(' ')+'"/>';
const svg=body=>'<svg viewBox="0 0 1060 315">'+body+'</svg>';
function chart(){
 if(!market)return;
 const range=val('range');
 let bars=market.frames[val('frame')]?.bars||[];
 if(range&&bars.length){
  const day=86400000, end=new Date(bars.at(-1).time*1000+19800000);
  if(range==='week')end.setUTCDate(end.getUTCDate()-7);
  else{
   const d=end.getUTCDate();
   end.setUTCMonth(end.getUTCMonth()-Number(range),1);
   end.setUTCDate(Math.min(d,new Date(Date.UTC(end.getUTCFullYear(),end.getUTCMonth()+1,0)).getUTCDate()));
  }
  bars=bars.filter(b=>Math.floor((b.time*1000+19800000)/day)>Math.floor(end.getTime()/day));
 }else bars=bars.slice(-Number(val('zoom')));
 if(!bars?.length&&market.frames.day?.bars?.length){
  el('frame').value='day';bars=market.frames.day.bars.slice(-Number(val('zoom')));
 }
 if(!bars?.length){el('chart').textContent='Completed candles unavailable';return;}
 const levels=((!current||!el('layerSelected').checked)?[]:symbols()).map((k,i)=>[market.chain[k]?.strike,(i%2?'SELL ':'BUY ')+market.chain[k]?.instrument_type,i%2?'#bf3243':'#087a64']);
 levels.push(...activeLevels());
 if(el('layerWatch').checked)levels.push(...watchLevels());
 if(el('layerSelected').checked&&el('layerBreakevens').checked&&current?.roots)for(const root of current.roots)levels.push([root,'Breakeven','#915606']);
 const vwap=market.futures_metrics?.vwap;
 if(el('layerVWAP').checked&&vwap&&market.future)levels.push([vwap-market.future+market.spot,'VWAP adj.','#6d49ac']);
 const daily=market.frames.day?.bars||[];
 const asof=Date.parse(market.asof)/1000;
 const istDay=t=>Math.floor((t+19800)/86400);
 const monday=istDay(asof)-(istDay(asof)+3)%7;
 const previous=daily.filter(b=>istDay(b.time)<istDay(asof)).at(-1);
 const week=daily.filter(b=>istDay(b.time)>=monday-7&&istDay(b.time)<monday);
 if(previous)levels.push([previous.high,'Prev H','#657789'],[previous.low,'Prev L','#657789']);
 if(week.length)levels.push([Math.max(...week.map(b=>b.high)),'Week H','#4b638a'],[Math.min(...week.map(b=>b.low)),'Week L','#4b638a']);
 const opening=(market.frames['5minute']?.bars||[]).filter(b=>istDay(b.time)===istDay(asof)&&[555,560,565].includes((b.time/60+330)%1440));
 if(opening.length===3)levels.push([Math.max(...opening.map(b=>b.high)),'Open H','#936318'],[Math.min(...opening.map(b=>b.low)),'Open L','#936318']);
 const recent=bars.slice(-20);
 levels.push([Math.max(...recent.map(b=>b.high)),'20-bar H','#337978'],[Math.min(...recent.map(b=>b.low)),'20-bar L','#337978']);
 if(!el('layerSupport').checked){
  for(let i=levels.length-1;i>=0;i--)if(/^(Prev |Week |Open |20-bar )/.test(levels[i][1]))levels.splice(i,1);
 }
 const keys=['e20','e50','e200'],colors=['#ca7300','#2563eb','#8e41aa'];
 const values=bars.flatMap(b=>[b.low,b.high,...keys.map(k=>b[k])]).concat(levels.map(l=>l[0])).filter(Number.isFinite);
 const bounds=plusDesk?null:candleRange(bars);
 const lo=bounds?.lo??Math.min(...values),hi=bounds?.hi??Math.max(...values),y=p=>268-235*(p-lo)/(hi-lo||1),w=920/bars.length,x=i=>w*(i+.5);
 let out='';
 bars.forEach((b,i)=>{
  const c=b.close>=b.open?'#00846e':'#bb3649';
  out+='<g><title>'+esc(stamp(b.time*1000)+' · O '+b.open+' H '+b.high+' L '+b.low+' C '+b.close)+'</title>'+line(x(i),y(b.low),x(i),y(b.high),c)+'<rect x="'+(x(i)-w*.33)+'" y="'+y(Math.max(b.open,b.close))+'" width="'+w*.66+'" height="'+Math.max(1,Math.abs(y(b.open)-y(b.close)))+'" fill="'+c+'"/></g>';
  if(i%Math.ceil(bars.length/5)===0)out+=label(x(i),299,stamp(b.time*1000).replace(' IST',''));
 });
 keys.forEach((k,i)=>{out+=label(10+i*90,15,'EMA '+k.slice(1),colors[i]);});
 // Keep distant watch levels in the legend without compressing the candles.
 if(bounds)levels.filter(([p,t])=>Number.isFinite(p)&&/^(PE|CE) watch$/.test(t)&&(p<lo||p>hi))
  .forEach(([p,t,c],i)=>{out+=label(300+i*205,15,t+' '+n(p,0)+(p<lo?' (below chart)':' (above chart)'),c);});
 if(bounds)out+='<svg width="920" height="235" y="33" viewBox="0 33 920 235" overflow="hidden">';
 keys.forEach((k,i)=>{out+=path(bars.map((b,j)=>[x(j),y(b[k])]).filter((_,j)=>Number.isFinite(bars[j][k])),colors[i]);});
 if(bounds)out+='</svg>';
 let last=12;
 const shown=levels.filter(l=>Number.isFinite(l[0])&&(!bounds||(l[0]>=lo&&l[0]<=hi))).sort((a,b)=>b[0]-a[0]);
 shown.forEach(([p,t,c],i)=>{
  last=Math.min(285-(shown.length-i-1)*15,Math.max(last+15,y(p)));
  out+=line(0,y(p),903,y(p),c,'5 4')+line(903,y(p),920,last-4,c)+label(923,last,t+' '+n(p,0),c);
 });
 if(bounds)out+=rangeMarks(bounds,y,0,920);
 el('chart').innerHTML=svg(out);
 bankLayers(levels);
}
function cdf(x){
 const a=Math.abs(x),t=1/(1+.2316419*a);
 const tail=.39894228*Math.exp(-a*a/2)*t*(.31938153+t*(-.356563782+t*(1.781477937+t*(-1.821255978+t*1.330274429))));
 return x<0?tail:1-tail;
}
function projected(c,s,day,vol){
 let net=c.credit-c.costs;
 const t=Math.max(0,c.dte-day)/365;
 for(const l of c.legs){
  const sign=l.option_type==='CE'?1:-1,k=l.strike;
  let price=Math.max(0,sign*(s-k));
  if(t){
   if(market.quality!=='LIVE'||!market.iv||!l.iv||l.age==null||l.age>15)return null;
   const f=s*(market.forward?.price/c.spot)**((c.dte-day)/c.dte),sd=(l.iv+vol)/100*Math.sqrt(t);
   if(!l.iv||!(sd>0&&f>0))return null;
   const d=Math.log(f/k)/sd+sd/2;
   price=Math.exp(-.06*t)*sign*(f*cdf(sign*d)-k*cdf(sign*(d-sd)));
  }
  net+=price*l.quantity*(l.transaction_type==='BUY'?1:-1);
 }
 return net;
}
function payoff(){
 const c=current;if(!c)return;
 const points=plusDesk&&val('pointShock')!==''?+val('pointShock'):null;
 const day=+val('days'),vol=+val('vol'),spot=points===null?c.spot*(1+val('shock')/100):c.spot+points;
 const strikes=c.legs.map(l=>l.strike),lo=Math.min(...strikes,c.spot,spot)-400,hi=Math.max(...strikes,c.spot,spot)+400;
 const xs=[...strikes,...c.roots,spot,...Array.from({length:161},(_,i)=>lo+i*(hi-lo)/160)].sort((a,b)=>a-b);
 const series=[...new Set([0,1,5,10,day,c.dte])].filter(d=>d<=c.dte).map(d=>({d,ys:xs.map(s=>projected(c,s,d,vol))})).filter(r=>r.ys.every(Number.isFinite));
 const vs=series.flatMap(r=>r.ys),min=Math.min(...vs,0),max=Math.max(...vs,0),x=s=>85+901*(s-lo)/(hi-lo),y=p=>257-207*(p-min)/(max-min||1);
 let out=line(85,y(0),986,y(0),'#657789')+label(3,52,cash(max))+label(3,258,cash(min));
 strikes.sort((a,b)=>a-b).forEach((k,i)=>{out+=line(x(k),40,x(k),265,'#b7cbd2','3 4')+label(x(k)-18,280+15*(i%2),n(k));});
 series.forEach(({d,ys},i)=>{
  const color=d===c.dte?'#076955':['#cf6b21','#4373cd','#874fb0','#b54d76','#275369'][i];
  out+=label(85+110*i,18,d===c.dte?'Expiry':'T+'+d,color)+path(xs.map((s,j)=>[x(s),y(ys[j])]),color);
 });
 if(plusDesk&&c.condor&&c.target>0&&c.target<=c.profit)out+=line(85,y(c.target),986,y(c.target),'#088475','5 4')+label(90,y(c.target)-4,'Target '+cash(c.target));
 el('payoff').innerHTML=svg(out+line(x(spot),33,x(spot),265,'#142d45','6 3'));
 const display=s=>el('hover').textContent='Settlement '+n(s)+' · Expiry '+cash(projected(c,s,c.dte,vol))+' · T+'+day+' '+cash(projected(c,s,day,vol))+' · IV shift '+vol+' pts · Spot shock '+(points===null?val('shock')+'%':points+' points');
 const plot=el('payoff').firstChild;
 plot.onpointermove=e=>display(lo+(hi-lo)*Math.max(0,Math.min(1,(new DOMPoint(e.clientX,e.clientY).matrixTransform(plot.getScreenCTM().inverse()).x-85)/901)));
 plot.onpointerleave=()=>display(spot);display(spot);
}
el('range').onchange=()=>{
 if(val('range'))el('frame').value=val('range')==='week'?'60minute':'day';
 chart();
};
el('zoom').oninput=el('frame').onchange=()=>{el('range').value='';chart();};
el('model').oninput=e=>{
 if(plusDesk&&e.target.id==='shock')el('pointShock').value='';
 payoff();
};
el('controls').oninput=()=>{if(!plusDesk)resetIncome();clearRanking();invalidate();};
el('mode').onchange=()=>{
 el('liveNotice').hidden=false;
 el('liveNotice').textContent=mode()==='LIVE'?'MANUAL EXIT REQUIRED · LIVE · Real Kite orders. Verify your profile.':'PAPER · Simulated orders only.';
 const rescan=ranked.length&&lastScan;
 generation++;invalidate();market=null;weekendPositions=[];clearRanking();activation();
 if(plusDesk)bankRows=[];
 {
  focusBasket=null;el('levelKey').replaceChildren();
  panel.contentWindow.postMessage({type:'layers',lines:[],zones:null},'*');
  if(!plusDesk){bankUnavailable('Refreshing selected mode…');bankInventory();}
 }
 const live=mode()==='LIVE';
 el('auto').checked=false;el('auto').disabled=live&&(!plusDesk||!!el('testBasket'));
 el('modeHeading').textContent=mode()+' baskets';
 el('recordsMode').textContent=mode();
 el('review').textContent='Review '+mode()+' order';
 for(const id of ['active','journal','overview','chart','details','broker','ranking','list','stamp'])el(id).replaceChildren();
 if(rescan)load('scan',rescan);
 else if(perLot())findSpreads();
 else if(symbols().every(Boolean))load('preview');
 else deriveStrikes();
 monitor(true);
};
let checkSequence=0;
async function activation(){
 const seq=++checkSequence;activationReady=false;
 el('activationStatus').textContent='Checking…';
 updateReview();
 for(const id of ['pending','passed','checkedAt'])el(id).replaceChildren();
 try{
  const {checks,asof,bank_test}=await api('activation');
  if(seq!==checkSequence)return;
  const pending=checks.filter(c=>!c.ok),count=pending.filter(c=>c.scope!=='optional').length;
  const status=el('activationStatus');
  activationReady=count===0;
  status.className=count?'bad':'good';
  status.textContent=count?count+' pending · LIVE entries blocked':'Activation checks passed · basket review required';
  if(!plusDesk&&bank_test)status.textContent+=' · LIVE TEST restriction · One real 1-lot iron condor today · Both hedges first';
  if(plusDesk&&el('testBasket'))status.textContent+=' · LIVE TEST restriction · One manual 1-lot iron condor attempt per IST day. Leave automatic exits off.';
  el('pending').innerHTML=pending.map(c=>'<p class="note"><b>'+esc(c.label)+'</b> · '+esc(c.fix)+'</p>').join('');
  el('passed').textContent=checks.filter(c=>c.ok).map(c=>c.label).join(' · ')||'None verified';
  el('checkedAt').textContent='Checked '+stamp(asof)+'.';
 }catch(e){if(seq===checkSequence)el('activationStatus').textContent='Unverified · '+e.message;}
 finally{if(seq===checkSequence)updateReview();}
}
el('checkLive').onclick=activation;
/* checks */
activation();startDesk();monitor(true);
refreshChecks();
if(plusDesk)setInterval(()=>{if(!document.hidden)refreshChecks();},30000);
setInterval(()=>{if(!document.hidden&&(tracking||el('active').querySelector('[data-close]')))monitor();},5000);
