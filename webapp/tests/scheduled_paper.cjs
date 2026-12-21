const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const [base,route,out]=process.argv.slice(2);
assert.equal(new URL(base).hostname,'127.0.0.1');
(async()=>{
 const browser=await chromium.launch(process.platform==='win32'?{channel:'chrome'}:{});
 const page=await browser.newPage({viewport:{width:1450,height:1050}});
 page.setDefaultTimeout(18000);
 const file=name=>path.join(out,route+'-'+name+'.png');
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 page.on('pageerror',e=>console.error(e.message));
 page.on('response',async r=>{
  if(r.request().method()==='POST'&&r.ok()){
   const data=await r.json().catch(()=>null);
   if(data?.error)console.error(r.url(),data.error);
  }
 });
 try{
  await page.goto(base+'/'+route);
  assert.equal(await page.inputValue('#mode'),'PAPER');
  if(route==='nifty-plus')await page.check('#checkMail');
  else await page.click('#stopChecks');
  await page.click('#startChecks');
  await page.locator('#checkStatus').filter({hasText:'Screen + email'}).waitFor();
  const result=await page.evaluate(async()=> (await fetch('/tick',{method:'POST'})).json());
  console.log(route,result);
  assert.deepEqual(result,{state:'Email sent',count:1});
  await page.goto(base+'/inbox');
  const mail=await page.innerText('pre');
  await page.locator('article').screenshot({path:file('email')});
  await page.goto(base+'/'+route);
  await page.locator('#opportunity button').waitFor();
  await page.waitForFunction(()=>preferencesReady&&market);
  await page.click('section[aria-label="Scheduled basket checks"] summary');
  const panel=page.locator('section[aria-label="Scheduled basket checks"]');
  await panel.screenshot({path:file('checks')});
  const scan=page.waitForResponse(r=>r.url()===base+'/'+route+'/scan'&&r.request().postData().includes('scheduled_id'));
  await page.click('#opportunity button');
  const data=await (await scan).json();
  assert(data.best,data.error);
  await page.click('#placeBasket');
  await page.locator('#ticket[open] #terms table').waitFor();
  const symbols=await page.locator('#terms tbody td:nth-child(2)').allTextContents();
  assert.equal(symbols.length,route==='banknifty'?4:2);
  const contracts=await page.locator('#terms tbody tr').evaluateAll(rows=>rows.map(row=>
   [...row.cells].map(cell=>cell.innerText)));
  const screen=await panel.innerText();
  for(const [side,symbol,qty,,limit] of contracts){
   const leg=side+' '+qty+' '+symbol+' @ '+limit;
   assert(mail.includes(leg+'.00')&&screen.includes(leg),leg);
  }
  await page.check('#ack');
  assert(await page.isDisabled('#confirm'));
  await page.locator('#ticket').screenshot({path:file('review')});
  const enter=page.waitForResponse(r=>r.url()===base+'/'+route+'/enter');
  await page.click('#confirm');
  const response=await enter;
  const body=JSON.parse(new URLSearchParams(response.request().postData()).get('payload'));
  assert.equal(body.mode,'PAPER');assert(body.ack);
  const placed=await response.json();
  assert.equal(placed.state,'OPEN',placed.error);
  await page.locator('#orderStatus h3').filter({hasText:'PAPER · OPEN'}).waitFor();
  const fills=await page.locator('#orderStatus tbody tr').allInnerTexts();
  console.log(fills);
  assert.equal(fills.length,symbols.length);
  assert.deepEqual(fills.map(line=>line.split('\t').slice(0,6)),
   contracts.map(([side,symbol,qty,,limit])=>[side,symbol,qty+'/'+qty,limit,limit,'COMPLETE']));
  await page.locator('#ticket').screenshot({path:file('open')});
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
