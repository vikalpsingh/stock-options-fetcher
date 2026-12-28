// Local fixture only. All requests, including the page itself, are intercepted.
const {chromium}=require('playwright'), assert=require('node:assert/strict'), fs=require('node:fs');
(async()=>{
 const fixture=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
 const browser=await chromium.launch(process.platform==='win32'?{channel:'chrome'}:{});
 try{
  const page=await browser.newPage({viewport:{width:1520,height:1030}});
  const errors=[],unexpected=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.origin!=='http://fixture.local')return route.abort();
   if(url.pathname==='/bnf-hcredit')return route.fulfill({contentType:'text/html',body:fixture.html});
   const action=url.pathname.split('/').pop();
   const body=JSON.parse(new URLSearchParams(req.postData()||'').get('payload')||'{}');
   if(action==='scan')return route.fulfill({json:body.expectancy?{expectancy:fixture.report}:fixture.scan});
   if(action==='monitor')return route.fulfill({json:{active:[]}});
   if(action==='history')return route.fulfill({json:{trades:[]}});
   unexpected.push(action);return route.abort()
  });
  await page.goto('http://fixture.local/bnf-hcredit');
  await page.selectOption('#eventRisk','CLEAR');
  await page.selectOption('#ex_entry','11:00');
  await page.click('#expectancy > details:first-of-type > summary');
  await page.fill('#ex_max_dte','45');
  await page.click('#exSave');
  await page.click('#expectancy > details:first-of-type > summary');
  await page.click('#exRun');
  await page.waitForSelector('#exTable tbody tr');
  assert.equal(await page.locator('#exTable tbody tr').count(),5);
  assert.equal(await page.locator('#exCharts figure').count(),8);
  assert.equal(await page.locator('#exTable .pick').count(),1);
  assert(await page.isEnabled('#exReview'));
  if(process.env.HC_EX_CAPTURE){
   await page.evaluate(()=>{
    document.querySelector('header').style.position='static';
    const banner=document.createElement('div');
    banner.textContent='SIMULATED DATA  /  PAPER TEST     ·     Synthetic option chain and historical outcomes';
    banner.style='background:#154456;color:white;border-radius:6px;padding:9px 14px;font-weight:600;letter-spacing:.4px';
    document.querySelector('#expectancy').prepend(banner)
   });
   await page.locator('#expectancy').screenshot({path:process.env.HC_EX_CAPTURE+'/comparison.png'});
  }
  await page.click('#exRisk');
  assert.equal(await page.locator('#exReport tbody tr').count(),47);
  if(process.env.HC_EX_CAPTURE){
   await page.evaluate(()=>{
    document.querySelector('#exReport').insertAdjacentHTML('afterbegin','<p>SIMULATED DATA · PAPER TEST · Illustrative values</p>');
    document.querySelector('#exReport .scroll').style.maxHeight='500px';
   });
   await page.locator('#exReport').screenshot({path:process.env.HC_EX_CAPTURE+'/risk.png'});
  }
  await page.click('#expectancy > details:first-of-type > summary');
  await page.fill('#ex_risk','1000');
  assert(await page.isDisabled('#exReview'));
  assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[])
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});

