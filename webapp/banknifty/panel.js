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
/* shared tools */
configureTools();
$('frame').querySelector('[value="30minute"]').remove();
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
  getDirection();return;
 }
 /* shared plot */
}
function load(){
 request++;
 if(chart){chart.remove();chart=null;}
 resetTools();
 if(!feed)return;
 const months=Number($('period').value);
 if(months){
  send({type:'history',request,months,interval:$('weekly').checked?'week':'day'});
  return;
 }
 const bars=feed.frames[$('frame').value]?.bars||[];
 const ema=k=>bars.filter(b=>Number.isFinite(b[k])).map(b=>({time:b.time,value:b[k]}));
 paint({status:'Completed',candles:bars,ema20:ema('e20'),ema50:ema('e50'),ema200:ema('e200')});
}
window.addEventListener('message',e=>{
 if(e.source!==parent)return;
 if(e.data?.type==='market'){feed=e.data;load();}
 if(e.data?.type==='history'&&e.data.request===request)paint(e.data.series);
});
new ResizeObserver(()=>{
 if(!workspace.classList.contains('expanded'))send({type:'height',height:workspace.offsetHeight});
}).observe(workspace);
send({type:'ready'});

