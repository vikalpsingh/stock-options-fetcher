const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('banknifty/session_refresh.js','utf8');
const bank=fs.readFileSync('banknifty/bank_refresh.js','utf8');
const hc=fs.readFileSync('banknifty/hcredit.html','utf8');
let now=0;
const nodes={}, clicks=[];
function el(id){
 return nodes[id]??={
  hidden:id!=='bankTrading',
  set innerHTML(html){this.options=Array.from(html.matchAll(/value="(\d+)"/g),m=>({value:m[1]}))},
  addEventListener(event,fn){this[event]=fn},
  choose(value){this.value=String(value);this.change({stopPropagation(){}})},
  click(){clicks.push(id)}
 };
}
const ctx={el,$:el, Date:{now:()=>now},document:{hidden:false,querySelector:()=>false},
 setInterval:fn=>ctx.tick=fn, preferencesReady:true,pendingLoads:new Map(),refreshChecks(){},
 rows:[],alarm:null,scanDue:0,next:0};
const withWindows=source.replace('/* session windows */[]','[[1000,4000000]]');
vm.runInNewContext(withWindows+bank,ctx);
const select=el('pageRefresh');
assert.deepEqual(select.options.map(o=>o.value),['0','30','60','300','600']);
assert.equal(select.value,'0');
now=1000;ctx.tick();assert.equal(select.value,'60');
now+=59999;ctx.tick();assert.equal(clicks.length,0);
now++;ctx.tick();assert.deepEqual(clicks,['refresh']);
for(const interval of [30,300,600,60]){
 select.choose(interval);
 now+=interval*1000-1;ctx.tick();assert.equal(clicks.length,1);
 now++;ctx.tick();assert.equal(clicks.pop(),'refresh');assert.equal(clicks.length,1);
}
select.choose(0);now+=650000;ctx.tick();assert.equal(clicks.length,1);
select.choose(30);ctx.document.hidden=true;now+=30000;ctx.tick();assert.equal(clicks.length,1);
ctx.document.hidden=false;ctx.document.querySelector=()=>true;ctx.tick();assert.equal(clicks.length,1);
ctx.document.querySelector=()=>false;el('bankPnl').hidden=false;ctx.tick();assert.equal(clicks.pop(),'bankCheck');
now=4000000;ctx.tick();assert.equal(select.value,'0');assert.equal(clicks.length,1);
now=2000;
vm.runInNewContext(hc.slice(hc.indexOf('const updateRefresh=sessionRefresh'),hc.indexOf('document.onvisibilitychange=')),ctx);
assert.equal(ctx.scanDue,62000);
el('gap_refresh').choose(600);assert.equal(el('interval').value,'600');assert.equal(ctx.scanDue,602000);
el('interval').choose(0);assert.equal(el('gap_refresh').value,'0');assert.equal(ctx.next,Infinity);assert.equal(ctx.scanDue,Infinity);
ctx.rows=[{state:'OPEN',protection:{enabled:true}}];
el('interval').choose(300);assert.equal(ctx.next,62000);
now=4000000;vm.runInNewContext('updateRefresh()',ctx);
assert.equal(ctx.scanDue,Infinity);assert.equal(ctx.next,4060000);
