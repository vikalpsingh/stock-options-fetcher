const {chromium}=require('playwright'), assert=require('node:assert/strict');
(async()=>{
 const fixture=JSON.parse(require('fs').readFileSync(process.argv[2],'utf8'));
 const browser=await chromium.launch(process.platform==='win32'?{channel:'chrome'}:{});
 try{
  let errors=[],actions=[],approval="blocked",risk={revision:0,values:{},plus_revision:3,account_limits:{per_lot:10000,basket:25000},portfolio:60000};
  const page=await browser.newPage();
  page.setDefaultTimeout(6000);
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.origin!=='http://fixture.local')return route.abort();
   if(req.method()==='GET')return route.fulfill({contentType:'text/html',body:fixture.page});
   const action=url.pathname.split('/').pop(),body=JSON.parse(new URLSearchParams(req.postData()).get('payload'));
   actions.push(action);
   if(action==='risk-settings'){
    if(body.save){
      assert.equal(body.plus_revision,3);
      assert.equal(body.confirm_shared,true);
      risk={revision:risk.revision+1,values:body.values,account_limits:body.shared_limits,plus_revision:4,portfolio:body.portfolio};
    }
    return route.fulfill({json:risk})
   }
   if(action==='activation'){
    assert.equal(body.mode,'LIVE');
    const ok=approval==='ready';
    return route.fulfill({json:approval==='offline'?{error:'Kite unavailable'}:{
     account:body.account,ready:ok,asof:'2026-12-29T11:00:00+05:30',
     checks:[{label:'NIFTY+ SETUP TEST',ok,fix:'Uncheck test and save'}]}});
   }
   if(body.mode==='LIVE')assert(['monitor','history','scan'].includes(action));
   const answers={scan:fixture.report,monitor:{active:[]},history:{trades:[]},test:{test:true},
    review:{selected:fixture.report.rows[0],id:'fixture'},countdown:{},'cancel-countdown':{}};
   return route.fulfill({json:answers[action]||{error:'Unexpected request'}})
  });
  await page.goto('http://fixture.local/nifty-hcredit');
  await page.waitForSelector('#cards button');
  assert.equal(await page.locator('#cards article').count(),4);
  assert(await page.isDisabled('#review'));
  assert.equal(await page.locator('#method option[value="Safe"]').textContent(),'SAFE iron condor');
  assert.match(await page.locator('#cards').innerText(),/SELL 3% OTM · BUY 4% OTM/);
  await page.selectOption('#method','Safe');
  await page.waitForSelector('#cards button:enabled');
  assert(await page.isDisabled('#width'));
  assert(await page.isDisabled('#offset'));
  const safeCard=page.locator('#cards article').filter({hasText:'SAFE iron condor'}).first();
  await safeCard.locator('button').click();
  assert.equal(await page.locator('#details h3').first().textContent(),'SAFE iron condor');
  assert.equal(await page.textContent('#pay [data-axis=cmp] text'),'NIFTY CMP 25,301');
  assert.equal(await page.locator('#pay [data-axis=strike]').count(),4);
  assert.deepEqual(await page.evaluate(()=>Array.from(document.querySelectorAll('#pay [data-axis=strike] text'),e=>e.textContent)),
    ['BUY PE 24,250','SELL PE 24,500','SELL CE 26,100','BUY CE 26,350']);
  await page.selectOption('#method','AUTO');
  await page.waitForSelector('#width:enabled');
  await page.locator('#cards button').first().click();
  await page.evaluate(()=>{
    const r=structuredClone(chosen);
    r.stage_loss=21816.75;r.configured_stage_cap=15000;r.policy.nhc.stage=15000;
    r.blocks=['Trend conflict or insufficient confirmation','Quote freshness'];
    showChecks(r);
  });
  assert.match(await page.innerText('#entryGuidance'),/6,816[.]75/);
  assert.match(await page.innerText('#entryGuidance'),/SIDEWAYS/);
  assert.match(await page.innerText('#entryGuidance'),/Review requests new Kite prices/);
  await page.getByText('Review stage limit',{exact:true}).click();
  assert.equal(await page.evaluate(()=>document.activeElement.id),'stage');
  assert.equal(await page.inputValue('#plusLot'),'10000');
  await page.fill('#portfolioLimit','45000');
  assert(await page.isDisabled('#review'));
  await page.fill('#plusLot','16000');
  page.once('dialog',d=>d.accept());
  await page.fill('#stage','14000');
  assert(await page.isDisabled('#review'));
  await page.click('#saveRisk');
  await page.waitForSelector('#cards .chosen');
  assert.equal(risk.values.stage,14000);
  await page.click('#test');
  await page.waitForSelector('#log:not(:empty)');
  await page.reload();
  await page.waitForSelector('#cards .chosen');
  assert.equal(await page.inputValue('#stage'),'14000');
  assert.equal(await page.inputValue('#portfolioLimit'),'45000');
  assert.equal(await page.inputValue('#plusLot'),'16000');
  await page.click('#review');await page.click('#start');
  await page.waitForTimeout(300);await page.click('#cancel');
  await page.waitForTimeout(400);
  assert(actions.includes('cancel-countdown')&&!actions.includes('enter'));
  page.on('dialog',d=>d.accept());
  await page.selectOption('#mode','LIVE');
  await page.waitForSelector('#approvals.fail');
  assert.match(await page.innerText('#approvalList'),/Uncheck test and save/);
  await page.locator('#cards button').first().click();
  assert(await page.isDisabled('#review'));
  approval='ready';await page.click('#recheck');
  await page.waitForSelector('#approvals.pass');
  assert.match(await page.innerText('#modeNote'),/LIVE READY/);
  assert(await page.isEnabled('#review'));
  approval='offline';await page.click('#recheck');
  await page.waitForSelector('#approvals.fail');
  assert.match(await page.innerText('#modeNote'),/UNAVAILABLE/);
  assert(await page.isDisabled('#review'));
  await page.selectOption('#mode','PAPER');
  await page.waitForSelector('#approvals',{state:'hidden'});
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
