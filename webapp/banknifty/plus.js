// Keep the existing elements mounted, including the chart iframe and order dialog.
const plusViews=[
 ['Market','overview'],['Watch levels','movement'],['Strategy','configuration'],
 ['Chart','bankPanel'],['Compare','ranking'],['Basket','bestBasket','controls'],
 ['Risk & order','risk'],['Payoff','payoff'],['Positions','active'],['History','journal'],
 ['LIVE setup','activationStatus']
];
const plusTabs=el('plusTabs');
function openPlus(id,focus=false){
 const panel=el(id).closest('section');
 if(!panel)return;
 const tab=el(panel.getAttribute('aria-labelledby'));
 if(!tab)return;
 for(const b of plusTabs.children){
  const selected=b===tab;
  b.setAttribute('aria-selected',String(selected));
  b.tabIndex=selected?0:-1;
  for(const key of b.getAttribute('aria-controls').split(' '))el(key).hidden=!selected;
 }
 if(focus)tab.focus({preventScroll:true});
 if(plusTabs.getBoundingClientRect().top<0)plusTabs.scrollIntoView({block:'start'});
 window.dispatchEvent(new Event('resize'));
}
plusViews.forEach(([name,...ids],i)=>{
 const button=document.createElement('button');
 button.textContent=name;
 button.id='plusTab'+i;
 button.setAttribute('role','tab');
 button.setAttribute('aria-controls',ids.map(id=>{
  const panel=el(id).closest('section');
  panel.id='view-'+id;
  panel.setAttribute('role','tabpanel');
  panel.setAttribute('aria-labelledby',button.id);
  return panel.id;
 }).join(' '));
 button.onclick=()=>openPlus(ids[0],true);
 button.onkeydown=e=>{
  const count=plusViews.length;
  const target={ArrowRight:(i+1)%count,ArrowLeft:(i+count-1)%count,Home:0,End:count-1}[e.key];
  if(target!==undefined){e.preventDefault();plusTabs.children[target].click();}
 };
 plusTabs.append(button);
});
openPlus('overview');
for(const id of ['recalc','direction']){
 const control=el(id);
 el('refresh').parentElement.append(control);
 if(id==='recalc')control.addEventListener('click',()=>openPlus('movement'));
}
for(const id of ['scan','find','spreads','rescan']){
 el(id).addEventListener('click',()=>openPlus('ranking'));
}
for(const id of ['derive','riskAgain'])el(id).addEventListener('click',()=>openPlus('controls'));
el('preview').addEventListener('click',()=>openPlus('risk'));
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
 for(const id of ['marketDrivers','compareDrivers'])el(id).innerHTML=html;
}

// Keep the original controls and status updates, with direct navigation to each phase.
const flow=document.createElement('details');
flow.innerHTML='<summary>Balanced condor · 12-step trading guide</summary><ol>'+[
 'Refresh market data','Recalculate movement','Check NIFTY direction and breadth','Set profile, expiry and lots',
 'Generate the condor','Compare Greeks, credit and risk','Review PAPER or LIVE and confirm after countdown',
 'Submit protective BUYs','Verify hedge fills','Submit covered SELLs','Reconcile positions and MTM',
 'Buy back shorts, then release hedges and reconcile'
].map(label=>'<li>'+label+'</li>').join('')+'</ol>';
el('steps').after(flow);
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
