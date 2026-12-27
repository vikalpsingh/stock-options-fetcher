// Keep the chart and ticket mounted when switching views.
let bankRows=[],plusDirty=false;
const plusTabs=el('plusTabs');
function openPlus(id,focus=false){
 const target=el(id);
 const panel=target?.closest('[role="tabpanel"]');
 if(!panel)return;
 for(const tab of plusTabs.children){
  const selected=tab.getAttribute('aria-controls')===panel.id;
  tab.setAttribute('aria-selected',String(selected));
  tab.tabIndex=selected?0:-1;
  el(tab.getAttribute('aria-controls')).hidden=!selected;
  if(selected&&focus)tab.focus({preventScroll:true});
 }
 for(let node=target;node&&node!==panel;node=node.parentElement)if(node.tagName==='DETAILS')node.open=true;
 if(plusTabs.getBoundingClientRect().top<0)plusTabs.scrollIntoView({block:'start'});
 window.dispatchEvent(new Event('resize'));
}
function plusLayout(){
 const section=id=>el(id).closest('section');
 const header=el('mode').closest('.row');
 header.id='deskHeader';
 header.querySelector('h1').insertAdjacentHTML('afterend','<strong id="plusPulse">Waiting for NIFTY market data</strong>');
 plusTabs.insertAdjacentHTML('afterend','<details id="plusSettings"><summary>Settings &amp; help</summary></details>');
 const settings=el('plusSettings');
 settings.append(section('startChecks'),section('checkLive'),el('tradeFocus'),flow,el('steps'));
 if(el('testSelected'))settings.prepend(el('testSelected'),el('testNotice'));
 settings.insertAdjacentHTML('beforeend','<label>Straddle approximation coefficient<input type="number" min="0.01" step="0.01" id="moveFactor" value="0.8"></label>');
 el('moveFactor').onchange=chart;
 const views=['TRADE','MARKET RISK','POSITIONS','HISTORY'].map((name,i)=>{
  const tab=document.createElement('button'),view=document.createElement('div');
  tab.id='plusTab'+i;tab.setAttribute('role','tab');tab.textContent=name;
  view.id='plusView'+i;view.setAttribute('role','tabpanel');view.setAttribute('aria-labelledby',tab.id);
  tab.setAttribute('aria-controls',view.id);
  tab.onclick=()=>openPlus(view.id,true);
  tab.onkeydown=e=>{
   const next={ArrowRight:(i+1)%4,ArrowLeft:(i+3)%4,Home:0,End:3}[e.key];
   if(next!==undefined){e.preventDefault();plusTabs.children[next].click();}
  };
  plusTabs.append(tab);plusTabs.parentElement.append(view);
  return view;
 });
 const [trade,risk,positions,history]=views;
 const oldChart=section('bankPanel'),oldMovement=section('movement');
 const basket=section('bestBasket'),control=el('configuration'),configSection=section('configuration');
 const {plot,pick}=chartBoard(trade,section);
 const scenarios=section('payoff');
 const payoff=document.createElement('details');
 payoff.innerHTML='<summary>Payoff and scenarios · spot, IV and days forward</summary>';
 payoff.append(scenarios);plot.insertBefore(payoff,el('movement'));
 plot.append(el('advice'));
 const manual=document.createElement('details');
 manual.innerHTML='<summary>Manual strikes and exit authorization</summary>';
 manual.append(section('controls'));
 const advanced=document.createElement('details');
 advanced.id='plusAdvanced';
 advanced.innerHTML='<summary>Advanced risk, targets and scanners</summary>';
 const row=el('optimizer').closest('.row');
 const fields=control.querySelectorAll(':scope > .grid');
 const core=document.createElement('div');core.className='grid';
 for(const key of ['otm','gap','width_mode','basis','target','per_lot'])core.append(el(key).closest('label'));
 advanced.append(fields[1],el('derive').closest('.row'),el('budgets'),el('rescan'),el('weightedScan'),el('resetCondor'));
 fields[0].after(core,advanced);
 control.querySelector('h3').hidden=true;
 row.querySelector('small').textContent='1–4 lots · ₹10,000 per lot · ₹25,000 basket ceiling · 20–45 calendar days for condors';
 el('generateCondor').textContent='Generate NIFTY balanced iron condor';
 row.insertAdjacentHTML('beforebegin','<button id="plusBest">GENERATE BEST BASKET</button>');
 el('plusBest').onclick=()=>{
  if(val('strategy')===balancedChoice){
   const confirmed=market?.weights?.count===50&&market.weights.side;
   const bias=market?.regime||'';
   if((confirmed==='PE'&&bias.endsWith('BULL'))||(confirmed==='CE'&&bias.endsWith('BEAR')))findSpreads();
   else generateCondor();
  }
  else load('scan',{find:true,side:chosenSide()});
 };
 el('generateCondor').onclick=()=>{el('optimizer').value='BALANCED';generateCondor();};
 control.addEventListener('input',()=>{plusDirty=true;});
 el('optimizer').onchange=()=>{
  const [otm,p]=({BALANCED:[3,90],CONSERVATIVE:[4,95],HIGHER_CREDIT:[3,80]})[val('optimizer')];
  el('otm').value=otm;el('percentile').value=p;el('years').value=2;
  el('width_mode').value='AUTO';generateCondor();
 };
 for(const key of ['gap','pe_gap','ce_gap','width_mode','otm','pe_otm','ce_otm']){
  el(key).onchange=()=>val('strategy')===balancedChoice?generateCondor():deriveStrikes();
 }
 el('saveConfig').disabled=false;
 pick.prepend(el('decision'));
 pick.append(configSection,basket,manual);
 el('bestBasket').after(el('comparison'));
 el('review').hidden=true;
 const costs=document.createElement('details');
 costs.innerHTML='<summary>Risk, execution costs and stress scenarios</summary>';costs.append(section('risk'));
 pick.append(costs);
 trade.append(section('ranking'),el('premiumChoices'));
 risk.append(section('overview'));
 positions.append(section('active'));
 el('broker').before(Object.assign(document.createElement('p'),{id:'plusExposure'}));
 history.append(section('journal'));
 oldChart.remove();oldMovement.remove();
 el('recalc').textContent='Recalculate movement';
 advanced.prepend(el('saveConfig'));
 configSection.querySelector('h2').hidden=true;
 el('deskExpand').textContent='Expand chart';
 el('plusBest').after(fields[0]);
 const compact=document.createElement('div');
 compact.className='grid';
 compact.append(el('optimizer').closest('label'),el('width_mode').closest('label'));
 fields[0].after(compact);
 advanced.prepend(el('per_lot').closest('label'));
 core.after(el('generateCondor'));
 control.append(row);
 openPlus('bankPanel');
}
function compactOverview(){
 const root=el('overview');
 const fields=new Map([...root.querySelectorAll('.metrics>div')].map(d=>[d.firstChild.textContent,d]));
 const more=document.createElement('details');
 more.innerHTML='<summary>Price ranges, timing &amp; coverage</summary><div class="metrics"></div>';
 const main=document.createElement('div');
 main.className='metrics';
 for(const key of ['NIFTY 50','Regime','15m / hourly / daily','India VIX','ATM IV','Daily ±','Expiry ±','Remaining','NIFTY 50 coverage','Advancing weight','Declining weight','Session']){
  if(fields.has(key))main.append(fields.get(key));
  fields.delete(key);
 }
 for(const key of ['Weight source','2027 calendar','Quotes'])fields.delete(key);
 more.lastChild.append(...fields.values());
 root.replaceChildren(main,more);
}
let sourcePoll;
async function showSources(refresh=false){
 clearTimeout(sourcePoll);
 try{
  const r=await api('reference',{refresh});
  const block=(item,title)=>'<div><a href="'+esc(item.url)+'" target="_blank" rel="noopener">'+title+'</a> · <strong class="'+(item.valid?'good':'bad')+'">'+
   (item.busy?'Updating…':item.valid?'Verified':'Unverified')+'</strong><br>Last success '+(item.success?esc(stamp(item.success)):'—')+
   (item.error?' · '+esc(item.error)+(item.checked?' · Checked '+esc(stamp(item.checked)):''):'')+'</div>';
  el('sources').innerHTML=block(r.weights,'NSE free float')+block(r.holidays,'NSE holidays 2027')+
    '<div><a target="_blank" rel="noopener" href="'+esc(r.members)+'">Nifty Indices membership</a><br>Market observation '+(r.observed?esc(stamp(r.observed)):'—')+'</div>';
  if(r.weights.busy||r.holidays.busy)sourcePoll=setTimeout(showSources,2000);
  else if(r.weights.valid&&market?.weights&&!market.weights.source)el('sources').lastChild.append(' · Refresh market to apply weights');
 }catch(e){el('sources').textContent='Reference status unavailable. Refresh market to retry.';}
}
el('refresh').addEventListener('click',()=>showSources(true));
showSources();

function renderDrivers(){
 if(!market||!el('plusPulse'))return;
 const w=market?.weights;
 const signed=(x,d)=>esc((x>0?'+':'')+n(x,d));
 const tiles=(w?.drivers||[]).map(r=>
  '<div><strong>'+esc(r.symbol)+'</strong> · '+pct(r.weight)+' weight<br><b class="'+(r.impact>0?'good':'bad')+'">'+signed(r.impact,3)+' pp</b> · '+signed(r.change,2)+'%</div>').join('');
 const complete=w?.count===50&&Number.isFinite(w.net);
 const summary=complete?'Up '+pct(w.positive)+' · Down '+pct(w.negative)+' · Net '+signed(w.net,3)+' pp':'Incomplete coverage · '+(w?.count||0)+'/50';
 const frames=market?.intelligence?.frames||{};
 const chips=[['Monthly',market?.long_frames?.Monthly],['Weekly',market?.long_frames?.Weekly],['Daily',frames.day],['1h',frames['60minute']],['15m',frames['15minute']],['5m',frames['5minute']]];
 const ribbon='<div class="trendRibbon">'+chips.map(([label,row])=>'<span>'+label+' <b class="'+(row?.bias==='BULL'?'good':row?.bias==='BEAR'?'bad':'')+'">'+esc(row?.bias||'—')+'</b></span>').join('')+'</div>';
 const rules='<details><summary>How the basket is chosen · Chart '+esc(market?.intelligence?.direction||'—')+' · Scanner '+esc(market?.regime||'—')+'</summary>'+
  '<p>The daily and intraday chart must agree with the scanner. PE needs bullish support from at least one longer trend, no bearish longer trend, at least 60% advancing weight and positive net impact. CE reverses these conditions.</p>'+
  '<p>Iron Condor requires sideways direction, mixed weekly and monthly signals, less than 60% weight on each side and net impact within ±0.25 pp. Only aligned, eligible baskets compete. Ranking considers risk, reward, liquidity, volatility data and delta fit.</p></details>';
 const html=w?ribbon+rules+'<div class="driverTitle">Top stock drivers · '+summary+'</div>'+
  '<div class="drivers">'+tiles+'</div><small>Snapshot · '+esc(stamp(market.asof))+
  ' · Estimated contribution in percentage points (pp) = weight × daily change / 100. Largest absolute contributions first.</small>':'';
 el('marketDrivers').innerHTML=html;
 el('compareDrivers').innerHTML=ribbon;
 const wside=w?.count===50?w.side:null;
 const direction=market.intelligence?.direction||market.regime||'UNKNOWN';
 const match=scanMatch?.id&&ranked.find(c=>c.eligible&&c.id===scanMatch.id);
 const recommendation=match&&match.side===wside&&performance.now()<matchDeadline?
  ({PE:'PE hedged',CE:'CE hedged',BOTH:'Iron condor'})[wside]:'NO TRADE';
 const reconciled=market.reconciliation;
 el('plusExposure').textContent=reconciled==null?'LIVE ownership unverified. Refresh market.':
  reconciled.map(r=>r.expiry+' · '+r.summary).join(' | ')||'No NIFTY options in the broker snapshot.';
 el('plusPulse').textContent='NIFTY '+n(market.spot)+' · VIX '+n(market.vix)+' · '+market.session.status+' · '+direction+' · '+recommendation+' · Capacity '+cash(market.remaining)+' · '+stamp(market.asof);
}

// Keep the original controls and status updates, with direct navigation to each phase.
const flow=document.createElement('details');
flow.innerHTML='<summary>Balanced condor · 12-step trading guide</summary><ol>'+[
 'Refresh market data','Recalculate movement','Check NIFTY direction and breadth','Set profile, expiry and lots',
 'Generate the condor','Compare Greeks, credit and risk','Review PAPER or LIVE and confirm after countdown',
 'Submit protective BUYs','Verify hedge fills','Submit covered SELLs','Reconcile positions and MTM',
 'Buy back shorts, then release hedges and reconcile'
].map(label=>'<li>'+label+'</li>').join('')+'</ol>';

el('weightedScan').onclick=()=>{showSources(true);findSpreads();};

let frameRequest=0;
async function loadLongFrames(){
 const root=el('details'),body=root.querySelector('tbody');
 if(!body||body.querySelector('.longFrame'))return;
 const seq=++frameRequest;
 const note=document.createElement('small');
 note.textContent='Loading completed weekly and monthly candles…';
 root.prepend(note);
 try{
  const saved=market?.long_frames;
  const result=saved?.Weekly&&saved?.Monthly?{frames:saved}:await api('long-frames',{mode:'PAPER'});
  if(seq!==frameRequest||!body.isConnected)return;
  body.insertAdjacentHTML('afterbegin',Object.entries(result.frames).map(entry=>
   '<tr class="longFrame">'+frameRow(entry).map(v=>'<td>'+v+'</td>').join('')+'</tr>').join(''));
  note.textContent='Weekly and monthly direction uses completed periods only. Dates show the last included trading day. Both directions inform the basket highlight during scans.';
 }catch(e){
  note.textContent='Weekly and monthly data unavailable. ';
  const retry=document.createElement('button');
  retry.textContent='Retry history';retry.onclick=()=>{note.remove();loadLongFrames();};
  note.append(retry);
 }
}
el('details').closest('details').addEventListener('toggle',e=>{
 if(e.target.open)loadLongFrames();
});

function showMarketBasket(c,order){
 const box=el('marketBasket');
 const title={PE:'Bull put spread',CE:'Bear call spread',BOTH:'Iron Condor'}[c.side];
 box.innerHTML='<div class="row"><strong>'+title+'</strong><small>'+esc(c.expiry)+' · '+c.lots+' lot(s) · '+c.legs[0].quantity+' units per leg</small>'+
  (c.side==='BOTH'?testButton(ranked.indexOf(c)):'')+
  '<button id="marketOrder">Place Order · '+mode()+'</button></div>'+spreadStrikes(c)+
  metrics({'Gross premium':cash(c.credit),'Expiry POP':c.pop==null?'Unavailable':pct(c.pop),
   'Max net profit':cash(c.profit),'Max loss':cash(c.loss),'Required margin':c.margin==null?'Unavailable':cash(c.margin)})+
  '<small>Review refreshes prices. Confirm the risk and wait 10 seconds before submitting.</small>';
 box.hidden=false;
 const button=el('marketOrder');
 button.disabled=order.disabled;
 button.onclick=()=>{
  if(!order.isConnected||order.disabled||scanMatch?.id!==c.id||performance.now()>=matchDeadline){
   showMatch();
   return;
  }
  order.click();
 };
}

function plusPreview(c){
 const box=el('bestBasket'),g=c.condor?.greeks||{};
 const blocks=[...new Set(c.blocks)];
 const feasible=c.target>0&&c.target<=c.profit;
 const status=market.research?'RESEARCH ONLY':c.eligible?'ELIGIBLE FOR REVIEW':'BLOCKED';
 el('placeBasket').textContent='REVIEW & PLACE BASKET · '+mode();
 box.insertAdjacentHTML('beforeend','<p class="'+(c.eligible?'good':'bad')+'">'+esc(status)+' · '+esc(c.expiry)+'</p>'+
  metrics({'Target':feasible?cash(c.target):'TARGET NOT FEASIBLE','Stage / cap':cash(c.stage_loss)+' / '+cash(c.stage_cap),
   'Round trip':cash(c.costs),'Funds':cash(market.funds),'Expiry cap':cash(c.budget.basket_limit),
   'Risk-approved lots':c.allowed_lots?.join(', ')||'None verified','Net Δ / lot':n(g.delta==null?null:g.delta/c.lots,2),'Breakevens':c.roots.map(x=>n(x)).join(' / ')||'—'})+
  (blocks.length?'<details><summary>'+esc(blocks[0])+(blocks.length>1?' · +'+(blocks.length-1):'')+'</summary><ul>'+blocks.slice(1).map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul></details>':'')+
  '<div class="alignCard" id="plusAlignment"></div><div class="row" id="adjustWing"></div>');
 const adjust=el('adjustWing');
 if(c.edge){
  const e=c.edge;
  adjust.insertAdjacentHTML('beforebegin','<details><summary>Trading Edge '+n(e.total)+'/100 · '+esc(e.label)+'</summary><p>Rule-based / unvalidated · '+pct(e.coverage)+' evidence coverage. No assumed expectancy or event points.</p>'+
   esc(Object.entries(e.points).map(([k,v])=>k+' '+(v==null?'unavailable':n(v)+' / '+e.weights[k])).join(' · '))+'</details>');
 }
 if(!feasible&&c.profit>0)adjust.insertAdjacentHTML('beforebegin','<p>Maximum '+cash(c.profit)+' · Consider '+cash(c.profit*.55)+' at 55% capture. Your target is unchanged.</p>');
 for(const kind of ['PE','CE']){
  if(!c.budget.sides[kind])continue;
  const b=document.createElement('button');b.className='light';b.textContent=kind+' wing · 100 pts farther';
  b.onclick=()=>changeWing(c,kind);adjust.append(b);
 }
 for(const [name,run] of [['Reduce width',()=>changeWing(c,null)],['Rebalance',()=>c.condor?generateCondor():deriveStrikes()]]){
  const b=document.createElement('button');b.className='light';b.textContent=name;b.onclick=run;adjust.append(b);
 }
}
function alignment(c){
 const node=el('plusAlignment');
 if(!node||!c)return;
 const w=market.weights,confirmed=w?.count===50&&w.side;
 const trend=market.intelligence?.direction,side=c.side;
 const known=watchLevels().length&&confirmed&&trend&&market.iv>0;
 const rows=Object.entries(c.budget.sides).map(([kind,leg])=>{
  const sign=kind==='PE'?-1:1;
  const watch=watchLevels().length?study.levels[kind]?.strike:null;
  const gap=watch?sign*(leg.short-watch):null;
  const expected=market.iv&&watchLevels().length?c.spot*market.iv/100*Math.sqrt(study.horizon/252):null;
  const distance=sign*(leg.short-c.spot);
  const bars=market.frames.day?.bars?.slice(-20)||[];
  const bound=bars.length?(sign===1?Math.max(...bars.map(b=>b.high)):Math.min(...bars.map(b=>b.low))):null;
  return {ok:gap!=null&&gap>=0&&expected!=null&&distance>=expected,known:gap!=null,
   text:kind+' · Watch clearance '+n(gap)+' pts · IV boundary '+n(expected?distance-expected:null)+' pts · 20-day boundary '+n(bound?sign*(leg.short-bound):null)+' pts · Wing loss '+cash(leg.loss)};
 });
 const adverse=(side==='PE'&&confirmed==='CE')||(side==='CE'&&confirmed==='PE');
 const label=!known||rows.some(r=>!r.known)?'INSUFFICIENT EVIDENCE':adverse?'COUNTERTREND':
   c.aligned&&confirmed===side&&rows.every(r=>r.ok)?'ALIGNED':'PARTIALLY ALIGNED';
 node.innerHTML='<b>Chart alignment · '+label+'</b><p>'+esc((trend||'Trend unavailable')+' · '+(confirmed||'No weighted confirmation')+' · '+(study?.horizon||'—')+' study sessions')+'</p>'+
  rows.map(r=>'<p>'+esc(r.text)+'</p>').join('')+'<small>Positive clearance means farther OTM. Research only.</small>';
}
function changeWing(c,kind){
 if(c!==current)return;
 const choices=Object.values(market.chain);
 const symbols=[];
 for(const k of ['PE','CE']){
  const wing=c.budget.sides[k];
  if(!wing)continue;
  const sign=k==='PE'?-1:1;
  const short=wing.short+(kind===k?sign*100:0);
  const widths=kind?[wing.width]:Array.from(el('gap').options,o=>+o.value).filter(x=>x<wing.width).sort((a,b)=>b-a);
  const listed=strike=>choices.find(r=>r.instrument_type===k&&r.strike===strike&&r.expiry===c.expiry);
  const sell=listed(short),buy=widths.map(width=>listed(short+sign*width)).find(Boolean);
  if(!sell||!buy||sell.lot_size!==buy.lot_size){note('No matching listed '+k+' wing. Existing selection retained.');return;}
  symbols.push(buy.tradingsymbol,sell.tradingsymbol);
 }
 configuredSelection=true;
 load('preview',{symbols,expiry:c.expiry});
}

function compactBlocks(c){
 const own=c.blocks.filter(reason=>!market.blocks.includes(reason));
 return [own.find(b=>b.includes('TARGET NOT FEASIBLE'))||own[0],own.length>1?'More checks in selected basket':'',c.blocks.length>own.length?'Account checks pending':''].filter(Boolean).join(' · ');
}
