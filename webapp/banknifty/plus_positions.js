// Independent of the selected strategy, simulated positions and order monitor.
document.addEventListener('DOMContentLoaded',()=>{
 const expiry=el('kiteExpiry'),host=el('kiteCurve'),status=el('kiteAsOf');
 let snapshot,busy=false;
 function draw(){
  const p=snapshot.payoffs[expiry.value];
  if(!p){
   host.textContent=snapshot.rows.length?'Payoff unavailable. Check expiry, contract details and average prices in Kite.':'No open NIFTY options in Kite.';
   return;
  }
  const amount=v=>v==='Unbounded'?v:cash(v);
  host.innerHTML=metrics({'Open legs':p.count,'NIFTY CMP':cash(snapshot.spot),'Kite MTM':cash(p.mtm),
    'Max profit':amount(p.peak),'Max loss':amount(p.loss),'Breakevens':p.roots.map(x=>n(x)).join(' / ')||'None'})+
    '<div class="pf">'+p.svg+'</div>';
  const svg=host.querySelector('svg[data-payoff]'),out=host.querySelector('.pf-total');
  const data=JSON.parse(svg.dataset.payoff),hint=out.textContent;
  svg.onpointerdown=svg.onpointermove=e=>{
   const x=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse()).x;
   const s=data.lo+(data.hi-data.lo)*Math.min(1,Math.max(0,(x-90)/data.axisWidth));
   const pnl=data.legs.reduce((v,[kind,k,q,avg])=>v+q*(Math.max(0,(s-k)*(kind==='CE'?1:-1))-avg),data.realised);
   out.textContent='Settlement '+n(s)+' · Expiry P&L '+cash(pnl)+(data.spot?' · '+n(s-data.spot)+' pts from CMP':'');
  };
  svg.onpointerleave=()=>out.textContent=hint;
 }
 async function refresh(){
  if(busy||document.hidden||host.closest('[role="tabpanel"]')?.hidden)return;
  busy=true;
  try{
   snapshot=await api('holdings');
   const prior=expiry.value,dates=[...new Set(snapshot.rows.map(r=>r.expiry).filter(Boolean))].sort();
   expiry.replaceChildren(...dates.map(d=>new Option(d,d)));
   if(dates.includes(prior))expiry.value=prior;
   expiry.disabled=!dates.length;
   status.textContent=stamp(snapshot.asof)+' · '+snapshot.session+(snapshot.spot?'':' · Fresh CMP unavailable');
   draw();
  }catch{
   expiry.disabled=true;
   host.replaceChildren();
   status.textContent='Kite positions unavailable. Check the selected profile and refresh MTM.';
  }finally{busy=false;}
 }
 expiry.onchange=draw;
 el('monitor').addEventListener('click',refresh);
 document.addEventListener('visibilitychange',refresh);
 const panel=host.closest('[role="tabpanel"]');
 if(panel)new MutationObserver(refresh).observe(panel,{attributes:true,attributeFilter:['hidden']});
 setInterval(refresh,30000);
 refresh();
});
