(async()=>{
 const box=document.getElementById('smart-entry-chart');
 try{
 if(!window.LightweightCharts)await new Promise((resolve,reject)=>{const s=document.createElement('script');s.src='https://cdn.jsdelivr.net/npm/lightweight-charts@5.0.9/dist/lightweight-charts.standalone.production.js';s.onload=resolve;s.onerror=reject;document.head.appendChild(s);});
 const data=JSON.parse(document.getElementById('smart-entry-chart-data').textContent),LC=window.LightweightCharts;
 const chart=LC.createChart(box,{autoSize:true,layout:{background:{type:'solid',color:'#ffffff'},textColor:'#334155'},timeScale:{timeVisible:true},localization:{timeFormatter:t=>new Date(t*1000).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'})}});
 let price;
 for(const [key,color] of [['close','#168eab'],['vwap','#d68d21']]){const series=chart.addSeries(LC.LineSeries,{color,lineWidth:2,title:key});series.setData(data.chart.map(p=>({time:Date.parse(p.at)/1000,value:p[key]})));if(key==='close')price=series;}
 for(const key of ['opening_high','opening_low'])if(Number.isFinite(data[key]))price.createPriceLine({price:data[key],color:'#8994a3',lineWidth:1,lineStyle:LC.LineStyle.Dotted,axisLabelVisible:true,title:key});
 if(data.signal_at)LC.createSeriesMarkers(price,[{time:Date.parse(data.signal_at)/1000,position:'aboveBar',color:'#986324',shape:'circle',text:'Research setup'}]);
 chart.timeScale().fitContent();
 }catch(e){box.textContent='Chart unavailable; server decisions remain visible above.';}
})();