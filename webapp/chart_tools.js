// Research-only controls. One observer and one set of listeners per workspace.
const workspace=$('workspace'), canvas=$('canvas');
const indian=new Intl.NumberFormat('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
const points=p=>Number.isFinite(p)?indian.format(p):'—';
const dateLabel=t=>new Date(t*1000).toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric'});
let candles,trends=[],lines=[],snapshot,chartData,directionRequest=0,restoreView;
function isBank(){return active?.exchange==='NSE'&&active.market_category==='Index'&&['NIFTY BANK','BANKNIFTY'].includes(active.display_symbol);}
function resetTools(){
 directionRequest++;lines=[];trends=[];candles=null;snapshot=null;chartData=null;restoreView=null;
 $('chartCaption').textContent='Loading completed candles…';
 $('signal').textContent=$('analysis').textContent=$('watched').textContent='';
 $('watchLevels').disabled=$('legLevels').disabled=true;
 $('legTools').hidden=true;
}
function configureTools(){
 const bank=isBank();
 for(const k of ['period','bankTools','intelligence'])$(k).hidden=!bank;
 $('ticker').textContent=bank?'BANKNIFTY':active.display_symbol;
 $('period').value='';$('weekly').checked=false;$('weeklyLabel').hidden=true;
 $('rangeNote').textContent='Long ranges use daily candles';
}
function historyQuery(){
 if(!isBank()||!$('period').value)return '';
 return '&months='+$('period').value+'&interval='+($('weekly').checked?'week':'day');
}
$('period').onchange=()=>{
 const months=+$('period').value;
 if(months)$('frame').value='day';
 $('weeklyLabel').hidden=months<6;
 if(months<6)$('weekly').checked=false;
 $('rangeNote').textContent=months?'Daily history · completed bars only':'Long ranges use daily candles';
 load();
};
$('weekly').onchange=()=>{
 $('rangeNote').textContent=$('weekly').checked?'Completed weeks from daily OHLC':'Daily history';
 load();
};
$('frame').onchange=()=>{
 if($('frame').value!=='day'){ $('period').value='';$('weeklyLabel').hidden=true; }
 $('weekly').checked=false;
 $('rangeNote').textContent='Long ranges use daily candles';
 load();
};
$('indicators').onchange=()=>{
 for(const series of trends)series.applyOptions({visible:$('indicators').checked});
 persist().catch(error);
};
function resize(){
 if(!chart||!canvas.clientWidth||!canvas.clientHeight)return;
 const scale=chart.timeScale(),view=restoreView||scale.getVisibleLogicalRange();
 chart.resize(canvas.clientWidth,canvas.clientHeight);
 if(view)scale.setVisibleLogicalRange(view);
 restoreView=null;
}
new ResizeObserver(resize).observe(canvas);
function expand(on){
 restoreView=chart?.timeScale().getVisibleLogicalRange();
 workspace.classList.toggle('expanded',on);
 $('fullscreen').textContent=on?'Exit fullscreen':'Fullscreen';
 requestAnimationFrame(resize);
}
$('fullscreen').onclick=async()=>{
 if(document.fullscreenElement===workspace){await document.exitFullscreen();return;}
 if(workspace.classList.contains('expanded')){expand(false);return;}
 expand(true);
 try{await workspace.requestFullscreen?.();}catch{ /* CSS fallback remains active. */ }
};
document.addEventListener('fullscreenchange',()=>expand(document.fullscreenElement===workspace));
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&workspace.classList.contains('expanded')){
  if(document.fullscreenElement)document.exitFullscreen();else expand(false);
 }
});
$('fit').onclick=()=>chart?.timeScale().fitContent();
for(const [key,factor] of [['zoomIn',.75],['zoomOut',1.33]]){
 $(key).onclick=()=>{
  const scale=chart?.timeScale(),view=scale?.getVisibleLogicalRange();
  if(view)scale.setVisibleLogicalRange({from:view.to-(view.to-view.from)*factor,to:view.to});
 };
}
function showTools(data){
 chartData=data;
 const bars=data.candles;
 $('chartCaption').textContent=[data.status,data.interval==='week'?'Weekly':$('frame').selectedOptions[0].text,
  dateLabel(bars[0].time)+' – '+dateLabel(bars.at(-1).time),bars.length+' bars',data.market_session,data.quote_quality].join(' · ');
 if(isBank()){drawLevels();getDirection();}
}
function drawLevels(){
 if(!candles||!isBank())return;
 lines.forEach(l=>candles.removePriceLine(l));lines=[];
 const used=[];
 function mark(price,title,color){
  if(!Number.isFinite(price)||price<=0)return;
  const y=candles.priceToCoordinate(price);
  const visible=y!=null&&used.every(v=>Math.abs(v-y)>19);
  if(visible)used.push(y);
  lines.push(candles.createPriceLine({price,title:visible?title:'',color,lineWidth:1,lineStyle:2,axisLabelVisible:visible}));
 }
 candles.applyOptions({lastValueVisible:!chartData.last_price,priceLineVisible:!chartData.last_price});
 mark(chartData.last_price,chartData.quote_quality==='FRESH'?'SPOT':'LAST','#159888');
 $('watched').textContent='';
 if(!snapshot)return;
 const watched=[];
 if($('watchLevels').checked)for(const side of ['PE','CE']){
  const strike=snapshot.watch[side]?.strike;
  if(strike)watched.push(side+' P80 '+points(strike));
 }
 if($('legLevels').checked)for(const side of ['pe','ce']){
  if($(side+'Leg').value)watched.push('BUY '+side.toUpperCase()+' '+points(+$(side+'Leg').value));
 }
 if(watched.length)$('watched').textContent=snapshot.expiry+' · '+watched.join(' · ');
 if($('watchLevels').checked){
  for(const side of ['PE','CE'])mark(snapshot.watch[side]?.strike,side+' P80','#9069d3');
 }
 if($('priceLevels').checked){
  for(const [name,level] of Object.entries(snapshot.levels)){
   mark(level.high,name+' H','#bc645a');mark(level.low,name+' L','#398b87');
  }
 }
 if($('legLevels').checked){
  for(const side of ['pe','ce'])mark(+$(side+'Leg').value,'BUY '+side.toUpperCase(),'#4577b9');
 }
}
for(const id of ['priceLevels','watchLevels','legLevels','peLeg','ceLeg']){
 $(id).onchange=()=>{$('legTools').hidden=!$('legLevels').checked;drawLevels();};
}
function displayDirection(d){
 const container=$('analysis');
 container.replaceChildren();
 const text=s=>{const p=document.createElement('p');p.textContent=s;container.append(p);};
 const mid=d.frames['15minute'];
 $('signal').textContent=d.direction.replaceAll('_',' ')+' · '+d.freshness+(mid?' · ADX '+points(mid.adx):'');
 text([mid?.strength||'Strength unavailable',...['15minute','60minute','day'].map(k=>k+' '+(d.frames[k]?.bias||'—')),
  mid?.volatility,'Invalidation '+points(d.invalidation),'Research only'].join(' · '));
 const table=document.createElement('table');
 function row(values){
  const tr=table.insertRow();
  for(const v of values)tr.insertCell().textContent=v;
 }
 row(['Frame','Structure','EMA 20 / 50 / 200','ADX','+DI','−DI','RSI','ATR pts','ATR %','Completed candle (IST)']);
 for(const [key,r] of Object.entries(d.frames)){
  if(r)row([key,r.structure,r.ema.map(points).join(' / '),...[r.adx,r.plus,r.minus,r.rsi,r.atr,r.atr_pct].map(points),r.asof]);
 }
 container.append(table);
 text(d.vwap?'VWAP '+points(d.vwap.vwap)+' · '+d.vwap.symbol+' · '+d.vwap.source+' · '+d.vwap.asof:'Futures VWAP unavailable');
 text(Object.entries(d.levels).map(([key,r])=>key+' '+points(r.low)+' – '+points(r.high)+' · '+r.state).join(' | '));
 text('Watch · 1 year · 20 sessions · P80 · '+(d.expiry||'No verified expiry')+' · PE '+points(d.watch.PE?.strike)+' · CE '+points(d.watch.CE?.strike));
 if(d.missing.length)text('Unavailable · '+d.missing.join(', '));
 if(d.stale.length)text('Outside live freshness window · '+d.stale.join(', '));
 $('watchLevels').disabled=!Object.values(d.watch).some(w=>w.strike);
 for(const side of ['PE','CE']){
  const select=$(side.toLowerCase()+'Leg'),old=select.dataset.expiry===d.expiry?select.value:'',short=d.watch[side]?.strike;
  select.dataset.expiry=d.expiry||'';
  const choices=d.options.filter(r=>r.kind===side&&(side==='PE'?r.strike<short:r.strike>short))
   .sort((a,b)=>Math.abs(a.strike-short)-Math.abs(b.strike-short));
  select.replaceChildren(option('','BUY '+side),...choices.map(r=>option(r.strike,side+' '+points(r.strike))));
  if(choices.some(r=>r.strike===+old))select.value=old;
 }
 $('legLevels').disabled=!($('peLeg').length>1||$('ceLeg').length>1);
 $('legTools').hidden=$('legLevels').disabled||!$('legLevels').checked;
 drawLevels();
}
async function getDirection(){
 const id=++directionRequest;
 const weak=+$('weak').value,strong=+$('strong').value;
 $('signal').textContent='Checking trend…';
 try{
  if(!(weak>0&&weak<strong&&strong<100))throw Error('Use 0 < weak < strong < 100');
  const data=await api('/chart/direction?'+new URLSearchParams({id:active.id,weak,strong}),null,controller.signal);
  if(id!==directionRequest)return;
  snapshot=data;displayDirection(data);
 }catch(e){
  if(id===directionRequest){snapshot=null;$('watchLevels').disabled=$('legLevels').disabled=true;$('legTools').hidden=true;drawLevels();$('signal').textContent='UNCERTAIN';$('analysis').textContent=e.message;}
 }
}
$('directionRefresh').onclick=getDirection;

