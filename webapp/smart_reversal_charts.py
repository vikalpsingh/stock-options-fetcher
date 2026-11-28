"""Reusable three-panel oscillator chart using the app's existing chart library."""
import json
import uuid


def render(daily, hourly=None, five=None):
    data={'Daily':(daily or {}).get('history') or [],'60-minute':(hourly or {}).get('history') or [],'5-minute':five or []}
    if not any(data.values()):return ''
    key='sre-'+uuid.uuid4().hex
    payload=json.dumps(data,allow_nan=False).replace('<','\\u003c')
    return f'''<details class="sre-chart" id="{key}"><summary>Price · RSI(14) · Williams %R(14)</summary>
<label>Timeframe <select data-frame><option>Daily</option><option>60-minute</option><option>5-minute</option></select></label>
<label>History <select data-months><option value="1">1 month</option><option value="3">3 months</option><option value="6">6 months</option></select></label>
<small>Completed stock candles · IST · available history only. Research signals are not confirmed trades.</small>
<div data-chart="close" style="height:190px"></div><div data-chart="rsi14" style="height:130px"></div><div data-chart="williams_r14" style="height:130px"></div><p data-readout aria-live="polite"></p>
<script type="application/json" data-source>{payload}</script></details>'''+SCRIPT


SCRIPT='''<script>(()=>{
 document.querySelectorAll('.sre-chart:not([data-bound])').forEach(root=>{
 root.dataset.bound='yes';const data=JSON.parse(root.querySelector('[data-source]').textContent);
 let charts=[],sync=false;const readout=root.querySelector('[data-readout]');
 const ist=t=>new Date(t*1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'});
 async function draw(){if(!root.open)return;
 try{
 if(!window.LightweightCharts){window.sreLibrary=window.sreLibrary||new Promise((resolve,reject)=>{const s=document.createElement('script');s.src='https://cdn.jsdelivr.net/npm/lightweight-charts@5.0.9/dist/lightweight-charts.standalone.production.js';s.onload=resolve;s.onerror=reject;document.head.appendChild(s);});await window.sreLibrary;}
 charts.forEach(c=>c.remove());charts=[];
 const rows=data[root.querySelector('[data-frame]').value]||[];
 if(!rows.length){root.querySelectorAll('[data-chart]').forEach(b=>b.textContent='Completed history unavailable for this timeframe.');return;}
 const cutoff=new Date(rows.at(-1).at);cutoff.setMonth(cutoff.getMonth()-Number(root.querySelector('[data-months]').value));
 const visible=rows.filter(r=>Date.parse(r.at)>=cutoff.getTime());const LC=window.LightweightCharts;
 for(const [field,color,levels] of [['close','#137b97',[]],['rsi14','#7657b5',[30,70]],['williams_r14','#a46e16',[-80,-20]]]){
 const box=root.querySelector('[data-chart="'+field+'"]');box.textContent='';
 const chart=LC.createChart(box,{autoSize:true,layout:{background:{type:'solid',color:'#ffffff'},textColor:'#334155'},timeScale:{timeVisible:true,tickMarkFormatter:ist},localization:{timeFormatter:ist}});
 const series=chart.addSeries(LC.LineSeries,{color,lineWidth:2,title:field});
 series.setData(visible.map(r=>Number.isFinite(r[field])?{time:Date.parse(r.at)/1000,value:r[field]}:{time:Date.parse(r.at)/1000}));
 levels.forEach(price=>series.createPriceLine({price,color:'#aa8585',lineWidth:1,lineStyle:LC.LineStyle.Dotted,axisLabelVisible:true}));
 chart.subscribeCrosshairMove(p=>{const row=visible.find(r=>Date.parse(r.at)/1000===p.time);if(row)readout.textContent=ist(p.time)+' | Price '+row.close+' | RSI '+(row.rsi14?.toFixed(2)??'Unavailable')+' | Williams %R '+(row.williams_r14?.toFixed(2)??'Unavailable');});
 chart.timeScale().subscribeVisibleLogicalRangeChange(range=>{if(sync||!range)return;sync=true;charts.filter(c=>c!==chart).forEach(c=>c.timeScale().setVisibleLogicalRange(range));sync=false;});
 charts.push(chart);chart.timeScale().fitContent();
 }
 }catch(e){readout.textContent='Chart unavailable; server indicator values remain visible.';}
 }
 root.addEventListener('toggle',draw);root.querySelectorAll('select').forEach(s=>s.addEventListener('change',draw));
 });})();</script>'''
