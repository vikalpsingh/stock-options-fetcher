const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const script = fs.readFileSync('banknifty/hcredit.html','utf8').replace('@LOSS_MAX@','50000').split('<script>')[1].split('</script>')[0];
new Function(script);
const elements = {};
const $ = key => elements[key] ||= {};
const storage = new Map();
let mode = 'PAPER', scans = 0;
const ctx = { $, n:String, mode:()=>mode, localStorage:{
  getItem:k=>storage.get(k)??null, setItem:(k,v)=>storage.set(k,v)
}, run:fn=>fn(), scan:()=>scans++, showRisk:()=>{}, pageIssues:()=>[] };
vm.runInNewContext(script.slice(script.indexOf('const fields='),script.indexOf("$('cfg').innerHTML"))+
  script.slice(script.indexOf('const limitKeys='),script.indexOf("$('cfg').oninput=")),ctx);
$('account').textContent='mock-one';
ctx.restoreLimits();
const values=()=>['stage','pe','ce'].map(k=>+$(k).value);
assert.deepEqual(values(),[50000,15000,15000]);
$('credit').value='8100';
$('allocation').value='42';
$('ratio').value='1.2';
$('loss').value='42000';
$('stage').value='9000';
$('pe').value='8200';
$('ce').value='7500';
$('saveLimits').onclick();
assert.equal(scans,1);
mode='LIVE';
ctx.restoreLimits();
assert.deepEqual(values(),[50000,15000,15000]);
mode='PAPER';
$('account').textContent='mock-two';
ctx.restoreLimits();
assert.deepEqual(values(),[50000,15000,15000]);
$('account').textContent='mock-one';
ctx.restoreLimits();
assert.deepEqual(values(),[9000,8200,7500]);
assert.equal($('loss').value,42000);
assert.deepEqual(['credit','allocation','ratio'].map(k=>+$(k).value),[8100,42,1.2]);
$('allocation').value='51';
$('saveLimits').onclick();
assert.equal(scans,1);
ctx.restoreLimits();
$('stage').value='50001';
$('saveLimits').onclick();
assert.equal(scans,1);
ctx.restoreLimits();
assert.deepEqual(values(),[9000,8200,7500]);
for(const key of ['stage','pe','ce'])$(key).value='50000';
$('loss').value='50000';
$('saveLimits').onclick();
assert.equal(scans,2);
ctx.restoreLimits();
assert.deepEqual(values(),[50000,50000,50000]);
for(const key of ['pe','ce']){
 $(key).value='50001';
 $('saveLimits').onclick();
 assert.equal(scans,2);
 ctx.restoreLimits();
 assert.deepEqual(values(),[50000,50000,50000]);
}
ctx.localStorage.setItem=()=>{throw Error()};
$('saveLimits').onclick();
assert.match($('limitStatus').textContent,/Save failed/);
assert.equal(scans,2);
vm.runInNewContext(script.slice(script.indexOf('function pageIssues()'),script.indexOf('function showRisk('))+
  'function settings(){return Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,k==="loss"?+$(k).value:v[1]]))}',ctx);
for(const loss of [10001,42000,50000]){
 $('loss').value=String(loss);
 assert.equal(ctx.pageIssues().length,0);
}
for(const loss of [0,50001]){
 $('loss').value=String(loss);
 assert(ctx.pageIssues().some(i=>i.fields.includes('loss')&&i.reason.includes('50000')));
}
