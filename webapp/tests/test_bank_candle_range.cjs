const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const read=name=>fs.readFileSync('banknifty/'+name,'utf8');
const bounds=read('candle_range.js');
const hc=read('hcredit.html'),panel=read('panel.js');
const bars=[
 {time:1,open:100,low:90,high:110,close:105},
 {time:2,open:105,low:104,high:107,close:106},
 {time:3,open:106,low:100,high:109,close:107}
];
const elements={};
const $=id=>elements[id]??={selectedOptions:[{text:'5m'}],replaceChildren(){},insertAdjacentHTML(){},setAttribute(){}};
const data={bars,spot:105,future_fly:{},frames:{},balance:{atm:105}};
const ctx={data,$,expanded:()=>false,curve(){},n:String,rs:String,esc:String,chosen:7};
vm.runInNewContext(bounds+hc.slice(hc.indexOf('const emaColors='),hc.indexOf('const expanded='))+hc.slice(hc.indexOf('function chart(c)'),hc.indexOf('function legs(c)')),ctx);
assert.equal(ctx.candleRange([]),null);
const flat=ctx.candleRange([{low:100,high:100}]);
assert(flat.lo<100&&flat.hi>100);
$('range').value='1d';
$('ov4').checked=true;
const candidate={conservative:{lower:70,upper:150,net:100,risk:300},
 legs:[10,80,200,120].map((strike,i)=>({strike,option_type:i<2?'PE':'CE',transaction_type:i%2?'SELL':'BUY'}))};
ctx.chart(candidate);
const first=$('chart').innerHTML;
assert.match(first,/HIGH 110.00/);
assert.match(first,/LOW 90.00/);
assert.match(first,/↑ BUY CE 200/);
assert.match(first,/↓ BUY PE 10/);
assert.doesNotMatch(first,/NaN|Infinity/);
assert.equal((first.match(/class="candle"/g)||[]).length,3);
$('fitLevels').checked=true;
ctx.chart(candidate);
assert.doesNotMatch($('chart').innerHTML,/↑|↓/);
$('fitLevels').checked=false;
data.bars=bars.slice(1);
ctx.chart(candidate);
assert.match($('chart').innerHTML,/HIGH 109.00/);
assert.match($('chart').innerHTML,/LOW 100.00/);
let onChange;
const guides=new Set();
ctx.chart={timeScale:()=>({subscribeVisibleTimeRangeChange:fn=>onChange=fn,getVisibleRange:()=>({from:1,to:3})})};
ctx.requestAnimationFrame=fn=>fn();
ctx.candles={createPriceLine:l=>{guides.add(l);return l},removePriceLine:l=>guides.delete(l)};
vm.runInNewContext(panel.slice(panel.indexOf('function trackExtremes'),panel.indexOf('function drawBasketLines')),ctx);
ctx.trackExtremes(bars);
assert.deepEqual([...guides].map(l=>l.price),[110,90]);
onChange({from:2,to:3});
assert.deepEqual([...guides].map(l=>l.price),[109,100]);
onChange({from:2,to:2});
assert.deepEqual([...guides].map(l=>l.price),[107,104]);
onChange(null);
assert.equal(guides.size,0);
