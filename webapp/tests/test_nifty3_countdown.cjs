const {chromium}=require('playwright'),assert=require('node:assert/strict');
(async()=>{
 const html=require('fs').readFileSync(0,'utf8');
 const browser=await chromium.launch(process.platform==='win32'?{channel:'chrome'}:{});
 try{
 const p=await browser.newPage();p.setDefaultTimeout(5000);
 const calls=[],errors=[];
 const config={execution_mode:'LIVE',strategy:'IRON_CONDOR',lots:1};
 const preview={preview_id:'demo',config,legs:[{side:'BUY',symbol:'NIFTY-DEMO',quantity:65,limit:25.15,ltp:25.05}],reasons:['Regime unconfirmed'],strategy_override_reasons:['Regime unconfirmed'],capital_check:{allowed:true},maximum_loss:8000};
 p.on('pageerror',e=>errors.push(e.message));
 await p.route('**/*',route=>{
  const url=new URL(route.request().url()),action=url.pathname.split('/').pop();
  if(url.origin!=='http://mock.local')return route.abort();
  if(action==='nifty3')return route.fulfill({contentType:'text/html',body:html});
  calls.push(action);
  if(action==='review-start'&&preview.conflict)return route.fulfill({json:{started:false,conflict:preview.conflict}});
  const now=Date.now(),expires_at=new Date(now+30000).toISOString();
  const response={state:{config,csrf:'demo',active:[{execution_id:'oldbasket'}]},expiries:{expiries:[]},preview:{...preview,expires_at},
   'review-start':{started:true,expires_at},'review-prices':{...preview,expires_at,prices_refreshed_at:new Date(now).toISOString(),submit_until:new Date(now+30000).toISOString()},
   'stop-and-clean':{stopped:1,cleared:1,active:[]},
   'execution-stop':{stopped:true,note:'Entry stopped.'},
   'close-status':{state:'RECONCILIATION_REQUIRED',legs:[],orders:[],ready:false},
   'execution-status':{state:'HEDGE_PENDING',note:'Mock submitted',legs:[]},
   place:{execution_id:'mocknew',status:'Mock submitted'}};
  return route.fulfill({json:response[action]||{error:'Unexpected request'}});
 });
 await p.goto('http://mock.local/nifty3');
 await p.click('#preview');
 await p.click('#place-basket');
 await p.check('#order-ack');
 await p.check('#strategy-override');
 assert(await p.isChecked('#order-ack'));
 assert.equal(calls.filter(k=>k==='preview').length,1);
 assert((await p.innerText('#order-legs')).includes('25.15'));
 await p.click('#countdown');
 await p.click('#cancel-review');
 await p.waitForFunction(()=>!document.querySelector('#order-dialog').open);
 await p.click('#place-basket');
 assert(!await p.isChecked('#order-ack'));
 await p.check('#strategy-override');
 await p.check('#order-ack');
 await p.click('#countdown');
 await p.waitForTimeout(1000);
 assert(await p.isDisabled('#submit-basket'));
 await p.waitForSelector('#submit-basket:enabled',{timeout:14000});
 assert.equal(calls.filter(k=>k==='review-prices').length,1);
 assert(!calls.includes('place'));
 await p.click('#submit-basket');
 await p.locator('#order-status').filter({hasText:'Mock submitted'}).waitFor();
 assert.equal(calls.filter(k=>k==='place').length,1);
 await p.click('#stop-entry');
 await p.locator('#order-status').getByText('Entry stopped.',{exact:true}).waitFor();
 await p.click('#close-order');
 await p.locator('[data-exit="oldbasket"]').click();
 await p.click('#exit-stop');
 await p.locator('#exit-note').getByText('Entry stopped.',{exact:true}).waitFor();
 await p.click('#exit-back');
 await p.locator('[data-stop="oldbasket"]').evaluate(el=>{if(!el.disabled)throw Error('Stop control still active')});
 assert.equal(calls.filter(k=>k==='execution-stop').length,2);
 p.once('dialog',d=>d.accept());
 await p.locator('[data-clean="stop"]:visible').click();
 await p.getByText('No active baskets.',{exact:true}).waitFor();
 assert.equal(calls.filter(k=>k==='stop-and-clean').length,1);
 assert(!calls.includes('execution-continue'));
 preview.cmp_terms={max_loss:9000};
 preview.conflict={id:'6f2ee8c5demo',message:'Earlier attempt reserves all four contracts.'};
 await p.click('#preview');
 await p.click('#place-basket');
 await p.check('#order-ack');
 await p.check('#strategy-override');
 await p.click('#countdown');
 await p.getByText('Verify earlier basket 6f2ee8c5',{exact:true}).click();
 await p.locator('#exit-summary').filter({hasText:'6f2ee8c5demo'}).waitFor();
 assert.equal(calls.filter(k=>k==='place').length,1);
 await p.click('#exit-back');
 delete preview.conflict;
 await p.click('#preview');
 await p.click('#place-basket');
 await p.check('#order-ack');
 await p.check('#strategy-override');
 assert.match(await p.innerText('#countdown'),/Place LIVE at CMP/);
 await p.click('#countdown');
 await p.locator('#order-status').filter({hasText:'Mock submitted'}).waitFor({timeout:15000});
 assert.equal(calls.filter(k=>k==='review-prices').length,1);
 assert.equal(calls.filter(k=>k==='place').length,2);
 assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
