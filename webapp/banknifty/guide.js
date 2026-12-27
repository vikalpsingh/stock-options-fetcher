let study=null;
const stages=['Market data','Historical levels','Strategy','Strikes + hedges','Risk review','Execution','Position monitor'];
function stage(i,state){
 const b=el('step'+i);
 b.dataset.state=state;b.lastElementChild.textContent=state;
}
stages.forEach((name,i)=>{
 const b=document.createElement('button');
 b.id='step'+i;b.className='light';
 b.innerHTML=(i+1)+' · '+name+'<small></small>';
 b.onclick=()=>revealDesk(['overview','movement','ranking','controls','risk','review','active'][i]);
 el('steps').append(b);stage(i,'NOT STARTED');
});
function watchLevels(){
 if(!market||!study||study.expiry!==market?.expiry||study.end!==market.session.last_trading_date)return [];
 return Object.entries(study.levels).map(([k,r])=>[r.strike??r.reference,k+' watch','#9456b3']);
}
function compareWatch(c){
 if(!watchLevels().length||!c)return 'Calculate historical levels for this expiry.';
 const legs=c.legs.filter(l=>l.transaction_type==='SELL');
 const results=legs.map(l=>{
  const put=l.option_type==='PE',r=study.levels[l.option_type];
  const gap=(put?-1:1)*(l.strike-(r.strike??r.reference));
  const distance=(put?-1:1)*(l.strike/c.spot-1)*100;
  const hit=w=>w[put?1:0]>=distance;
  const touched=study.windows.filter(hit).length;
  return {hit,text:l.option_type+' '+n(l.strike)+' · '+n(Math.abs(gap))+' pts '+(gap<0?'inside ⚠':gap>0?'outside':'at')+' watch · '+pct(100*touched/study.count)+' touched'};
 });
 const safe=study.windows.filter(w=>results.every(r=>!r.hit(w))).length;
 return results.map(r=>r.text).join(' | ')+' · '+study.horizon+' sessions · Selected no-touch '+pct(100*safe/study.count)+
  settlementCoverage(c,study);
}
let applying=false;
const watchNames={PE:'PE only · Bull put spread',CE:'CE only · Bear call spread',BOTH:'Both · Iron condor'};
const watchButtons=document.querySelectorAll('[data-watch]');
function watchReady(side){
 return study && watchLevels().length && study.expiry===val('expiry') &&
  study.years===+val('years') && (study.expiry_mode?0:study.horizon)===+val('sessions') && study.percentile===+val('percentile') &&
  (side==='BOTH'?['PE','CE']:[side]).every(k=>study.levels[k]?.symbol);
}
function updateApply(){
 const suggested=market?.watch_suggestion;
 const trend=(market?.regime||'Unverified').replaceAll('_',' ');
 el('watchDirection').textContent=(market?.research?'Historical · ':'')+trend+' · '+
  (suggested?'Suggested: '+watchNames[suggested]+(study&&!watchReady(suggested)?' (unavailable)':''):'No directional suggestion');
 for(const b of watchButtons){
  b.disabled=applying||el('recalc').disabled||!watchReady(b.dataset.watch);
  b.classList.toggle('light',b.dataset.watch!==suggested);
 }
}
for(const button of watchButtons)button.onclick=async()=>{
 const side=button.dataset.watch;
 if(!watchReady(side)||applying)return;
 applying=true;
 const version=study.version,seq=invalidate();
 el('recalc').disabled=true;updateApply();
 const status=el('watchStatus');
 status.textContent='Checking listed hedges, fresh premiums and basket margin…';
 try{
  const result=await api('preview',{watch_version:version,watch_side:side,expiry:val('expiry'),policy:{...policy(),configured:false,positional:false},check_lots:true});
  if(seq!==revision||version!==study?.version||!watchReady(side)){
   status.textContent='Selection changed. Apply again.';return;
  }
  showMarket(result.market);
  positional=false;strikes();choose(result.selected);
  show(result.selected,'Historical watch basket');
  el('decision').textContent=watchNames[side]+' · '+(result.market.research?'Research':result.selected.eligible?'Review required':'Blocked');
  displayStudy();
  status.textContent=watchNames[side]+' applied with protection. '+(result.selected.aligned?'':'Check direction. ')+ 'Review the updated payoff before ordering.';
  say(status.textContent);
  revealDesk('basketHeading');
 }catch(e){
  if(seq===revision){
   status.textContent=e.message;el('bestBasket').textContent=e.message;
   stage(4,'BLOCKED');say(e.message);
  }
 }finally{applying=false;el('recalc').disabled=false;updateApply();}
};
function displayStudy(){
 updateApply();
 const ok=watchLevels().length>0;
 if(study&&!ok){study=null;el('results').textContent='Session or expiry changed. Recalculate for this selection.';stage(1,'NEEDS REVIEW');}
 el('comparison').textContent=compareWatch(current);
 if(ranked.length){
  renderSpreads();
  el('list').innerHTML=comparison(ranked);
 }
 chart();
}
function showStudy(d){
  study=d;
  el('results').innerHTML='<div class="grid">'+['PE','CE'].map(k=>{
   const r=d.levels[k],put=k==='PE';
   return '<div class="note"><b>'+k+' SELL WATCH · '+(r.strike?n(r.strike):'No listing')+'</b><br>P'+d.percentile+' · '+(put?'−':'+')+pct(put?d.down:d.up)+' · Reference '+n(r.reference)+' · Covered '+pct(put?d.down_cover:d.up_cover)+'</div>';
  }).join('')+'</div>'+metrics({'Joint no-touch':pct(d.joint),'Rolling windows':d.count,'Trading sessions':d.sessions,'Reference close':n(d.reference),['Absolute P'+d.percentile]:pct(d.absolute),'Mean absolute close move':pct(d.mean_final),'Mean max move':pct(d.mean_max),'Worst breach (pp)':n(d.breach)})+
   '<small>'+esc([d.source,d.start+' – '+d.end,d.freshness,d.horizon+' sessions',d.method,'v'+d.version,stamp(d.asof),...d.warnings].join(' · '))+' Overlapping windows are dependent. Historical coverage includes equality. Selected-strike touches count equality and use current spot distance.</small>';
  el('results').innerHTML+='<small> Worst excursion −'+pct(d.worst_down)+' / +'+pct(d.worst_up)+' · '+Math.max(0,d.count-1)+' adjacent overlapping pairs</small>';
  stage(1,'COMPLETE');
  el('watchStatus').textContent=watchReady('PE')||watchReady('CE')?'Choose a spread or both wings. Applying a selection sends no orders.':'No listed watch strikes. Check expiry and recalculate.';
}
let movementRevision=0,movementTimer;
el('recalc').onclick=async()=>{
 clearTimeout(movementTimer);
 const seq=++movementRevision;
 const b=el('recalc');b.disabled=true;updateApply();el('watchStatus').textContent='';
 el('results').textContent='Checking completed daily sessions…';
 try{
  const d=await api('movement',{years:+val('years'),sessions:+val('sessions'),percentile:+val('percentile'),expiry:val('expiry')});
  if(seq===movementRevision&&d.expiry===val('expiry'))showStudy(d);
 }catch(e){if(seq!==movementRevision)return;study=null;stage(1,'BLOCKED');el('results').textContent=e.message;}
 finally{if(seq===movementRevision){b.disabled=false;displayStudy();}}
};
for(const id of ['years','sessions','percentile'])el(id).onchange=()=>{
 {
  movementRevision++;clearTimeout(movementTimer);study=null;chart();
  el('comparison').textContent='Recalculating historical coverage…';
  movementTimer=setTimeout(()=>el('recalc').onclick(),400);
 }
 stage(1,'NEEDS REVIEW');updateApply();el('watchStatus').textContent='Recalculate to use the changed settings.';};
el('direction').onclick=()=>{
 if(plusDesk){
  openPlus('overview');
  el('details').closest('details').open=true;
  el('refresh').click();
 }else{recalcRisk();revealDesk('ranking');}
};
el('candidates').onclick=()=>{el('list').parentElement.open=true;revealDesk('ranking');};
