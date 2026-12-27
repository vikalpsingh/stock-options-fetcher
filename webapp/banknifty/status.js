// BANKNIFTY only. All submissions go through the existing journal controls.
let bankRows=[],bankTimer=null,inventoryVersion=0,bankSession=null;
function bankView(pnl,risk=false,logs=false,history=false){
 el('bankHistory').hidden=!history;
 el('bankHistoryTab').setAttribute('aria-pressed',String(history));
 el('bankLogs').hidden=!logs;
 el('bankLogsTab').setAttribute('aria-pressed',String(logs));
 el('bankMarket').hidden=!risk;
 el('bankMarketTab').setAttribute('aria-pressed',String(risk));
 el('bankTrading').hidden=pnl||risk||logs||history;
 el('bankPnl').hidden=!pnl;
 el('bankTradeTab').setAttribute('aria-pressed',String(!pnl&&!risk&&!logs&&!history));
 el('bankPnlTab').setAttribute('aria-pressed',String(pnl));
 if(pnl){bankInventory();monitor(true);}
 window.dispatchEvent(new Event('resize'));
}
async function refreshBankLogs(){
 el('refreshLogs').disabled=true;
 el('logRows').replaceChildren();
 el('logStatus').textContent='Reading local events…';
 try{
  const data=await api('kite-logs');
  const events=data.events.filter(e=>!el('ordersOnly').checked||['App','orders','order_history','place_order','modify_order','cancel_order'].includes(e.method));
  el('logStatus').textContent=(data.calendar?'2027 NSE calendar · '+data.calendar+' · ':'')+events.length+' events · newest first';
  el('logRows').innerHTML=events.length?table(['IST','Mode','Action','Group','Request','Leg','Response / decision','ms'],
   events.map(e=>[e.at,e.mode,e.action,e.group,e.method,e.detail,e.result,e.ms].map(x=>esc(String(x))))):
   '<p>No matching events. Refresh market under Strategy &amp; orders, then refresh logs.</p>';
 }catch{el('logStatus').textContent='Logs unavailable. Check the selected profile and reload the updated app.';}
 finally{el('refreshLogs').disabled=false;}
}
el('bankLogsTab').onclick=()=>{bankView(false,false,true);refreshBankLogs();};
el('refreshLogs').onclick=el('ordersOnly').onchange=refreshBankLogs;
el('bankPnlTab').onclick=()=>bankView(true);
el('bankTradeTab').onclick=()=>bankView(false);
function bankDirection(m){
 const v=m.frames['15minute']?.values||{},moves=Object.values(m.breadth).filter(Number.isFinite);
 const current=!m.research&&m.quality==='LIVE';
 const regime=current?m.regime:(m.frames.day?.bias||'UNVERIFIED');
 el('bankPulse').textContent=n(m.spot)+' · '+m.session.status+' · '+(current?m.regime:'Last daily '+(m.frames.day?.bias||'unverified'))+' · '+stamp(m.spot_time);
 const risk=side=>{
  if(regime.endsWith('BULL'))return side==='CE'?'Upside pressure':'Watch for reversal';
  if(regime.endsWith('BEAR'))return side==='PE'?'Downside pressure':'Watch for reversal';
  return regime==='SIDEWAYS'?'Watch for breakout':regime==='VOLATILITY_EXPANSION'?'Volatility expanding':'Direction unconfirmed';
 };
 const s=m.desk_signal;
 const ready=s&&s.version===m.asof&&s.decision;
 const title=ready?({SELL_PE_SPREAD:'PE SELL · HEDGED',SELL_CE_SPREAD:'CE SELL · HEDGED',SELL_IRON_CONDOR:'BOTH · BALANCED IRON CONDOR',NO_TRADE:'NO TRADE'})[ready.primary]:'Direction unverified';
 el('deskEvidence').querySelector('summary').textContent=title+' · '+(ready?ready.confidence+' rule alignment':'Refresh scan');
 el('deskSignal').textContent=ready?[...ready.reasons,...ready.risks,ready.confirmation,s.breadth.error,'Research only. Separate order review required.'].filter(Boolean).join(' · '):'No matching directional snapshot.';
 el('bankTime').textContent=(current?'Snapshot':'Historical or unverified')+' · '+stamp(m.spot_time);
 el('bankTrend').innerHTML=metrics({'Direction':esc(regime.replaceAll('_',' ')),'15m ADX':n(v.adx14),
  '+DI / −DI':n(v.plus_di)+' / '+n(v.minus_di),'15m RSI':n(v.RSI14),'Short CE':risk('CE'),'Short PE':risk('PE')});
 el('bankRisk').innerHTML=metrics({'NIFTY BANK':n(m.spot)+' · '+pct(m.change),'5m / 15m / 1h / day':
  ['5minute','15minute','60minute','day'].map(k=>esc(m.frames[k]?.bias||'—')).join(' / '),
  'Banks up / down · sample':moves.length?moves.filter(v=>v>0).length+' / '+moves.filter(v=>v<0).length+' of '+moves.length:'—',
  'Futures / VWAP':n(m.future)+' / '+n(m.futures_metrics?.vwap),'ATM IV':pct(m.iv),'Index risk':cash(m.risk),
  'Remaining allowance':cash(m.remaining),'Monthly guard':esc(m.monthly)})+
  '<small>Five-bank sample, unweighted. Direction uses completed candles. '+esc(m.blocks.join(' · '))+'</small>';
}
async function bankMood(){
 const box=el('bankMood');
 try{
  const r=await fetch('/market-mmi',{cache:'no-store'}),data=await r.json();
  if(!r.ok||!data.ok||!Number.isFinite(data.value)||data.value<0||data.value>100)throw Error();
  box.innerHTML='<h2>'+n(data.value)+' / 100 · '+esc(data.zone)+'</h2><meter min="0" max="100" value="'+data.value+
   '" style="width:100%"></meter><p>Checked '+esc(stamp(Date.now()))+'</p>';
 }catch{box.textContent='Sentiment unavailable';}
}
async function bankInventory(){
 const seq=++inventoryVersion,box=el('bankInventory');
 bankSession=null;
 el('bankWhole').replaceChildren();
 el('bankExpiry').disabled=true;
 el('reviewExpiry').disabled=true;
 el('expiryNote').textContent='';
 el('brokerPair').hidden=true;
 el('pairEvidence').replaceChildren();
 el('niftyContext').textContent='NIFTY 50 · unverified';
 box.textContent='Refreshing Kite holdings…';
 try{
  const {rows,asof,nifty_change,pending,payoffs,spot,session,exposure=[]}=await api('holdings');
  if(seq!==inventoryVersion)return;
  bankSession=session;
  if(Number.isFinite(nifty_change))el('niftyContext').textContent='NIFTY 50 · '+(nifty_change>0?'Up ':nifty_change<0?'Down ':'Flat ')+pct(Math.abs(nifty_change))+' vs previous close · '+stamp(asof);
  const select=el('bankExpiry'),previous=select.value,dates=[...new Set(rows.map(r=>r.expiry).filter(Boolean))].sort();
  select.replaceChildren(new Option('All expiries',''),...dates.map(d=>new Option(d,d)));
  select.value=dates.includes(previous)?previous:!previous&&dates.length===1?dates[0]:'';
  select.disabled=!dates.length;
  select.onchange=()=>{
   if(mode()==='LIVE'){
    el('bankPair').value='';
    managedSelection(bankRows);
   }
   const visible=rows.filter(r=>!select.value||r.expiry===select.value);
   const contracts=visible.filter(p=>['PE','CE'].includes(p.kind));
   const names=contracts.map(p=>p.symbol);
   const conflicts=pending?.filter(o=>names.includes(o.symbol)||o.side==='SELL');
   const reason=!rows.length?'No open contracts.':!select.value?'Choose one expiry.':
    !contracts.length?'No open options for this expiry.':
    contracts.some(p=>p.product!=='NRML')?'Only NRML options are supported.':
    !conflicts?'Order book unavailable.':conflicts.length?conflicts.length+' outstanding orders require reconciliation.':
    sessionStorage.getItem(exitKey)?'Resume the previous confirmed close first.':
    mode()!=='LIVE'?'Switch to LIVE to review external exits.':
    session!=='MARKET_OPEN'?'Regular session closed or unverified. Refresh holdings during trading hours.':'';
   el('reviewExpiry').disabled=!!reason;
   el('expiryNote').textContent=reason||'Review all '+names.length+' option positions for '+select.value+'. Other expiries are excluded.';
   el('reviewExpiry').onclick=()=>openExternal({scope:'expiry',expiry:select.value,symbols:names});
   brokerPairs(visible,pending);
   bankPairEvidence(visible,pending);
   const total=k=>visible.every(r=>Number.isFinite(r[k]))?cash(visible.reduce((sum,r)=>sum+r[k],0)):'Unavailable';
   box.innerHTML='<p>Kite · '+stamp(asof)+' · '+visible.length+' open positions</p>'+
    metrics({'Open shorts':visible.filter(r=>r.qty<0).length,'Open longs':visible.filter(r=>r.qty>0).length,
     'Open position MTM':total('mtm'),'Broker P&L · open rows':total('pnl')})+
    (visible.length?'<details open><summary>Risk repair · Kite quantities vs LIVE ledger</summary>'+
      (exposure.filter(r=>!select.value||r.expiry===select.value).map(r=>'<p>'+esc(r.expiry+' · '+r.summary)+'</p>').join('')||'Ledger comparison unavailable')+
      '<small>Check pending fills first. Verify expiry, product and ownership before using the exit review. Economic coverage alone does not assign a hedge.</small></details>':'')+
    (visible.length?bankPositionDisplay(visible,payoffs,spot,pending):
     '<p>No open BANKNIFTY contracts. No spread available to close.</p>');
   box.querySelectorAll('.bnCurve').forEach(bindSettlement);
   box.querySelectorAll('[data-manage-leg]').forEach(button=>button.onclick=()=>{
    const leg=visible[Number(button.dataset.manageLeg)];
    if(!leg||!leg.expiry)return;
    if(!select.value){select.value=leg.expiry;select.onchange();}
    const kind=el('pairKind'),short=el('brokerShort');
    kind.value=leg.kind;kind.onchange();
    if(leg.qty<0){
     short.value=String(visible.filter(p=>p.expiry===leg.expiry).indexOf(leg));
     short.onchange();
    }else el('matchResult').textContent='Choose the short that owns this hedge before reviewing a close.';
    el('brokerPair').scrollIntoView({block:'center'});
   });
  };
  select.onchange();
 }catch(e){if(seq===inventoryVersion)box.textContent='Kite inventory unavailable · '+e.message;}
}
function plTone(value){
 return '<span class="'+(value<0?'bnLoss':value>0?'bnGain':'')+'">'+cash(value)+'</span>';
}
function bankPositionDisplay(rows,payoffs,spot,pending){
 let html='<h3>Open positions · Expiry payoff &amp; risk</h3>';
 for(const expiry of new Set(rows.map(r=>r.expiry))){
  const legs=rows.filter(r=>r.expiry===expiry);
  const p=payoffs?.[expiry]?.svg?payoffs[expiry]:inventoryCurve(legs,spot);
  const bound=v=>Number.isFinite(v)?cash(v):esc(v);
  const nearest=kind=>{
   const distances=legs.filter(l=>l.kind===kind&&l.qty<0).map(l=>(spot-l.strike)*(kind==='PE'?1:-1));
   if(!spot||!distances.length)return '—';
   const d=Math.min(...distances);
   return n(d)+' pts ('+pct(d/spot*100)+')';
  };
  html+='<article class="bnCurve"><div class="row"><strong>'+esc(expiry||'Unknown expiry')+'</strong>';
  if(!p.error){
   const warnings=p.notice?[p.notice]:[];
   for(const kind of ['PE','CE']){
    const group=legs.filter(l=>l.kind===kind);
    const gap=group.reduce((a,l)=>a+l.unmatched,0),extra=group.reduce((a,l)=>a+l.free,0);
    if(gap)warnings.push(n(gap)+' unmatched short '+kind+' units');
    if(extra)warnings.push(n(extra)+' unallocated long '+kind+' units');
   }
   if(!pending)warnings.push('Order book unavailable');
   else if(pending.some(o=>legs.some(l=>l.symbol===o.symbol))){
    warnings.push('Pending orders excluded · reconcile before closing');
    for(const l of legs){
     const sells=pending.filter(o=>o.symbol===l.symbol&&o.side==='SELL');
     if(l.qty<0&&sells.length&&sells.every(o=>Number.isFinite(o.quantity)))
      warnings.push(n(l.strike)+' '+l.kind+' short could rise from '+Math.abs(l.qty)+' to '+(Math.abs(l.qty)+sells.reduce((sum,o)=>sum+o.quantity,0)));
    }
   }
   html+='<b>'+esc(p.strategy)+'</b> · CMP '+n(spot)+' · Breakeven '+(p.roots.map(x=>n(x)).join(', ')||'none')+'</div>'+
    (warnings.length?'<p class="bnWarn">'+warnings.join(' · ')+'</p>':'')+
    '<p class="bnGain"><strong>Maximum expiry profit · '+(p.peak<=0?'No profitable settlement':bound(p.peak))+'</strong>'+
    (p.plateau?' · Green dashed line · '+cash(p.plateau[2])+' between '+n(p.plateau[0])+' and '+n(p.plateau[1]):
     Number.isFinite(p.peak)&&p.peak>0?' · Green dashed line':'')+' · Before fees</p>'+
    '<div class="bnChartRow"><div class="bnPlot">'+p.svg+'</div>'+
    '<aside class="bnFocus" aria-label="Trading reminders"><strong>Trading reminders</strong>'+
    '<p>Markets can move in any direction.</p><p>Follow the market without bias.</p></aside></div>'+
    metrics({'Max profit':bound(p.peak),'Max loss':bound(p.loss),'Net credit':cash(p.credit),'PE distance':nearest('PE'),
     'CE distance':nearest('CE'),'Matched qty':pct(p.coverage),'Unmatched shorts':n(p.uncovered)})+
    '<small>Expiry values before fees. Suggested matches do not prove ownership. The chart shows a limited range. Maximum loss includes settlement at zero. Day colors track option prices, independent of trade side.</small>'+
    (p.scenarios?'<div class="metrics">'+p.scenarios.map(s=>'<div>'+s.move+'% · '+n(s.settlement)+'<b>'+plTone(s.pnl)+'</b></div>').join('')+'</div>':'');
  }else html+=' · Payoff unavailable. '+esc(p.error)+'</div>';
  html+='<div class="bnGrid">'+table(['Contract','Strike','Side','Qty','Lots','Avg','LTP','Day change','MTM','P&L','Projected P&L','DTE','Hedge estimate','Unmatched / free','Quote age','Product','Realised','Action'],legs.map(r=>[
   esc(r.symbol),n(r.strike),r.qty>0?'<b class="bnGain">BUY</b>':'<b class="bnLoss">SELL</b>',r.qty,r.lot?n(Math.abs(r.qty)/r.lot):'—',cash(r.average),cash(r.ltp),r.day||'—',plTone(r.mtm),plTone(r.pnl),
   '<span class="projection">—</span>',r.dte??'—','<span class="'+(r.unmatched?'bnLoss':r.free?'bnGain':'bnMaybe')+'">'+esc((r.hedge==='FULLY_HEDGED'?'Suggested match':r.hedge||'Unknown').replaceAll('_',' '))+'</span>',
   n(r.qty<0?r.unmatched:r.free),r.age==null?'—':'<span class="'+(r.age>15?'bnLoss':'')+'">'+n(r.age,0)+'s</span>',esc(r.product),cash(r.realised),
   legs.some(s=>s.kind===r.kind&&s.qty<0)&&['CE','PE'].includes(r.kind)&&expiry?'<button data-manage-leg="'+rows.indexOf(r)+'">Manage</button>':'—']))+'</div></article>';
 }
 return html;
}
// Keep the settlement scale intact. Move only the labels and connect each to its strike.
function compactBankAxis(svg,data){
 const ns='http://www.w3.org/2000/svg';
 const marks=[...data.legs].sort((a,b)=>a[1]-b[1]);
 const width=Math.max(820,marks.length*48+100);
 const start=90,end=width-50;
 const anchors=marks.map(l=>start+(end-start)*(l[1]-data.lo)/(data.hi-data.lo));
 const centers=[];
 anchors.forEach((a,i)=>centers.push(Math.max(a,i?centers[i-1]+47:start)));
 for(let i=centers.length-1;i>=0;i--)centers[i]=Math.min(centers[i],i+1<centers.length?centers[i+1]-47:end);
 svg.querySelectorAll('text').forEach(t=>{if(+t.getAttribute('y')>=218)t.remove();});
 svg.querySelectorAll('path').forEach(p=>{if(/ 218v5/.test(p.getAttribute('d')))p.remove();});
 svg.setAttribute('viewBox','0 0 '+width+' 277');
 if(width>820){
  svg.style.minWidth=width+'px';
  const group=document.createElementNS(ns,'g');
  group.setAttribute('transform','translate(90 0) scale('+((end-start)/680)+' 1) translate(-90 0)');
  group.append(...svg.children);svg.append(group);
 }
 const draw=(tag,attrs,label)=>{
  const e=document.createElementNS(ns,tag);
  for(const [key,val] of Object.entries(attrs))e.setAttribute(key,val);
  if(label)e.textContent=label;
  svg.append(e);
 };
 marks.forEach(([kind,strike,qty],i)=>{
  const x=centers[i],a=anchors[i],color=qty>0?'#00695c':'#ae233b';
  draw('path',{d:'M'+a+' 216 L'+x+' 227',stroke:color,fill:'none','stroke-width':.8});
  const style={x,'text-anchor':'middle','font-size':10,'font-weight':650};
  draw('text',{...style,y:239,class:'pf-strike'},n(strike));
  draw('text',{...style,y:252,fill:color},(qty>0?'B ':'S ')+kind);
 });
 draw('text',{x:width/2,y:271,'text-anchor':'middle','font-size':10},'BANKNIFTY expiry settlement   ·   B = Buy   ·   S = Sell   ·   ○ Breakeven');
 return end-start;
}
function bindSettlement(panel){
 const svg=panel.querySelector('svg[data-payoff]');
 if(!svg)return;
 const data=JSON.parse(svg.dataset.payoff),output=panel.querySelector('.pf-total'),hint=output.innerHTML;
 const axisWidth=compactBankAxis(svg,data);
 const cells=panel.querySelectorAll('.projection');
 function inspect(e){
  const x=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse()).x;
  const s=data.lo+(data.hi-data.lo)*Math.min(1,Math.max(0,(x-90)/axisWidth));
  let total=0;
  data.legs.forEach(([kind,k,q,avg,,,realised],i)=>{
   const v=q*(Math.max(0,(s-k)*(kind==='CE'?1:-1))-avg)+realised;
   cells[i].innerHTML=plTone(v);total+=v;
  });
  output.innerHTML='Settlement '+n(s)+' · Expiry P&amp;L '+plTone(total)+(data.spot?' · '+n(s-data.spot)+' pts from CMP':'');
 }
 svg.onpointermove=svg.onpointerdown=inspect;
 svg.onpointerleave=e=>{if(e.pointerType==='mouse'){output.innerHTML=hint;cells.forEach(c=>c.textContent='—');}};
}
function bankPairEvidence(rows,pending){
 const panel=el('pairEvidence'),groups=new Map();
 for(const p of rows){
  if(!['CE','PE'].includes(p.kind)||!p.expiry)continue;
  const key=[p.expiry,p.kind,p.product].join(' · ');
  if(!groups.has(key))groups.set(key,[]);
  groups.get(key).push(p);
 }
 const evidence=[];
 for(const [key,legs] of groups){
  const shorts=legs.filter(l=>l.qty<0),longs=legs.filter(l=>l.qty>0);
  const total=legs.reduce((sum,p)=>sum+p.qty,0);
  const labels=items=>items.map(p=>n(p.strike)+' × '+Math.abs(p.qty)).join(', ')||'—';
  evidence.push([esc(key),labels(shorts),labels(longs),total<0?'<b class="bad">'+(-total)+' short units exceed longs</b>':
   total>0?total+' more long units':'Equal totals · verify allocation']);
  for(const s of shorts){
   const hedges=longs.filter(h=>h.qty===-s.qty&&(h.strike-s.strike)*(s.kind==='CE'?1:-1)>0);
   const conflicts=pending?.filter(o=>o.symbol===s.symbol||hedges.some(h=>h.symbol===o.symbol));
   const reason=[!hedges.length?'No equal-size protective leg':'',shorts.length>1?'Other shorts may use the hedge':'',
    !conflicts?'Order book unverified':conflicts.length?conflicts.length+' pending order'+(conflicts.length===1?'':'s'):''].filter(Boolean);
   const pair=hedges.length===1?[s,hedges[0]]:null;
   evidence.push(['Possible pair',labels([s]),labels(hedges),esc(reason.join(' · ')||'Fresh review required')+
    (pair&&pair.every(p=>Number.isFinite(p.mtm))?' · MTM '+cash(pair[0].mtm+pair[1].mtm):'')]);
  }
 }
 panel.innerHTML=(evidence.length?'<h3>Spread checks · quantities do not establish ownership</h3>'+
  table(['Expiry / type','Short strike × qty','Long strike × qty','Coverage and blockers'],evidence):'')+
  (pending?.length?'<h3>Outstanding BANKNIFTY orders · all expiries</h3>'+table(['Contract','Side','Pending qty','Order price','Status'],
   pending.map(o=>[esc(o.symbol),esc(o.side),n(o.quantity),cash(o.price),esc(o.status)])):'');
}
function brokerPairs(rows,pending){
 const short=el('brokerShort'),hedge=el('brokerHedge'),message=el('matchResult');
 const options=rows.filter(p=>['PE','CE'].includes(p.kind)&&p.expiry&&p.strike>0);
 const list=(select,legs)=>select.replaceChildren(new Option('Choose contract',''),
  ...legs.map(l=>new Option(l.symbol+' · '+l.product+' · '+l.qty,rows.indexOf(l))));
 const shorts=options.filter(p=>p.qty<0);
 const review=el('reviewExternal');
 el('brokerPair').hidden=!shorts.length;
 const kind=el('pairKind');
 kind.onchange=()=>{
  list(short,shorts.filter(p=>!kind.value||p.kind===kind.value));
  short.onchange();
 };
 short.onchange=()=>{
  review.disabled=true;
  const s=rows[short.value];
  const hedges=options.filter(h=>s&&h.qty===-s.qty&&h.product===s.product&&h.expiry===s.expiry&&
   h.kind===s.kind&&(s.kind==='PE'?h.strike<s.strike:h.strike>s.strike));
  list(hedge,hedges);
  message.textContent=s&&!hedges.length?'No equal-size protective leg for this expiry and product.':'';
 };
 kind.onchange();
 hedge.onchange=()=>{
  const s=rows[short.value],h=rows[hedge.value];
  const conflicts=pending?.filter(o=>o.symbol===s?.symbol||o.symbol===h?.symbol||o.side==='SELL');
  if(h&&(!conflicts||conflicts.length||shorts.some(p=>p!==s&&p.kind===s.kind&&p.expiry===s.expiry))){
   review.disabled=true;
   message.textContent=!conflicts?'Order book unavailable. Refresh Kite positions.':conflicts.length?
    'External close blocked · '+conflicts.length+' outstanding order(s) on these legs or pending BANKNIFTY sells. Reconcile in Kite.':
    'Other shorts may use this hedge. Verify allocation.';
   return;
  }
  review.disabled=!s||!h||!val('bankExpiry')||s.product!=='NRML'||mode()!=='LIVE'||!!sessionStorage.getItem(exitKey);
  message.textContent=!h?'':!val('bankExpiry')?'Select an expiry first.':s.product!=='NRML'?'NRML positions required.':
   mode()!=='LIVE'?'Review available only in LIVE mode.':sessionStorage.getItem(exitKey)?'Resume the prior confirmed close first.':'Verify ownership and quantities before reviewing.';
 };
 review.onclick=()=>openExternal({symbols:[rows[short.value].symbol,rows[hedge.value].symbol],expiry:val('bankExpiry')});
 el('matchPair').onclick=()=>{
  const s=rows[short.value],h=rows[hedge.value],picker=el('bankPair');
  picker.value='';bankSelection();
  if(!s||!h){message.textContent='Choose both contracts.';return;}
  if(mode()!=='LIVE'){message.textContent='Kite holdings require LIVE mode. Switching modes clears this selection.';return;}
  const matches=bankRows.filter(r=>r.state==='OPEN'&&s.product==='NRML'&&r.expiry===s.expiry&&
   [s,h].every(p=>r.strikes.some(l=>l.symbol===p.symbol&&l.qty===p.qty)));
  if(matches.length===1){
   const r=matches[0];
   picker.value=JSON.stringify([r.id,r.wings.length===2?s.kind:'']);
   if(bankSelection()){
    message.textContent='Managed pair selected. Verify the two contracts below before closing.';
    return;
   }
  }
  message.textContent='No unique managed pair. Use external review only for independently opened positions.';
 };
}
function bankSelection(){
 const button=el('bankClose'),key=val('bankPair');
 const choice=[...el('active').querySelectorAll('[data-close]')].find(b=>JSON.stringify([b.dataset.close,b.dataset.wing||''])===key);
 const closed=mode()==='LIVE'&&bankSession!=='MARKET_OPEN';
 button.disabled=!choice||choice.disabled||closed;
 button.textContent=choice&&!choice.dataset.wing?'Review whole basket close':'Review close';
 el('pairSummary').style.whiteSpace='pre-line';
 el('pairSummary').textContent=choice?bankExitText(choice.dataset.close,choice.dataset.wing)+
  (closed?'LIVE close blocked · Refresh holdings during the regular session.':'Buy back shorts first. Hedges are released only after confirmed short fills.'):'';
 return choice;
}
function managedSelection(rows){
 const expiry=mode()==='LIVE'?val('bankExpiry'):'';
 el('active').querySelectorAll('[data-managed-expiry]').forEach(card=>{
  card.hidden=!!expiry&&card.dataset.managedExpiry!==expiry;
 });
 const picker=el('bankPair'),previous=picker.value;
 const whole=el('bankWhole');
 whole.replaceChildren();
 picker.replaceChildren(new Option('Select a managed basket or pair',''));
 for(const b of el('active').querySelectorAll('[data-close]')){
  const {close:id,wing}=b.dataset,r=rows.find(row=>row.id===id);
  if(!r||r.state!=='OPEN'||r.closing_wing||(expiry&&r.expiry!==expiry))continue;
  const key=JSON.stringify([id,wing||'']);
  picker.add(new Option([r.expiry,wing?wing+' pair':'Entire '+r.strategy,id].join(' · '),key));
  if(!wing&&r.strikes.length===4&&r.wings.length===2){
   const select=document.createElement('button');
   select.className='light';
   select.textContent='Select 4-leg basket · '+r.expiry+' · '+cash(r.net)+' · '+id;
   select.onclick=()=>{picker.value=key;bankSelection();el('pairSummary').scrollIntoView({block:'center'});};
   whole.append(select);
  }
  if(key===previous)picker.value=key;
 }
 bankSelection();
}
function bankBaskets(rows){
 bankRows=rows;
 managedSelection(rows);
 if(el('bankFeedback').textContent==='Refreshing selected mode…')el('bankFeedback').textContent='';
 const day=rows.filter(r=>r.holding==='INTRADAY');
 el('watchStamp').textContent=mode()+' · Checked '+stamp(Date.now());
 el('dayBaskets').innerHTML=day.length?table(['Basket','State','Net MTM','Target','Stop','Check'],day.map(r=>[
  esc(r.id),esc(r.state),cash(r.net),cash(r.target),cash(r.stop),r.state!=='OPEN'||!Number.isFinite(r.net)?'Verify fills and quotes':
  r.stop>0&&r.net<=-r.stop?'Stop reached':r.target>0&&r.net>=r.target?'Target reached':'Monitoring'])):'No managed intraday baskets in '+mode()+'.';
}
function bankUnavailable(message){
 el('active').replaceChildren();bankBaskets([]);
 el('watchStamp').textContent=message;el('bankFeedback').textContent=message;
 el('dayBaskets').replaceChildren();
}
el('bankPair').onchange=bankSelection;
el('bankClose').onclick=()=>{const choice=bankSelection();if(!el('bankClose').disabled)choice?.click();};
el('refreshHoldings').onclick=bankInventory;
el('refresh').addEventListener('click',()=>{bankMood();bankInventory();});
el('bankCheck').onclick=()=>{bankInventory();monitor(true);};
el('bankWatch').onclick=()=>{
 if(bankTimer){clearInterval(bankTimer);bankTimer=null;}
 else{
  el('bankCheck').click();
  bankTimer=setInterval(()=>{if(!document.hidden)el('bankCheck').click();},30000);
 }
 el('bankWatch').textContent=bankTimer?'Stop dry-run monitor':'Start dry-run monitor';
};
el('bankScan').onclick=()=>{
 if(!preferencesReady||el('ticket').open)return;
 bankView(false);
 el('holding').value='INTRADAY';el('auto').checked=false;el('manualTrend').checked=false;
 el('strategy').value='BOTH';findSpreads();el('ranking').scrollIntoView({block:'center'});
};
const exitDialog=el('externalClose'),exitSend=el('submitExit'),exitAck=el('exitConsent');
const exitKey='bnf-close-'+document.querySelector('main').dataset.profile+'-'+new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Kolkata'});
let exitTimer,exitVersion=0;
function exitResume(){
 el('resumePair').hidden=mode()!=='LIVE'||!sessionStorage.getItem(exitKey);
}
el('mode').addEventListener('change',exitResume);
el('hideExit').onclick=()=>exitDialog.close();
exitDialog.onclose=()=>{clearInterval(exitTimer);exitVersion++;exitResume();};
el('resumePair').onclick=()=>{
 if(confirm('Continue this previously confirmed LIVE close? If the short has filled, the hedge sale may be submitted.'))
  openExternal({id:sessionStorage.getItem(exitKey)});
};
function openExternal(body){
 if(mode()!=='LIVE'||exitDialog.open)return;
 const seq=++exitVersion,status=el('exitState');
 el('exitHeading').textContent='BANKNIFTY · LIVE '+(body.id?'close status':body.scope==='expiry'?'expiry basket close':'pair close');
 exitSend.disabled=true;exitAck.checked=false;exitAck.disabled=true;
 el('exitLegs').replaceChildren();exitDialog.showModal();
 async function run(action,data){
  clearInterval(exitTimer);exitSend.disabled=true;exitAck.disabled=true;
  status.textContent='Checking Kite…';
  try{
   const result=await api('pair-'+action,data);
   if(seq!==exitVersion||!exitDialog.open)return;
   const {id,state,legs}=result;
   el('exitLegs').innerHTML=table(['Close','Contract','Qty','CMP','LIMIT','Filled','Status'],[...legs].sort((a,b)=>a.side.localeCompare(b.side)).map(l=>[
    esc(l.side),esc(l.symbol),l.quantity,cash(l.cmp),cash(l.price),l.filled,esc(l.status)]))+
    '<p>'+esc(legs[0].expiry)+' · Estimated P&L before costs '+cash(result.estimated_pnl)+'</p>';
   status.textContent=state+' · '+result.note;
   if(state==='REVIEW'&&action==='review'){
    const start=performance.now();
    exitAck.disabled=false;
    const countdown=()=>{
     const age=(performance.now()-start)/1000;
     exitSend.disabled=!exitAck.checked||age<10||age>=120||mode()!=='LIVE';
     status.textContent=age>=120?'Review expired. Hide and review again.':age<10?'Review both legs · '+Math.ceil(10-age)+'s':result.note;
    };
    exitAck.onchange=countdown;countdown();exitTimer=setInterval(countdown,250);
    exitSend.onclick=()=>{
     countdown();if(exitSend.disabled)return;
     sessionStorage.setItem(exitKey,id);
     run('submit',{id,confirmed:true});
    };
   }else if(state==='ACTIVE'){
    exitTimer=setTimeout(()=>run('status',{id}),10000);
   }else if(['CLOSED','REVIEW_REQUIRED','REVIEW','QUOTE_BLOCKED'].includes(state)){
    if(sessionStorage.getItem(exitKey)===id)sessionStorage.removeItem(exitKey);
    bankInventory();
   }
  }catch(e){if(seq===exitVersion)status.textContent=e.message+' Verify Kite before retrying.';}
 }
 run(body.id?'status':'review',body);
}
exitResume();bankMood();bankInventory();

// Older holdings responses contain positions without the server's payoff panel.
// This display-only calculation never assigns hedge ownership or changes the rows.
function inventoryCurve(rows,spot){
 const legs=[];
 for(const r of rows){
  const missing=[];
  if(!r.expiry)missing.push('expiry');
  if(!['CE','PE'].includes(r.kind))missing.push('option type');
  if(!Number.isFinite(r.strike)||r.strike<=0)missing.push('strike');
  if(!Number.isInteger(r.qty)||!r.qty)missing.push('quantity');
  if(!Number.isFinite(r.average)||r.average<=0)missing.push('average price');
  if(!Number.isFinite(r.realised))missing.push('realised P&L');
  if(missing.length)return {error:r.symbol+' · Verify '+missing.join(', ')};
  legs.push([r.kind,r.strike,r.qty,r.average,r.symbol,r.product,r.realised]);
 }
 const unique=values=>[...new Set(values)].sort((a,b)=>a-b);
 const strikes=unique(rows.map(r=>r.strike));
 const credit=-rows.reduce((a,r)=>a+r.qty*r.average,0);
 const value=s=>rows.reduce((v,r)=>v+r.realised+r.qty*Math.max(0,(s-r.strike)*(r.kind==='CE'?1:-1)),credit);
 // Intrinsic value is linear between strikes. Beyond the last strike only calls contribute slope.
 const knots=[0,...strikes],values=knots.map(value),roots=[];
 const slope=rows.reduce((a,r)=>a+(r.kind==='CE'?r.qty:0),0);
 let plateau=null;
 knots.forEach((k,i)=>{
  const v=values[i],w=values[i+1];
  if(Math.abs(v)<1e-7)roots.push(k);
  else if(v*w<0)roots.push(k-v*(knots[i+1]-k)/(w-v));
  else if(w===undefined&&v*slope<0)roots.push(k-v/slope);
  if(v>0&&v===w&&(!plateau||v>plateau[2]))plateau=[k,knots[i+1],v];
 });
 const peak=slope>0?'Unbounded':Math.max(...values);
 const loss=slope<0?'Unbounded':Math.max(0,-Math.min(...values));
 if(slope<=0)plateau=null;
 const anchors=unique([...strikes,...roots,...(spot?[spot]:[])]);
 const pad=Math.max(100,(anchors.at(-1)-anchors[0])*.1);
 const lo=Math.max(0,anchors[0]-pad),hi=anchors.at(-1)+pad;
 const pts=unique([lo,...anchors,hi]),pnl=pts.map(value);
 const top=Math.max(0,...pnl),bottom=Math.min(0,...pnl);
 const x=k=>90+680*(k-lo)/(hi-lo),y=v=>45+166*(top-v)/(top-bottom||1);
 const green='#087950',red='#be273d';
 let drawing=line(90,y(0),770,y(0),'#687b89')+line(90,40,90,216,'#687b89');
 for(let i=1;i<pts.length;i++){
  const a=x(pts[i-1]),b=x(pts[i]),u=y(pnl[i-1]),v=y(pnl[i]);
  const color=pnl[i-1]+pnl[i]>=0?green:red;
  drawing+='<polygon points="'+[a,y(0),a,u,b,v,b,y(0)].join(' ')+'" fill="'+color+'" opacity=".14"/>'+
    '<path d="M'+a+' '+u+' L'+b+' '+v+'" stroke="'+color+'" stroke-width="3"/>';
 }
 const level=plateau?.[2]??peak;
 if(level>0)drawing+=line(90,y(level),770,y(level),green,'7 4');
 const textAt=(a,b,t,c='#133153',align='middle')=>'<text x="'+a+'" y="'+b+'" fill="'+c+'" text-anchor="'+align+'">'+esc(t)+'</text>';
 drawing+=textAt(44,19,'P&L (₹)');
 for(const v of new Set([top,bottom,0]))if(!v||Math.abs(y(v)-y(0))>14)drawing+=textAt(84,y(v)+4,n(v,0),'#133153','end');
 if(spot)drawing+=line(x(spot),25,x(spot),216,'#2563eb','5 4')+textAt(x(spot),18,'CMP '+n(spot),'#164dbc');
 for(const k of roots)drawing+='<circle cx="'+x(k)+'" cy="'+y(0)+'" r="5" fill="white" stroke="#354658"/>';
 const lanes=[];
 for(const r of [...rows].sort((a,b)=>a.strike-b.strike)){
  const a=x(r.strike),color=r.qty>0?green:red;
  let lane=lanes.findIndex(last=>a-last>82);
  if(lane<0)lane=lanes.length;
  lanes[lane]=a;
  drawing+=line(a,40,a,216,'#9fb3bf','2 4')+textAt(a,235+lane*36,n(r.strike))+
    textAt(a,251+lane*36,(r.qty>0?'BUY ':'SELL ')+r.kind,color);
 }
 const height=258+lanes.length*36;
 const payload=esc(JSON.stringify({lo,hi,spot,legs}));
 const svg='<output class="pf-total">Hover or touch to inspect expiry P&amp;L.</output><div class="pf-scroll"><svg viewBox="0 0 820 '+height+'" data-payoff="'+payload+'">'+drawing+textAt(410,height-8,'BANKNIFTY expiry settlement · ○ Breakeven')+'</svg></div>';
 return {svg,peak,loss,credit,roots,plateau,strategy:'Open option legs',
  notice:'Calculated from position rows. Hedge ownership unverified.'+(spot?'':' Live CMP unavailable.')};
}
