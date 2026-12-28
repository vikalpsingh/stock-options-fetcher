// Dedicated comparison uses scan and the same PAPER review and countdown as the desk.
const exDefaults=/* comparison defaults */null;
let exResult=null,exContext='',exRequest=0;
const exNames={NEAR_ATM_IC:'Near ATM IC',BALANCED_IC:'Balanced IC',CONSERVATIVE_IC:'Conservative IC',
 BULL_PUT_SPREAD:'Bull put',BEAR_CALL_SPREAD:'Bear call'};
const exChoices={entry:['09:30','09:45','10:00','10:30','11:00'],width:[300,500,600,700,800,900,1200],
 lots:[1,2,4,6,8,10],days:[1,3,5,10,15],objective:['per_lakh','per_day','per_lot','expectancy','risk_pct','margin_pct']};
const exLabels={entry:'Entry IST',width:'Width',lots:'Lots',objective:'Rank by',min_dte:'Min DTE',max_dte:'Max DTE',
 risk:'Risk / lot ₹',basket:'Basket loss ₹',utilisation:'Margin %',min_net:'Min expectancy ₹',samples:'All trades',
 comparable:'Regime trades',holdout:'OOS trades',factor:'Min profit factor',target:'Capture %',stop:'Stop %',
 days:'Positional sessions',slippage:'Extra slip pts / fill',preset:'Intraday ₹ preset',fixed_profit:'Fixed profit ₹',fixed_stop:'Fixed stop ₹'};
const exKeys=Object.keys(exLabels);
for(const k of ['holding','eventRisk'])$('exBasis').append($(k).parentElement);
$('exBasis').onchange=$('regControls').onchange;
function exControl(k){
 const opts=exChoices[k],id='ex_'+k;
 return '<label>'+exLabels[k]+(opts?'<select id="'+id+'">'+opts.map(v=>'<option value="'+v+'">'+(v==='per_lakh'?'₹ per ₹1 lakh':String(v).replaceAll('_',' '))+'</option>').join('')+'</select>':
 '<input id="'+id+'" type="'+(k==='preset'?'checkbox':'number')+'" min="0" step="any">')+'</label>'
}
$('exPrimary').innerHTML=exKeys.slice(0,4).map(exControl).join('');
$('exSettings').innerHTML=exKeys.slice(4).map(exControl).join('');
$('exBands').innerHTML=Object.entries(exNames).map(([id,title])=>'<label>'+title+' · |Δ|<span>'+
 [0,1].map(i=>'<input aria-label="'+title+' '+(i?'maximum':'minimum')+'" type="number" min=".01" max=".50" step=".01" id="ex_'+id+i+'">').join(' – ')+'</span></label>').join('');
$('exRules').innerHTML=Object.keys(exDefaults.prefer).map(k=>'<div class="row"><b>'+k.replaceAll('_',' ')+'</b>'+
 Object.keys(exNames).map(s=>'<label><input type="checkbox" id="ex_'+k+s+'">'+exNames[s]+'</label>').join('')+'</div>').join('');
$('exInspect').innerHTML=Object.entries(exNames).map(([id,title])=>'<option value="'+id+'">'+title+'</option>').join('');
function exStorage(){return JSON.stringify(['hc-expectancy-v1',$('account').textContent,mode()])}
function exInputs(){
 const p=Object.fromEntries(exKeys.map(k=>[k,k==='preset'?$('ex_preset').checked:['entry','objective'].includes(k)?$('ex_'+k).value:+$('ex_'+k).value]));
 p.bands=Object.fromEntries(Object.keys(exNames).map(id=>[id,[0,1].map(i=>+$('ex_'+id+i).value)]));
 p.prefer=Object.fromEntries(Object.keys(exDefaults.prefer).map(k=>[k,Object.keys(exNames).filter(s=>$('ex_'+k+s).checked)]));
 return p
}
function invalidateComparison(){
 exRequest++;exResult=null;$('exStatus').textContent='Analyse to refresh';$('exReview').disabled=true;
 for(const id of ['exSnapshot','exTable','exCharts','exReport','exCoverage'])$(id).replaceChildren();
 $('exExport').hidden=true
}
function resetComparison(){
 invalidateComparison();
 let p=exDefaults;
 try{p={...p,...JSON.parse(localStorage.getItem(exStorage())||'{}')}}catch{}
 for(const k of exKeys)$('ex_'+k)[k==='preset'?'checked':'value']=p[k];
 for(const id of Object.keys(exNames)){
  for(const i of [0,1])$('ex_'+id+i).value=p.bands[id][i];
  for(const k of Object.keys(exDefaults.prefer))$('ex_'+k+id).checked=p.prefer[k].includes(id)
 }
 $('exSaved').textContent='Review event risk before analysis. Saved preferences are local to this profile and mode.';
}
function exSnapshotKey(){return JSON.stringify([mode(),exInputs(),settings(),dynamicSettings(),gapSettings(),$('expiry').value])}
for(const id of ['exPrimary','exSettings','exRules','exBands','exBasis','regControls','cfg','setup','gapSettings'])
 $(id).addEventListener('input',()=>{invalidateComparison();$('exSaved').textContent='Review settings before analysis.'});
$('exSave').onclick=()=>{
 try{localStorage.setItem(exStorage(),JSON.stringify(exInputs()));$('exSaved').textContent='Saved for this profile and mode. Analysis validates settings.'}
 catch{$('exSaved').textContent='Unable to save in this browser.'}
};
function exGraph(title,series,kind='line'){
 const points=series.flat().filter(([x,y])=>Number.isFinite(x)&&Number.isFinite(y));
 const caption='<figure><b>'+esc(title)+'</b>';
 if(!points.length)return caption+'<p>Insufficient data</p></figure>';
 const xs=points.map(v=>v[0]),ys=points.map(v=>v[1]),lo=Math.min(0,...ys),hi=Math.max(0,...ys),
  left=Math.min(...xs),right=Math.max(...xs),x=v=>72+(v-left)*300/(right-left||1),y=v=>132-(v-lo)*103/(hi-lo||1);
 let svg='<svg viewBox="0 0 420 164" role="img" aria-label="'+esc(title)+'"><path d="M55 '+y(0)+' H407" stroke="#92b0bd"/>';
 for(const v of [lo,hi])svg+='<text x="2" y="'+y(v)+'" font-size="10">'+n(v)+'</text>';
 series.forEach((line,j)=>{
  const color=['#00776a','#395bcd','#a35f04'][j],valid=line.filter(q=>Number.isFinite(q[0])&&Number.isFinite(q[1]));
  if(kind==='line')svg+='<polyline fill="none" stroke="'+color+'" stroke-width="2" points="'+valid.map(([a,b])=>x(a)+','+y(b)).join(' ')+'"/>';
  for(const [a,b,label] of valid){
   const tip='<title>'+esc(label??n(a))+' · '+n(b)+'</title>';
   svg+=kind==='bar'?'<rect x="'+(x(a)-13)+'" y="'+Math.min(y(b),y(0))+'" height="'+Math.abs(y(b)-y(0))+'" width="26" fill="'+(b<0?'#b13243':color)+'">'+tip+'</rect>':
    '<circle cx="'+x(a)+'" cy="'+y(b)+'" r="'+(kind==='scatter'?5:1.7)+'" fill="'+color+'">'+tip+'</circle>';
   if(kind==='bar')svg+='<text font-size="10" text-anchor="middle" x="'+x(a)+'" y="151">'+esc(label)+'</text>'
  }
 });
 if(kind!=='bar')svg+='<text x="55" y="153" font-size="11">'+n(left)+'</text><text text-anchor="end" x="399" y="153" font-size="11">'+n(right)+'</text>';
 return caption+svg+'</svg></figure>'
}
function exInspect(risk=false){
 if(!exResult)return;
 const rows=exResult.strategy_candidates,r=rows.find(t=>t.id===$('exInspect').value),h=r.history,
  path=h.series||[],trail=i=>path.map((v,j)=>[j+1,v[i],v[0]]),curve=r.curves||[],
  regimes=Object.entries(h.by_regime||{}).filter(([k,v])=>v);
 $('exCharts').innerHTML=[
  exGraph('Regime expectancy / ₹1 lakh',[rows.map((v,i)=>[i,v.capital_normalised_expectancy,['Near','Bal','Cons','Put','Call'][i]])],'bar'),
  exGraph('Cumulative net ₹ · session observations',[trail(1)]),
  exGraph('Rolling ₹ · 30 green / 60 blue / 120 amber',[trail(3),trail(4),trail(5)]),
  exGraph('Drawdown ₹',[trail(2)]),
  exGraph('Training expectancy ₹ by regime',[regimes.map(([k,v],i)=>[i,v.expectancy,k.split('_').map(x=>x[0]).join('')])],'bar'),
  exGraph('Win % vs realised reward / risk',[rows.map(v=>[v.history.overall?.win_rate,v.history.overall?.reward_risk,exNames[v.id]])],'scatter'),
  exGraph('Expiry payoff ₹ · settlement',[curve.map(v=>[v[0],v[1]])]),
  exGraph('Theoretical MTM ₹ · spot',[curve.map(v=>[v[0],v[2]])])
 ].join('');
 const s=h.overall||{},g=r.basket_greeks||{};
 $('exReport').innerHTML=risk?'<b>Theoretical stress and signed Greeks · no guaranteed income</b>'+
 metrics(Object.fromEntries(Object.entries(g).map(([k,v])=>[k,n(v)])))+table(['Spot move','IV change pp','Days forward','Model P&L'],r.risk_scenarios.map(v=>[pct(v.move),n(v.iv),v.days,rs(v.pnl)])):
 '<b>'+exNames[r.id]+' · '+esc(r.confidence)+'</b>'+metrics({'Basket E':rs(s.expectancy),'Per lot':rs(s.per_lot),'Per day':rs(s.per_day),'Margin return':pct(s.margin_pct),'Risk return':pct(s.risk_pct),
 'P95 loss':rs(s.p95),'P99 loss':rs(s.p99),'Expected shortfall':rs(s.es),'Longest losing streak':n(s.consecutive_losses),
 '95% regime interval':r.expectancy_confidence_interval?.map(rs).join(' to ')||'—','Holdout':rs(h.out_of_sample?.expectancy),'Recent 30 / 60 / 120':[30,60,120].map(v=>rs(h.recent?.[v]?.expectancy)).join(' / ')})+
 table(['Expanding window','Training trades','Validation trades','Validation E'],(h.walks||[]).map((v,i)=>[i+1,n(v.train?.count),n(v.validation?.count),rs(v.validation?.expectancy)]))
}
function showComparison(d){
 exResult=d;
 $('exStatus').textContent=d.decision+' · '+(exNames[d.preferred_strategy]||d.decision_reasons.join(' · '));
 const f=d.features;
 $('exSnapshot').innerHTML=metrics({'BANKNIFTY':rs(f.spot),'Futures':rs(f.future),'Market regime':d.market_regime.replaceAll('_',' '),
  'Agreement score / 100':n(d.regime_confidence),'IV change · 15m':n(f.iv_change)+' pp','Realised volatility':pct(f.realised_volatility),
  'Holding / entry':d.holding+' / '+d.settings.entry,'Snapshot':new Date(d.market_timestamp).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})+' IST'})+
 '<details><summary>Market evidence and confidence rules</summary>'+esc(d.confidence_basis)+metrics(Object.fromEntries(Object.entries(f).map(([k,v])=>[k,typeof v==='string'?v:n(v)])))+'</details>'+
 (d.commentary?'<p>AI commentary · '+esc(d.commentary)+'</p>':'');
 const rows=d.strategy_candidates.slice().sort((a,b)=>(a.rank||99)-(b.rank||99));
 $('exTable').innerHTML=table(['Rank','Strategy','Decision','E / ₹1 lakh','SELL PE / CE','BUY PE / CE','Short Δ','Expiry · DTE','Net credit','Margin','Max profit','Max loss','Win %','Avg win','Avg loss','Net E','Regime E','Profit factor','Drawdown','Net theta','N / regime / OOS'],
 rows.map(r=>{
  const s=r.history.overall||{},legs=r.suggested_strikes;
  const strikes=side=>['PE','CE'].map(k=>n(legs.find(l=>l.side===side&&l.kind===k)?.strike)).join(' / ');
  const decision=r.rejection_reasons.length?'<details><summary class="riskFlag">NO TRADE · '+r.rejection_reasons.length+' checks</summary>'+r.rejection_reasons.map(esc).join('<br>')+'</details>':'<strong>ELIGIBLE</strong>';
  return [r.rank||'—',exNames[r.id],decision,rs(r.capital_normalised_expectancy),strikes('SELL'),strikes('BUY'),legs.filter(l=>l.side==='SELL').map(l=>n(l.delta)).join(' / ')||'—',
   esc(r.expiry)+' · '+r.dte,rs(r.net_credit),rs(r.margin),rs(r.max_profit),rs(r.max_loss),pct(s.win_rate),rs(s.average_win),rs(s.average_loss),rs(r.net_expectancy),rs(r.regime_expectancy),n(s.factor),rs(s.drawdown),n(r.basket_greeks?.theta_per_day),Object.values(r.historical_sample_counts).join(' / ')]
 }),d.preferred_strategy?0:-1);
 $('exInspect').value=d.preferred_strategy||rows.find(r=>r.curves)?.id||rows[0].id;
 $('exCoverage').textContent=d.archive.status+' · '+(d.archive.through||'No matching archive')+' · '+Object.entries(d.archive.errors||{}).map(([k,v])=>k+' × '+v).join(' · ');
 $('exExport').hidden=!d.archive.trades?.length;
 exInspect()
}
async function analyseFive(task){
 invalidateComparison();
 const request=exRequest;
 exContext=exSnapshotKey();
 $('exStatus').textContent='Checking delta, liquidity, history and risk…';
 try{
  const body={expectancy:exInputs(),settings:settings(),dynamic:dynamicSettings(),gap_settings:gapSettings(),expiry:$('expiry').value||undefined};
  if(task==='test'){
   const f=$('exFile').files[0];
   if(mode()!=='PAPER'||!f||f.size>32000000)throw Error('Select a PAPER archive up to 32 MB');
   body.expectancy_archive=JSON.parse(await f.text())
  }
  if(task==='ai'){
   if(!confirm('Send verified market and strategy metrics to the configured AI service?')){invalidateComparison();return}
   body.expectancy_ai=true
  }
  const result=await api('scan',body);
  if(request===exRequest&&exContext===exSnapshotKey())showComparison(result.expectancy)
 }catch(e){$('exStatus').textContent='NO_TRADE · '+e.message;throw e}
}
$('exRun').onclick=$('exRefresh').onclick=()=>run(()=>analyseFive('scan'));
$('exTest').onclick=()=>run(()=>analyseFive('test'));
$('exAI').onclick=()=>run(()=>analyseFive('ai'));
$('exDetails').onclick=$('exInspect').onchange=()=>exInspect();
$('exRisk').onclick=()=>exInspect(true);
$('exExport').onclick=()=>{
 if(!exResult?.archive.trades)return;
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([JSON.stringify(exResult.archive.trades)],{type:'application/json'}));
 a.download='bnf-hcredit-trades.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)
};
$('exReview').onclick=()=>run(async()=>{
 if(!exResult?.execution_enabled||mode()!=='PAPER'||rows.length||exContext!==exSnapshotKey())throw Error('Refresh an eligible PAPER comparison first.');
 const d=exResult,b=d.strategy_candidates.find(v=>v.id===d.preferred_strategy);
 const selection={symbols:b.symbols,lots:b.lots,options:dynamicSettings(),expectancy:d.settings,strategy:b.id,regime:d.market_regime,day:d.day,gap:gapSettings()};
 const result=await api('review',{settings:{...settings(),lots:b.lots},expiry:b.expiry,symbols:b.symbols,selection});
 const c=result.selected;
 if(!result.review||!c.eligible)throw Error('Refresh the five-strategy comparison.');
 dynamicReview=true;entry=result.review;closing=null;
 dialog('PAPER · '+exNames[b.id]+' · '+c.expiry,legs(c)+metrics({'Net credit':rs(c.profit),'Max loss':rs(c.loss),'Peak exposure':rs(c.stage_loss),'Peak funding':rs(c.margin),'Target':rs(c.target),'Stop':rs(c.stop)})+
 '<p>Hedges fill before protected shorts. Time exits require separate authorization.</p>','Start 10-second PAPER countdown')
});

