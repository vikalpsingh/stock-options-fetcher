const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const [base,route,out,flow]=process.argv.slice(2);
assert.equal(new URL(base).hostname,'127.0.0.1');
(async()=>{
 const browser=await chromium.launch(process.platform==='win32'?{channel:'chrome'}:{});
 const page=await browser.newPage({viewport:{width:1450,height:1050}});
 page.setDefaultTimeout(18000);
 const file=name=>path.join(out,route+(flow==='condor'?'-condor-':'-')+name+'.png');
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 page.on('pageerror',e=>console.error(e.message));
 page.on('response',async r=>{
  if(r.request().method()==='POST'&&r.ok()){
   const data=await r.json().catch(()=>null);
   if(data?.error)console.error(r.url(),data.error);
  }
 });
 try{
  const openChecks=async()=>{
   if(route==='nifty-plus')await page.click('#plusSettings > summary');
   if(route==='banknifty'){
    await page.click('#bankSettingsTab');
    await page.click('#automationSettings > summary');
   }
  };
  await page.goto(base+'/'+route);
  await openChecks();
  assert.equal(await page.inputValue('#mode'),'PAPER');
  let mail,panel,chosen;
  if(flow==='condor'){
   const cards=page.locator('#premiumChoices');
   await cards.waitFor();
   assert.equal(await cards.locator('article').count(),3,await cards.innerText());
   const first=cards.locator('article').first();
   chosen=await first.innerText();
   assert.match(chosen,/Best eligible/);
   assert.equal(await page.locator('#ticket[open]').count(),0);
   await cards.screenshot({path:file('choices')});
   await first.getByRole('button',{name:'Review four-leg PAPER order'}).click();
   await page.locator('#ticket[open]').waitFor();
  }else{
  if(route==='nifty-plus')await page.check('#checkMail');
  else await page.click('#stopChecks');
  await page.click('#startChecks');
  await page.locator('#checkStatus').filter({hasText:'Screen + email'}).waitFor();
  const result=await page.evaluate(async()=> (await fetch('/tick',{method:'POST'})).json());
  console.log(route,result);
  assert.deepEqual(result,{state:'Email sent',count:1});
  await page.goto(base+'/inbox');
  mail=await page.innerText('pre');
  await page.locator('article').screenshot({path:file('email')});
  await page.goto(base+'/'+route);
  await openChecks();
  await page.locator('#opportunity button').waitFor();
  await page.waitForFunction(()=>preferencesReady&&market);
  await page.click('section[aria-label="Scheduled basket checks"] summary');
  panel=page.locator('section[aria-label="Scheduled basket checks"]');
  await panel.screenshot({path:file('checks')});
  const scan=page.waitForResponse(r=>r.url()===base+'/'+route+'/scan'&&r.request().postData().includes('scheduled_id'));
  await page.click('#opportunity button');
  const data=await (await scan).json();
  assert(data.best,data.error);
  if(route==='banknifty')await page.locator('#bestBasket .bankEntryChecks').filter({hasText:'24 / 21'}).waitFor({state:'attached'});
  if(route==='banknifty'){
   await page.reload();
   await openChecks();
   const blocked=page.locator('#premiumChoices article').filter({hasText:'48400PE'}).first();
   await blocked.filter({hasText:'OTM below configured'}).waitFor();
   assert(await page.isDisabled('#autoEntry'));
   assert(!await page.isChecked('#autoEntry'));
   assert.equal(await page.inputValue('#dailyAutoLimit'),'1');
   await page.selectOption('#dailyAutoLimit','0');
   await page.check('#pauseManual');
   await page.locator('#entryStatus').filter({hasText:'entries paused'}).waitFor();
   await page.reload();
   await openChecks();
   await page.locator('#entryStatus').filter({hasText:'entries paused'}).waitFor();
   assert.equal(await page.inputValue('#dailyAutoLimit'),'0');
   await page.uncheck('#pauseManual');
   await page.locator('#entryStatus').filter({hasText:'Manual review required'}).waitFor();
   await page.locator('#premiumChoices').screenshot({path:file('premium')});
   await blocked.locator('button').click();
   await page.locator('#bestBasket .bankEntryChecks').filter({hasText:'minimum OTM'}).waitFor({state:'attached'});
   assert(await page.isDisabled('#placeBasket'));
   assert(await page.isDisabled('#review'));
   assert.equal(await page.inputValue('#otm'),'4');
   await page.click('#comparePremiumAgain');
   await page.locator('#premiumChoices article').first().waitFor();
   await page.check('#serialEntry');
   await page.locator('#premiumChoices .sequence').filter({hasText:'Optimized fill order'}).first().waitFor();
   await page.locator('#premiumChoices article').filter({hasText:'47800PE'}).filter({hasNotText:'48400PE'}).first().locator('button').click();
   await page.locator('#basketHeading').filter({hasText:'Selected premium alternative'}).waitFor();
   assert.equal(await page.inputValue('#otm'),'4');
   assert.equal(await page.inputValue('#mode'),'PAPER');
  }
  if(!await page.locator('#ticket[open]').count())await page.click('#placeBasket');
  }
  await page.locator('#ticket[open] #terms table').waitFor();
  if(route==='banknifty'){
   const gates=await page.innerText('#terms .bankEntryChecks');
   assert(gates.includes('24 / 21')&&gates.includes('38 / 20–45')&&gates.includes('Optimized fill order'),gates);
   assert.equal(await page.locator('#terms .sequence li').count(),4);
  }
  const symbols=await page.locator('#terms table').first().locator('tbody td:nth-child(2)').allTextContents();
  assert.equal(symbols.length,route==='banknifty'||chosen?4:2);
  const contracts=await page.locator('#terms table').first().locator('tbody tr').evaluateAll(rows=>rows.map(row=>
   [...row.cells].map(cell=>cell.innerText)));
  const screen=chosen||await panel.innerText();
  for(const [side,symbol,qty,,limit] of contracts){
   const leg=side+' '+qty+' '+symbol+' @ '+limit;
   if(route==='banknifty')assert(screen.includes(leg),leg);
   else assert((chosen||mail.includes(leg+'.00'))&&screen.includes(leg),leg);
  }
  await page.check('#ack');
  assert(await page.isDisabled('#confirm'));
  await page.locator('#ticket').screenshot({path:file('review')});
  const enter=page.waitForResponse(r=>r.url()===base+'/'+route+'/enter');
  await page.click(await page.locator('#startQuick').count()?'#startQuick':'#confirm');
  const response=await enter;
  const body=JSON.parse(new URLSearchParams(response.request().postData()).get('payload'));
  assert.equal(body.mode,'PAPER');assert(body.ack);
  const placed=await response.json();
  assert.equal(placed.state,'OPEN',placed.error);
  await page.locator('#orderStatus h3').filter({hasText:'PAPER · OPEN'}).waitFor();
  const fills=await page.locator('#orderStatus tbody tr').allInnerTexts();
  console.log(fills);
  assert.equal(fills.length,symbols.length);
  assert.deepEqual(fills.map(line=>line.split('\t').slice(0,6)).sort(),
   contracts.map(([side,symbol,qty,,limit])=>[side,symbol,qty+'/'+qty,limit,limit,'COMPLETE']).sort());
  await page.locator('#ticket').screenshot({path:file('open')});
  if(route==='banknifty'){
   await page.click('#cancel');
   assert.equal(await page.innerText('h1'),'BANKNIFTY');
   assert(await page.isHidden('#bankPnl'));
   await page.click('#bankPnlTab');
   assert(await page.isHidden('#bankTrading'));
   assert(await page.isDisabled('#reviewExpiry'));
   await page.locator('#bankMood').filter({hasText:'Neutral'}).waitFor();
   await page.locator('#bankInventory').filter({hasText:'open positions'}).waitFor();
   // An older holdings service returns raw legs without a server payoff or spot.
   const legacy=route=>route.fulfill({json:{asof:'2026-12-18T11:00:00+05:30',rows:
    [[49000,30,100,'PE'],[50000,-60,250,'PE'],[53000,30,100,'CE']].map(([strike,qty,average,kind])=>
     ({symbol:'BANKNIFTY'+strike+kind,expiry:'2027-01-25',product:'NRML',strike,qty,average,kind,realised:0}))}});
   await page.route('**/banknifty/holdings',legacy);
   await page.click('#refreshHoldings');
   const curve=page.locator('#bankInventory .bnCurve');
   await curve.filter({hasText:'49,850'}).waitFor();
   assert.match(await curve.innerText(),/Follow the market without bias/);
   const labels=await curve.locator('.pf-strike').evaluateAll(nodes=>nodes.map(n=>n.getBoundingClientRect()));
   assert.equal(labels.length,3);
   assert(labels.every((r,i)=>r.y===labels[0].y&&(!i||labels[i-1].right<r.x)));
   assert.match(await curve.locator('svg').textContent(),/B PE.*S PE.*B CE/);
   assert.match(await curve.innerText(),/Unbounded/);
   await curve.locator('svg').hover();
   assert.equal(await curve.locator('.projection').filter({hasText:'₹'}).count(),3);
   await page.unroute('**/banknifty/holdings',legacy);
   await page.click('#refreshHoldings');
   await page.locator('#bankInventory').filter({hasText:'0 open positions'}).waitFor();
   await page.click('#bankWatch');
   await page.click('#bankWatch');
   await page.locator('#bankPair option').filter({hasText:'PE pair'}).waitFor({state:'attached'});
   await page.selectOption('#bankPair',await page.locator('#bankPair option').filter({hasText:'PE pair'}).getAttribute('value'));
   assert.match(await page.innerText('#pairSummary'),/BUY .*PE .*\nSELL .*PE /);
   await page.locator('#bankStatus').screenshot({path:file('direction')});
   await page.locator('#bankManagement').screenshot({path:file('management')});
   await page.locator('#bankIntraday').screenshot({path:file('intraday')});
   page.once('dialog',d=>d.accept());
   const closing=page.waitForResponse(r=>r.url()===base+'/'+route+'/close');
   await page.click('#bankClose');
   const closed=await (await closing).json();
   assert.deepEqual(closed.active[0].wings,['CE']);
  }else if(chosen){
   await page.click('#cancel');
   await page.getByRole('tab',{name:'POSITIONS'}).click();
   await page.locator('#active [data-plot-basket]').click();
   assert(await page.isChecked('#layerActive'));
   assert(!await page.isChecked('#layerSelected'));
   await page.getByRole('tab',{name:'POSITIONS'}).click();
   const close=page.locator('#active button.exit[data-close]');
   const id=await close.getAttribute('data-close');
   page.once('dialog',d=>d.accept());
   const closing=page.waitForResponse(r=>r.url()===base+'/'+route+'/close');
   await close.click();
   const reply=await closing;
   const payload=JSON.parse(new URLSearchParams(reply.request().postData()).get('payload'));
   assert.equal(payload.id,id);assert.equal(payload.mode,'PAPER');
   assert.equal(payload.ack,true);
   assert(reply.ok(),await reply.text());
   await page.getByRole('tab',{name:'HISTORY'}).click();
   await page.locator('#journal tbody tr').first().waitFor();
   await page.locator('#journal').screenshot({path:file('closed')});
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
