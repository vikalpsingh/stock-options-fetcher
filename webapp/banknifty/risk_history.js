// Same completed DTV series and controls as NIFTY. Render locally even without the chart CDN.
(()=>{
 const byId=id=>document.getElementById(id);
 const {data:{history},config}=JSON.parse(byId('dtv-data').textContent);
 const box=byId('dtv-chart'),range=byId('dtv-range'),legend=byId('dtv-chart-legend'),tip=byId('dtv-chart-hover');
 const buttons=document.querySelectorAll('[data-dtv-chart]');
 const modes={
  er:[['er5','er10'],[config.er_veto_threshold,config.er_warning_threshold]],
  adx:[['adx14','plus_di','minus_di'],[config.adx_developing_threshold,config.adx_trend_threshold]],
  price:[['close','ema20'],[]],slope:[['ema_slope'],[0]]
 };
 const colors=['#0784a5','#d16b0b','#994782'];
 const fmt=x=>Number(x).toFixed(2);
 let mode='er';
 function draw(){
  buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.dtvChart===mode)));
  if(!history.length){box.textContent='Completed daily history unavailable.';tip.textContent='';return;}
  const cutoff=new Date(history.at(-1).date+'T00:00:00Z');
  cutoff.setUTCMonth(cutoff.getUTCMonth()-Number(range.value));
  const rows=history.filter(p=>p.date>=cutoff.toISOString().slice(0,10));
  const [keys,limits]=modes[mode], values=rows.flatMap(p=>keys.map(k=>p[k])).concat(limits);
  const lo=mode==='er'?0:Math.min(...values),hi=mode==='er'?1:Math.max(...values);
  const w=Math.max(260,box.clientWidth),x=i=>12+(w-83)*i/Math.max(1,rows.length-1);
  const y=v=>201-174*(v-lo)/(hi-lo||1);
  const lines=[];
  for(let i=0;i<5;i++){
   const v=lo+(hi-lo)*i/4;
   lines.push('<path d="M12 '+y(v)+'H'+(w-71)+'" stroke="#e1ecef"/><text x="'+(w-65)+'" y="'+(y(v)+3)+'">'+fmt(v)+'</text>');
  }
  for(const limit of limits)lines.push('<path d="M12 '+y(limit)+'H'+(w-71)+'" stroke="#8998a3" stroke-dasharray="4 4"/>');
  keys.forEach((key,j)=>lines.push('<polyline fill="none" stroke="'+colors[j]+'" stroke-width="2" points="'+rows.map((r,i)=>x(i)+','+y(r[key])).join(' ')+'"/>'));
  const stride=Math.max(1,Math.ceil(rows.length*75/(w-83)));
  rows.forEach((p,i)=>{
   if(i%stride===0)lines.push('<text x="'+Math.max(30,x(i))+'" y="236" text-anchor="middle">'+p.date.slice(5)+'</text>');
   for(const [key,offset,color] of [['ce_status',-10,'#b64029'],['pe_status',16,'#6749bc']]){
    if(p[key]!=='BLOCK')continue;
    const label=x(1)-x(0)>10||!i||rows[i-1][key]!=='BLOCK';
    lines.push('<text text-anchor="middle" fill="'+color+'" x="'+x(i)+'" y="'+(y(p[keys[0]])+offset)+'">'+(label?key[0].toUpperCase():'·')+'</text>');
   }
  });
  legend.innerHTML=keys.map((k,i)=>'<b style="color:'+colors[i]+'">'+k.toUpperCase()+'</b>').join(' · ')+
   ' · '+rows[0].date+' – '+rows.at(-1).date+' · C / P veto · MM-DD';
  box.innerHTML='<svg width="100%" height="240" viewBox="0 0 '+w+' 240" style="font:10px system-ui;fill:#31526a">'+lines.join('')+'<path id="cursor" stroke="#76909e" stroke-dasharray="3 3"/></svg>';
  function inspect(i){
   const p=rows[i];
   byId('cursor').setAttribute('d','M'+x(i)+' 12V218');
   tip.textContent=p.date+' · BANKNIFTY '+fmt(p.close)+' · EMA20 '+fmt(p.ema20)+' · Slope '+fmt(p.ema_slope)+
    ' · ER5 / ER10 '+fmt(p.er5)+' / '+fmt(p.er10)+' · ADX '+fmt(p.adx14)+' · +DI / −DI '+fmt(p.plus_di)+' / '+fmt(p.minus_di)+
    ' · '+p.market_regime+' · PE '+p.pe_status+' / CE '+p.ce_status+
    ['PE','CE'].filter(k=>p[k.toLowerCase()+'_status']!=='ALLOW').map(k=>' · '+p.reasons[k]).join('');
  }
  box.onpointermove=box.onpointerdown=e=>inspect(Math.max(0,Math.min(rows.length-1,Math.round((e.clientX-box.getBoundingClientRect().left-12)/(x(1)-x(0))))));
  inspect(rows.length-1);
 }
 buttons.forEach(b=>b.onclick=()=>{mode=b.dataset.dtvChart;draw();});
 range.onchange=draw;
 new ResizeObserver(draw).observe(box);
 draw();
})();
