const $=id=>document.getElementById(id);
const active={exchange:'NSE',market_category:'Index',display_symbol:'BANKNIFTY'};
let chart,feed,request=0;
const controller=new AbortController();
const persist=async()=>{};
const error=e=>{$('chartCaption').textContent=e.message;};
const option=(value,label)=>new Option(label,value);
const send=message=>parent.postMessage(message,'*');
async function api(){
 if(!feed.analysis)throw Error('Direction unavailable for this snapshot');
 return feed.analysis;
}
/* candle range */
const scaleToCandles=typeof candleRange==='function';
const studyScale=original=>scaleToCandles&&$('candleFocus').dataset.on==='1'?null:original();
/* shared tools */
configureTools();
{
 $('bankTools').style.display='none';
 const focus=document.createElement('button');
 focus.textContent='Focus candles';
 $('fit').after(focus);
 focus.onclick=()=>{
  focus.dataset.on=focus.dataset.on==='1'?'0':'1';
  focus.textContent=focus.dataset.on==='1'?'Fit strikes':'Focus candles';
  if(scaleToCandles)chart?.priceScale('right').applyOptions({autoScale:true});
  drawBasketLines();
 };
 focus.id='candleFocus';
 const fitBasket=document.createElement('button');
 fitBasket.textContent='Fit basket';
 focus.after(fitBasket);
 fitBasket.onclick=()=>{
  focus.dataset.on='0';focus.textContent='Focus candles';
  chart?.priceScale('right').applyOptions({autoScale:true});
  drawBasketLines();chart?.timeScale().fitContent();
 };
 $('priceLevels').checked=false;
 $('frame').add(option('week','Weekly'));
 $('chartTools').insertAdjacentHTML('afterend','<details id="studies"><summary>Indicators · completed candles</summary>'+
  ['EMA20','EMA50','EMA200','Hull55','ATR bands','Bollinger','Supertrend'].map((name,i)=>'<label><input type="checkbox" data-series="'+i+'" '+(i<3?'checked':'')+'>'+name+'</label>').join(' ')+
  '<select id="lower" aria-label="Lower indicator"><option>None</option><option>ADX / DMI</option><option>ER5 / ER10</option><option>RSI14</option><option>ATR14</option></select></details>');
 $('indicators').parentElement.hidden=true;
 $('studies').onchange=applyStudies;
 $('period').add(option('week','1W'),1);
}
let layers={lines:[]},plotted=[],optional=[];
function applyStudies(){
 if(!chart||!chartData)return;
 for(const s of optional)chart.removeSeries(s);
 optional=[];
 const checked=i=>document.querySelector('[data-series="'+i+'"]').checked;
 trends.forEach((s,i)=>s.applyOptions({visible:checked(i)}));
 const bars=chartData.candles;
 const series=(name,color,values,pane=0)=>{
  const data=bars.flatMap((b,i)=>Number.isFinite(values[i])?[{time:b.time,value:values[i]}]:[]);
  if(!data.length)return;
  const s=chart.addSeries(LightweightCharts.LineSeries,{title:name,color,lineWidth:1,
    priceLineVisible:false,lastValueVisible:!!pane},pane);
  if(scaleToCandles&&!pane)s.applyOptions({autoscaleInfoProvider:studyScale});
  s.setData(data);optional.push(s);
 };
 if(checked(3))series('Hull 55','#4bdeb8',bars.map(b=>b.hma55));
 const lower=$('lower').value;
 if(!checked(4)&&!checked(5)&&!checked(6)&&lower==='None')return;
 const wilder=a=>{
  let sum=0;
  return a.map((v,i)=>{
   if(i<14)sum+=v;else sum+=v-sum/14;
   return i<13?null:sum/14;
  });
 };
 const prev=i=>bars[Math.max(0,i-1)];
 const closes=bars.map(b=>b.close);
 const atr=wilder(bars.map((b,i)=>Math.max(b.high,prev(i).close)-Math.min(b.low,prev(i).close)));
 for(const sign of [1,-1]){
  if(checked(4))series('ATR ×2','#e7ae5c',bars.map((b,i)=>atr[i]==null?null:b.close+sign*2*atr[i]));
  if(checked(5))series('BB20','#87b2ef',bars.map((b,i)=>{
   if(i<19)return null;
   const w=closes.slice(i-19,i+1),mean=w.reduce((a,v)=>a+v,0)/20;
   return mean+sign*2*Math.sqrt(w.reduce((a,v)=>a+(v-mean)**2,0)/20);
  }));
 }
 if(checked(6)){
  let hi,lo,bull=false;
  series('Supertrend 14 ×3','#fa83bd',bars.map((b,i)=>{
   if(atr[i]==null)return null;
   const mid=(b.high+b.low)/2,u=mid+3*atr[i],d=mid-3*atr[i];
   if(hi==null||u<hi||prev(i).close>hi)hi=u;
   if(lo==null||d>lo||prev(i).close<lo)lo=d;
   bull=bull?b.close>=lo:b.close>hi;
   return bull?lo:hi;
  }));
 }
 if(lower==='ATR14')series('ATR14','#f4b758',atr,1);
 if(lower==='ER5 / ER10')for(const k of [5,10])series('ER'+k,k===5?'#61cbe3':'#e9b35a',closes.map((c,i)=>{
  if(i<k)return null;
  let path=0;for(let j=i-k+1;j<=i;j++)path+=Math.abs(closes[j]-closes[j-1]);
  return path?Math.abs(c-closes[i-k])/path:0;
 }),1);
 if(lower==='RSI14'){
  const change=closes.slice(1).map((v,i)=>v-closes[i]);
  const up=wilder(change.map(x=>Math.max(0,x))),down=wilder(change.map(x=>Math.max(0,-x)));
  series('RSI14','#d6adff',[null,...up.map((v,i)=>v+down[i]?100*v/(v+down[i]):null)],1);
 }
 if(lower==='ADX / DMI'){
  const dm=sign=>wilder(bars.map((b,i)=>{
   const u=b.high-prev(i).high,d=prev(i).low-b.low;
   return sign===1?(u>d&&u>0?u:0):(d>u&&d>0?d:0);
  })).map((x,i)=>atr[i]?100*x/atr[i]:null);
  const p=dm(1),m=dm(-1);
  series('+DI','#48cb9b',p,1);series('−DI','#ff7f82',m,1);
  const dx=p.map((v,i)=>v+m[i]?100*Math.abs(v-m[i])/(v+m[i]):0);
  series('ADX14','#ecb456',Array(13).fill(null).concat(wilder(dx.slice(13))),1);
 }
}
function trackExtremes(bars){
 const owner=chart,series=candles;
 const guides=[];
 let previous='';
 function update(visible){
  if(owner!==chart)return;
  const range=visible&&candleRange(bars,visible);
  const key=range?range.high+'|'+range.low:'';
  if(key===previous)return;
  previous=key;
  while(guides.length)series.removePriceLine(guides.pop());
  if(!range)return;
  const {high,low}=range;
  for(const [price,title,color] of high===low?[[high,'HIGH / LOW','#9fbbd2']]:
      [[high,'HIGH','#31bd9b'],[low,'LOW','#ed7878']]){
   guides.push(series.createPriceLine({price,title,color,lineWidth:2,lineStyle:2,axisLabelVisible:true}));
  }
 }
 const scale=owner.timeScale();
 scale.subscribeVisibleTimeRangeChange(update);
 requestAnimationFrame(()=>{if(owner===chart)update(scale.getVisibleRange())});
}
function drawBasketLines(){
 if(!candles)return;
 for(const p of plotted)candles.removePriceLine(p);
 plotted=layers.lines.map(l=>candles.createPriceLine({...l,lineWidth:1,axisLabelVisible:true}));
 candles.applyOptions({autoscaleInfoProvider:original=>{
  const info=original();
  if(info?.priceRange&&$('candleFocus').dataset.on!=='1')for(const {price} of layers.lines){
   info.priceRange.minValue=Math.min(info.priceRange.minValue,price);
   info.priceRange.maxValue=Math.max(info.priceRange.maxValue,price);
  }
  return info;
 }});
}
function shade(){
 candles.attachPrimitive?.({paneViews:()=>[{zOrder:()=>'bottom',renderer:()=>({draw:target=>{
  if(!layers.zones)return;
  target.useMediaCoordinateSpace(({context:ctx,mediaSize:s})=>{
   const y=layers.zones.map(p=>candles.priceToCoordinate(p));
   if(y.some(v=>!Number.isFinite(v)))return;
   const band=(low,high,color)=>{ctx.fillStyle=color;ctx.fillRect(0,high,s.width,low-high);};
   band(s.height,y[0],'#f5525224');band(y[5],0,'#f5525224');
   band(y[1],y[4],'#39acd01c');band(y[2],y[3],'#19bc7730');
  });
 }})}]});
}
$('frame').value='15minute';
$('chartCaption').textContent='Waiting for the BANKNIFTY market snapshot…';
function paint(series){
 if(!series?.candles?.length){
  $('chartCaption').textContent=series?.status||'Completed candles unavailable';
  return;
 }
 const data={...series,last_price:feed.spot,market_session:feed.session,quote_quality:feed.quality,timezone:'Asia/Kolkata'};
 if(!window.LightweightCharts){
  $('chartCaption').textContent='Chart library unavailable · use the market overview chart above';
  send({type:'fallback'});getDirection();return;
 }
 /* shared plot */
 {
  chart.timeScale().applyOptions({tickMarkFormatter:t=>new Date(t*1000).toLocaleString('en-GB',
    {timeZone:'Asia/Kolkata',...(['week','day'].includes($('frame').value)?{day:'numeric',month:'short'}:{hour:'2-digit',minute:'2-digit'})})});
  if(scaleToCandles){
   for(const s of trends)s.applyOptions({autoscaleInfoProvider:studyScale});
   chart.priceScale('right').applyOptions({autoScale:true,scaleMargins:{top:.09,bottom:.09}});
   trackExtremes(data.candles);
  }
  optional=[];applyStudies();shade();drawBasketLines();
  const caption=$('chartCaption'),baseText=caption.textContent;
  chart.subscribeCrosshairMove(event=>{
   const b=event.seriesData.get(candles);
   caption.textContent=b?dateLabel(b.time)+' · O '+b.open+' H '+b.high+' L '+b.low+' C '+b.close:baseText;
  });
 }
 requestAnimationFrame(resize);
}
let scaleInterval='';
function load(){
 const interval=[$('frame').value,$('period').value,$('weekly').checked].join('/');
 if(scaleToCandles&&interval!==scaleInterval){
  $('candleFocus').dataset.on='1';
  $('candleFocus').textContent='Fit strikes';
  scaleInterval=interval;
 }
 request++;plotted=[];
 if(chart){chart.remove();chart=null;}
 resetTools();
 if(!feed)return;
 if($('frame').value==='week'){
  send({type:'history',request,months:12,interval:'week'});return;
 }
 const months=Number($('period').value);
 if(months){
  send({type:'history',request,months,interval:$('weekly').checked?'week':'day'});
  return;
 }
 let bars=feed.frames[$('frame').value]?.bars||[];
 if(!bars.length&&feed.frames.day?.bars?.length){
  $('frame').value='day';bars=feed.frames.day.bars;
  $('rangeNote').textContent='Requested interval unavailable · daily fallback';
 }
 if($('period').value==='week'&&bars.length)bars=bars.filter(b=>b.time>bars.at(-1).time-604800);
 const ema=k=>bars.filter(b=>Number.isFinite(b[k])).map(b=>({time:b.time,value:b[k]}));
 paint({status:'Completed',candles:bars,ema20:ema('e20'),ema50:ema('e50'),ema200:ema('e200')});
}
window.addEventListener('message',e=>{
 if(e.source!==parent)return;
 if(e.data?.type==='layers'){layers=e.data;drawBasketLines();return;}
 if(e.data?.type==='market'){feed=e.data;load();}
 if(e.data?.type==='history'&&e.data.request===request)paint(e.data.series);
});
new ResizeObserver(()=>{
 if(!workspace.classList.contains('expanded'))send({type:'height',height:workspace.offsetHeight});
}).observe(workspace);
send({type:'ready'});

