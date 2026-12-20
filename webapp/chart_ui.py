"""Chart tab presentation; all provider/model strings use textContent."""
from html import escape
from pathlib import Path


def render(navigation):
    nav=''.join('<a href="/'+escape(key,quote=True)+'">'+escape(label)+'</a>' for key,label in navigation)
    return ('''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Chart · Income Desk</title>
'''+CHART_STYLE+'''</head><body><main><nav>'''+nav+'''</nav><h1>Chart</h1><p class="muted">Research only · No order execution · Prices and indicator periods follow the selected instrument and timeframe.</p>
<div class="categories" role="tablist" id="categories"></div>
<div class="toolbar"><input id="filter" placeholder="Filter this watchlist" aria-label="Filter watchlist"><select id="watchlist" aria-label="Instrument"></select><span id="venue"></span><button id="refresh">Refresh</button></div>
<div class="toolbar"><strong>Apply indicators</strong><label><input type="checkbox" id="script-wheel">Wheel Strategy</label><label><input type="checkbox" id="script-hull">Hull Suite</label><label><input type="checkbox" id="script-harmonics">Harmonics</label></div><div class="toolbar"><input id="universal" placeholder="Search any stock, index or symbol..." aria-label="Universal instrument search"><button id="search">Search</button><button id="add" disabled>Add verified result</button></div><div id="results"></div>
<div class="actions"><button id="favourite">☆ Favourite</button><button id="remove">Remove</button><button id="up">Move up</button><button id="down">Move down</button><label><input type="checkbox" id="favourites">Favourites only</label><select id="recent" aria-label="Recently viewed"><option>Recently viewed</option></select></div>
<p id="status" role="status">Loading saved watchlist…</p><p id="errors" role="alert"></p>
'''+WORKSPACE+'''<section id="wheel"><h2>Wheel Trader Smart V5.1</h2><p id="wheel-status">Select Wheel Strategy to show technical filters; portfolio eligibility remains unverified.</p><p>Option availability alone does not verify covered holdings, secured cash, earnings clearance or a valid strike. No actionable option signal is issued here.</p></section>
<p class="muted">Charts use the same <a href="https://www.tradingview.com/" style="color:inherit">TradingView Lightweight Charts™</a> library as TRADE. Indian equities and NSE indices only. Indicators are native research overlays, not a Pine Script runtime.</p></main>
'''+LIBRARY+SCRIPT.replace('/* chart tools */',Path(__file__).with_name('chart_tools.js').read_text(encoding='utf8'))+'</body></html>').encode('utf-8')


CHART_STYLE=r'''<style>body{margin:0;background:#101923;color:#dce7ef;font:14px system-ui}main{max-width:1600px;margin:auto;padding:18px}nav,.toolbar,.categories,.actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}nav a{color:#b5cbdc;text-decoration:none;padding:7px 12px;border:1px solid #344554;border-radius:6px}h1{font-size:22px;margin:20px 0 5px}h2{font-size:15px}button,input,select{font:inherit;background:#1c2c3c;color:#e0edf6;border:1px solid #41586a;border-radius:6px;padding:9px}button{cursor:pointer}button[aria-selected=true]{background:#0c706c;border-color:#4bd3c4}input{min-width:180px}#universal{flex:1;min-width:250px}.toolbar{margin:12px 0}#watchlist{min-width:270px;max-width:520px}#results button{display:block;width:100%;text-align:left;margin:4px 0}#canvas{height:540px;background:#131f2b}#workspace{border:1px solid #344554;border-radius:10px;overflow:hidden}#workspace:fullscreen{background:#101923}#workspace:fullscreen #canvas{height:80vh}.info{padding:12px;background:#182635}.metrics{display:flex;flex-wrap:wrap;gap:16px}.metrics strong{display:block;font-size:18px}.muted{color:#a1b4c5}#status{padding:10px 0;color:#e9bf68}#errors{color:#ff9a9a}#results{max-height:280px;overflow:auto}.layout{display:grid;grid-template-columns:1fr;gap:10px}#wheel{border:1px solid #4c5660;padding:12px;border-radius:8px}label{display:flex;gap:5px;align-items:center}@media(max-width:650px){main{padding:10px}.toolbar>*{max-width:100%;min-width:0}#watchlist,#universal{width:100%;min-width:0}#canvas{height:380px}}
[hidden]{display:none!important}input[type=checkbox]{min-width:0;accent-color:#49caba}
.layout,#workspace{min-width:0}#chartTools,#bankTools{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:8px 12px;background:#192c3b}
#chartTools>*{font-size:13px}#chartTools button,#chartTools select,#bankTools select{padding:6px 9px}
#fullscreen{margin-left:auto;background:#096c68}#signal{color:#71dfd1}
#bankTools,#chartCaption{font-size:12px;color:#bdd2e4;background:#122332}
#chartCaption,#intelligence{padding:8px 12px}#intelligence{border-top:1px solid #374e63}
#intelligence input{width:56px;min-width:0}#analysis{overflow:auto}#analysis table{width:100%;white-space:nowrap;text-align:right}
#analysis td,#analysis th{padding:6px;border-bottom:1px solid #354b60}summary{cursor:pointer}
.info h2{margin:0 0 6px}.info details{margin-top:6px;color:#9cb7c9;font-size:12px}
#workspace.expanded{position:fixed;inset:0;z-index:9999;width:100%;height:100dvh;display:flex;flex-direction:column;background:#101923;border:0;border-radius:0;overflow:auto}
#workspace.expanded .info{display:none}#workspace.expanded #canvas{flex:1 0 180px;height:auto}#workspace.expanded #intelligence{display:none}
#workspace.expanded #chartTools{position:sticky;top:0;z-index:3}
body:has(.expanded){overflow:hidden}
@media(max-width:650px){#chartTools,#bankTools{gap:6px;padding:6px}#chartTools>*{font-size:12px}.metrics{gap:8px}.metrics strong{font-size:14px}#chartCaption{font-size:11px}}
</style>'''

WORKSPACE=r'''<section id="workspace">
<div id="chartTools"><strong id="ticker"></strong><select id="frame" aria-label="Timeframe"><option value="5minute">5 minutes</option><option value="15minute">15 minutes</option><option value="30minute">30 minutes</option><option value="60minute">1 hour</option><option value="day">Daily</option></select><label><input id="indicators" type="checkbox" checked>EMA lines</label>
<select id="period" aria-label="History range" hidden><option value="">Recent</option><option value="1">1M</option><option value="3">3M</option><option value="6">6M</option><option value="12">1Y</option><option value="24">2Y</option><option value="36">3Y</option><option value="60">5Y</option></select>
<label id="weeklyLabel" hidden><input id="weekly" type="checkbox">Weekly</label>
<button id="zoomIn" aria-label="Zoom in">+</button><button id="zoomOut" aria-label="Zoom out">−</button><button id="fit">Fit</button>
<strong id="signal"></strong><button id="fullscreen">Fullscreen</button></div>
<div id="bankTools" hidden>
<label><input id="priceLevels" type="checkbox" checked>Price levels</label>
<label><input id="watchLevels" type="checkbox">PE/CE watch</label>
<label><input id="legLevels" type="checkbox">Option legs</label>
<span id="legTools" hidden><select id="peLeg" aria-label="Protective PE BUY"></select><select id="ceLeg" aria-label="Protective CE BUY"></select></span>
<span id="rangeNote"></span><strong id="watched"></strong></div><div class="info"><h2 id="name">Select an instrument</h2><div class="metrics" id="metrics"></div><details><summary>Data and indicator details</summary><p id="source" class="muted"></p><p id="overlay-status" class="muted"></p></details></div><div id="canvas"></div><div id="chartCaption" role="status"></div>
<details id="intelligence" hidden><summary>BANKNIFTY directional intelligence</summary>
<div class="toolbar">ADX boundaries <input id="weak" type="number" aria-label="Weak trend below" value="18" min="1" max="98">
<input id="strong" type="number" aria-label="Strong trend above" value="25" min="2" max="99"><button id="directionRefresh">Update analysis</button></div>
<div id="analysis"></div></details></section>
'''

PLOT=r'''chart=LightweightCharts.createChart($('canvas'),{autoSize:false,width:$('canvas').clientWidth,height:$('canvas').clientHeight,rightPriceScale:{minimumWidth:94,ticksVisible:true,borderColor:'#527086',alignLabels:true},layout:{background:{color:'#131f2b'},textColor:'#c8d8e6'},grid:{vertLines:{color:'#243342'},horzLines:{color:'#243342'}},timeScale:{minBarSpacing:0.05,timeVisible:$('frame').value!=='day',tickMarkFormatter:t=>new Date(t*1000).toLocaleString('en-IN',{timeZone:data.timezone,day:'2-digit',month:'short',...($('frame').value==='day'?{year:'2-digit'}:{hour:'2-digit',minute:'2-digit'})})},localization:{priceFormatter:points,timeFormatter:t=>new Date(t*1000).toLocaleString('en-IN',{timeZone:data.timezone})}});
candles=chart.addSeries(LightweightCharts.CandlestickSeries,{upColor:'#31bd9b',downColor:'#ed7878',borderVisible:false,wickUpColor:'#31bd9b',wickDownColor:'#ed7878'});candles.setData(data.candles);
if(data.volume?.some(v=>v.value>0)){const volumes=chart.addSeries(LightweightCharts.HistogramSeries,{priceFormat:{type:'volume'},priceScaleId:'volume',color:'#416c79'});volumes.setData(data.volume);chart.priceScale('volume').applyOptions({scaleMargins:{top:0.85,bottom:0}});}
for(const [key,color] of [['ema20','#55b4f1'],['ema50','#cc9aff'],['ema200','#e8ba67']]){
 if(key==='ema50'&&!isBank())continue;
 const series=chart.addSeries(LightweightCharts.LineSeries,{color,lineWidth:2,lastValueVisible:false,priceLineVisible:false,visible:$('indicators').checked});
 series.setData(data[key]||[]);trends.push(series);
}
$('overlay-status').textContent=(data.overlays?.messages||[]).join(' · ');
for(const line of data.overlays?.lines||[]){chart.addSeries(LightweightCharts.LineSeries,{color:line.color,lineWidth:2,title:line.name,lastValueVisible:false,priceLineVisible:false}).setData(line.data);}
for(const pattern of data.overlays?.patterns||[]){chart.addSeries(LightweightCharts.LineSeries,{color:pattern.bullish?'#44d7ad':'#f88e9d',lineWidth:2,title:pattern.name+' '+(pattern.bullish?'Bullish':'Bearish'),lastValueVisible:false,priceLineVisible:false}).setData(pattern.points);}
chart.timeScale().fitContent();showTools(data);
'''

LIBRARY=r'''<script src="https://cdn.jsdelivr.net/npm/lightweight-charts@5.0.9/dist/lightweight-charts.standalone.production.js"></script>'''

SCRIPT=r'''<script>(()=>{
const $=id=>document.getElementById(id);let state,active,chart,sequence=0,controller,searchController,searchSequence=0,unsaved=null,saveChain=Promise.resolve();
const option=(value,label)=>{const o=document.createElement('option');o.value=value;o.textContent=label;return o;};
const label=r=>r.display_symbol+' · '+r.company_name+' · '+r.exchange+(r.expiry?' · '+r.expiry:'');
async function api(path,body,signal){const r=await fetch(path,{credentials:'same-origin',signal,...(body?{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams(body)}:{})});if(!r.ok)throw Error('Request failed; check sign-in.');const data=await r.json();if(data.error)throw Error(data.error);return data;}
function error(e){if(e.name!=='AbortError')$('errors').textContent=e.message;}
function lists(){const selected=state.settings.selected,cat=state.settings.category,q=$('filter').value.toUpperCase();$('categories').replaceChildren();for(const name of state.categories){const b=document.createElement('button');b.textContent=name;b.setAttribute('role','tab');b.setAttribute('aria-selected',String(name===cat));b.onclick=()=>{state.settings.category=name;$('filter').value='';state.settings.selected=state.settings.by_category?.[name]||state.instruments.find(r=>r.market_category===name)?.id;lists();choose(state.settings.selected);};$('categories').append(b);}
$('watchlist').replaceChildren();for(const r of state.instruments.filter(r=>r.market_category===cat&&(!$('favourites').checked||r.favourite)&&label(r).toUpperCase().includes(q)))$('watchlist').append(option(r.id,(r.favourite?'★ ':'')+label(r)));$('watchlist').value=selected||'';
$('recent').replaceChildren(option('','Recently viewed'));for(const id of state.settings.recent||[]){const r=state.instruments.find(r=>r.id===id);if(r)$('recent').append(option(id,label(r)));}}
async function persist(){if(unsaved||!active)return;state.settings.selected=active.id;state.settings.category=active.market_category;state.settings.timeframe=$('frame').value;state.settings.indicators=$('indicators').checked;state.settings.scripts=Object.fromEntries(['wheel','hull','harmonics'].map(k=>[k,$('script-'+k).checked]));state.settings.by_category={...state.settings.by_category,[active.market_category]:active.id};const value=JSON.stringify(state.settings);saveChain=saveChain.catch(()=>{}).then(()=>api('/chart/update',{action:'settings',value}));await saveChain;}
function clear(){resetTools();if(chart){chart.remove();chart=null;}$('canvas').replaceChildren();$('metrics').replaceChildren();$('source').textContent='';$('overlay-status').textContent='';$('wheel-status').textContent='WAIT · No verified Wheel eligibility';}
async function choose(id,external=null){active=external||state.instruments.find(r=>r.id===id);if(!active)return;configureTools();unsaved=external;$('add').disabled=!external||external.provider!=='KITE';if(!external){state.settings.category=active.market_category;state.settings.selected=id;lists();}await load();}
async function load(){if(!active)return;const request=++sequence;controller?.abort();controller=new AbortController();clear();$('errors').textContent='';$('name').textContent=isBank()?'BANKNIFTY · NSE · Research':label(active);$('venue').textContent=active.exchange+' · '+(active.currency||'currency unverified');$('status').textContent='Resolving instrument → loading completed candles → calculating indicators…';
try{await persist();const data=await api('/chart/data?id='+encodeURIComponent(active.id)+'&frame='+encodeURIComponent($('frame').value)+historyQuery(),null,controller.signal);if(request!==sequence)return;
if(data.instrument?.provider==='KITE'&&active.id.startsWith('SEED:')&&data.instrument.id!==active.id){const old=active.id;active=data.instrument;state.instruments=state.instruments.map(r=>r.id===old?{...active,favourite:r.favourite}:r);state.settings.selected=active.id;state.settings.by_category={...state.settings.by_category,[active.market_category]:active.id};lists();}
$('status').textContent=data.status+(data.reason?' · '+data.reason:'');if(!data.candles?.length){$('chartCaption').textContent=$('status').textContent;return;}
if(!window.LightweightCharts)throw Error('Chart library unavailable. Check network/CDN access.');
const currency=data.instrument.currency;const fmt=v=>v===null||v===undefined?'Unavailable':typeof v==='number'?v.toFixed(2):v;
for(const [key,value] of Object.entries({['Last price ('+currency+')']:data.last_price,'Today %':data.day_change_pct,...data.indicators,...(isBank()?{EMA50:data.ema50?.at(-1)?.value}: {})})){const box=document.createElement('div'),small=document.createElement('small'),strong=document.createElement('strong');small.textContent=key;strong.textContent=fmt(value);box.append(small,strong);$('metrics').append(box);}
$('source').textContent=data.source+' · '+data.timezone+' · '+data.market_session+' · Last completed candle '+data.asof+' · Quote timestamp '+(data.quote_asof||'unavailable')+' · '+data.quote_quality+' · Fetched '+data.fetched_at+' · Warm-up bars '+data.bars_loaded;
$('wheel-status').textContent=data.wheel.status+' · WAIT · '+(data.option_supported?'Listed options found; eligibility unverified. ':'No verified option eligibility. ')+data.wheel.reason;
'''+PLOT+'''}catch(e){if(request===sequence){$('status').textContent=$('chartCaption').textContent='Chart unavailable';error(e);}}}
async function update(action){if(!active||unsaved)return;try{await api('/chart/update',{action,value:JSON.stringify({id:active.id})});state=await api('/chart/state');lists();if(action==='remove'){clear();active=null;$('status').textContent='Removed from watchlist; no broker data deleted.';}}catch(e){error(e);}}
for(const key of ['wheel','hull','harmonics'])$('script-'+key).onchange=load;
$('watchlist').onchange=()=>choose($('watchlist').value);$('filter').oninput=lists;$('favourites').onchange=lists;$('refresh').onclick=load;
for(const action of ['remove','favourite','up','down'])$(action).onclick=()=>update(action);
$('recent').onchange=()=>choose($('recent').value);/* chart tools */
async function search(){searchController?.abort();searchController=new AbortController();const request=++searchSequence;$('errors').textContent='';try{const data=await api('/chart/search?q='+encodeURIComponent($('universal').value),null,searchController.signal);if(request!==searchSequence)return;$('results').replaceChildren();for(const row of data.results){const b=document.createElement('button');b.textContent=label(row);b.onclick=()=>{const owned=state.instruments.find(r=>r.id===row.id);choose(row.id,owned?null:row);$('results').replaceChildren();};$('results').append(b);}if(!data.results.length)$('results').textContent='No verified match. '+(data.reason||'No substitute selected.');}catch(e){error(e);}}
$('search').onclick=search;$('universal').onkeydown=e=>{if(e.key==='Enter')search();};$('add').onclick=async()=>{if(!unsaved)return;try{const id=unsaved.id;await api('/chart/update',{action:'add',value:JSON.stringify({id})});state=await api('/chart/state');unsaved=null;lists();choose(id);}catch(e){error(e);}};
api('/chart/state').then(data=>{state=data;for(const key of ['wheel','hull','harmonics'])$('script-'+key).checked=state.settings.scripts?.[key]===true;$('frame').value=state.settings.timeframe;$('indicators').checked=state.settings.indicators!==false;lists();const nifty=state.instruments.find(r=>r.market_category==='Index'&&r.exchange==='NSE'&&['NIFTY','NIFTY 50'].includes(r.display_symbol));const id=nifty?.id||(state.instruments.some(r=>r.id===state.settings.selected)?state.settings.selected:state.instruments.find(r=>r.market_category===state.settings.category)?.id);choose(id);}).catch(error);
})();</script>'''


def trading_panel():
    """Isolated read-only workspace. No profile, order controls or credentials."""
    tools=Path(__file__).with_name('chart_tools.js').read_text(encoding='utf8')
    panel=Path(__file__).with_name('banknifty').joinpath('panel.js').read_text(encoding='utf8')
    return ('<!doctype html><html><head><meta charset="utf-8">'+CHART_STYLE+
            '<style>.info,#intelligence .toolbar,#frame option[value="30minute"]{display:none}'
            '#canvas{height:350px}#workspace{border:0}body{overflow:hidden}</style></head><body>'+
            WORKSPACE+LIBRARY+'<script>(()=>{'+panel.replace('/* shared tools */',tools)
            .replace('/* shared plot */',PLOT)+'})();</script></body></html>')

