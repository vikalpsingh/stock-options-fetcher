const {chromium}=require('playwright'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch(process.platform==='win32'?{channel:'chrome'}:{});
 try{
 const page=await browser.newPage({viewport:{width:1420,height:1040}});
 if(process.env.HC_TEST_TIME)await page.clock.install({time:new Date(process.env.HC_TEST_TIME)});
 const base='http://127.0.0.1:'+Number(process.argv[2]);
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 page.on('pageerror',e=>console.error(e.message));
 page.setDefaultTimeout(40000);
 await page.goto(base+'/bnf-hcredit');
 assert.equal(await page.inputValue('#mode'),'PAPER');
 await page.locator('#candidates table').waitFor({state:'attached'});
 assert.match(await page.innerText('#regStatus'),/NO_TRADE.*UNCERTAIN/);
 assert.equal(await page.locator('#flyCards .selected').count(),0);
 assert(await page.isDisabled('#place'));
 await page.selectOption('#eventRisk','MAJOR');
 await page.waitForFunction(()=>document.querySelector('#regStatus').textContent.includes('EVENT_RISK'));
 assert(await page.isDisabled('#place'));
 await page.selectOption('#eventRisk','CLEAR');
 await page.locator('#sellStrategy:enabled').waitFor();
 await page.click('#flyCards [data-fly="7"]');
 await page.waitForSelector('#flyCards .selected');
 assert.equal(await page.inputValue('#width'),'600');
 const refreshDefault='60';
 assert.equal(await page.inputValue('#gap_refresh'),refreshDefault);
 assert.match(await page.innerText('#gapPanel'),/Gap & Market Risk Intelligence/);
 assert.equal(await page.locator('#gapMetrics .metrics > div').count(),5);
 assert.equal(await page.locator('#gapFocus strong').count(),5);
 assert.match(await page.innerText('#ivxBanner'),/BANKNIFTY ATM IV.*2027-01-25.*TEST/s);
 assert.equal(await page.locator('#ivxRows tbody tr').count(),11);
 assert.match(await page.innerText('#flyCards [data-fly="7"] >> xpath=..'),/High-volatility setup/);
 assert.equal(await page.locator('#spotRanges > div').count(),3);
 assert.equal(await page.locator('#curve [data-axis="dma"]').count(),3);
 assert.equal(await page.locator('#chart [data-ema]').count(),4);
 assert.equal(new Set(await page.locator('#chart [data-ema]').evaluateAll(ls=>ls.map(l=>l.getAttribute('stroke')))).size,4);
 assert(await page.locator('#chart [data-time]').count()>1);
 await page.click('#expand');
 await page.locator('#expand[aria-pressed="true"]').waitFor();
 assert(await page.locator('#plot #fitLevels').isVisible());
 await page.check('#fitLevels');
 assert.equal(await page.locator('#chart [data-level="BUY"] path').count(),4);
 assert.equal(await page.locator('#chart [data-level="SELL"] path').count(),4);
 await page.uncheck('#fitLevels');
 await page.click('#expand');
 await page.locator('#expand[aria-pressed="false"]').waitFor();
 assert.equal(await page.inputValue('#range'),'1d');
 assert.equal(await page.inputValue('#frame'),'5minute');
 assert(await page.evaluate(()=>scanDue-Date.now()>40000&&scanDue-Date.now()<=60000));
 assert.deepEqual(await page.evaluate(()=>latestSession([{time:0},{time:67000},{time:68000}]).map(b=>b.time)),[67000,68000]);
 assert(await page.evaluate(()=>data.bars.length>0&&data.bars.at(-1)===data.frames['5minute'].week.at(-1)));
 const verifyCondor=async()=>{
   assert.equal(await page.locator('#chart .candle').count(),await page.evaluate(()=>data.bars.length));
   for(const [level,color] of [['BUY','#155ac0'],['SELL','#bd322b'],['BE','#7738a3']]){
     const tags=page.locator('#chart [data-level="'+level+'"] text');
     assert.equal(await tags.count(),2);
     assert.equal(await tags.first().getAttribute('fill'),color);
   }
   assert.match(await page.innerText('#basketLegend'),/Max profit zone at expiry.*49,700.*50,300/);
   assert.equal(await page.locator('#chart [data-zone="maximum"]').count(),1);
   assert(await page.evaluate(()=>[...document.querySelectorAll('#chart [data-level="BE"] text')].every(el=>[data.candidates[chosen].conservative.lower,data.candidates[chosen].conservative.upper].some(k=>el.textContent.includes(n(k))))));
 };
 await verifyCondor();
 await page.uncheck('#ov4');
 assert.equal(await page.locator('#chart [data-zone]').count(),0);
 await page.check('#ov4');
 const autoScan=page.waitForResponse(r=>r.url().endsWith('/scan'));
 await page.evaluate(()=>{window.previousBars=data.bars;scanDue=Date.now()-1});
 await autoScan;
 await page.locator('#sellStrategy:enabled').waitFor();
 assert.equal(await page.locator('#flyCards article').count(),4);
 assert.equal(await page.inputValue('#stop'),'30');
 assert(await page.locator('#curve polyline').first().isVisible());
 assert.equal(await page.inputValue('#range'),'1d');
 assert.equal(await page.inputValue('#frame'),'5minute');
 assert(await page.evaluate(()=>data.bars!==window.previousBars&&data.bars.at(-1)===data.frames['5minute'].week.at(-1)));
 await verifyCondor();
 assert.equal(await page.inputValue('#sellStrategy'),'7');
 assert.equal(await page.locator('#flyCards article').count(),4);
 assert.equal(await page.locator('#flyCards [aria-pressed=true]').getAttribute('data-fly'),'7');
 for(const card of await page.locator('#flyCards article').all()){
   assert.match(await card.innerText(),/SELL PE.*SELL CE.*Net credit.*Max profit.*Max loss.*Expiry POP.*Required margin/s);
 }
 assert.match(await page.innerText('#flyCards .selected'),/Expiry future.*50,000.*SELL PE.*49,700.*SELL CE.*50,300.*BUY PE.*49,100.*BUY CE.*50,900/s);
 assert.match(await page.innerText('#strategy'),/Futures Iron Condor.*300 .* 600/);
 assert.equal(await page.inputValue('#offset'),'300');
 await page.click('#riskSettings summary');
 assert.match(await page.innerText('#effectiveCaps'),/Effective limits.*net required.*stage.*PE.*CE.*allocated funds/);
 await page.fill('#allocation','51');
 assert.match(await page.innerText('#why_allocation'),/maximum 50/);
 assert(await page.isDisabled('#place'));
 await page.fill('#allocation','50');
 await page.fill('#credit','99999');
 await page.click('#applyRisk');
 await page.waitForSelector('#flyCards .selected.blocked');
 assert.match(await page.innerText('#flyCards .selected'),/Min net/);
 await page.click('#riskNotes [data-field="credit"]');
 assert.match(await page.innerText('#why_credit'),/Net .*below/);
 await page.fill('#credit','7000');
 await page.click('#applyRisk');
 await page.locator('#sellStrategy:enabled').waitFor();
 assert.doesNotMatch(await page.innerText('#riskNotes'),/99,999/);
 await page.click('#riskSettings summary');
 await page.click('#smart summary');
 await page.click('#optimize');
 await page.waitForFunction(()=>document.querySelectorAll('#smartResult table:first-of-type tbody tr').length>=16&&!document.querySelector('#sellStrategy').disabled);
 await page.click('#smart > summary');
 for(const [method,label] of [['5','SAFE iron condor'],['6','Strict Spot OTM Iron Condor'],['1','Premium equilibrium iron fly'],['hourly','Futures ATM iron fly'],['4','Futures ATM iron fly']]){
   if(['hourly','4'].includes(method))await page.selectOption('#sellStrategy',method);else await page.click('#flyCards [data-fly="'+method+'"]');
   await page.waitForFunction(label=>!document.querySelector('#sellStrategy').disabled&&document.querySelector('#strategy').innerText.includes(label),label);
   assert.equal(await page.inputValue('#sellStrategy'),method);
   const ticks=await page.locator('#curve [data-axis] text').evaluateAll(nodes=>nodes.map(el=>[el.textContent,el.getAttribute('fill'),el.getAttribute('y')]));
   assert(ticks.some(([label,color])=>label==='BANKNIFTY CMP 50,000'&&color==='#1d4ed8'));
   for(const side of ['BUY','SELL'])for(const kind of ['PE','CE']){
     assert(ticks.some(([label,color])=>label.startsWith(side+' '+kind+' ')&&color===(side==='BUY'?'#047857':'#b42318')));
   }
   if(method==='1')assert.equal(new Set(ticks.filter(([label])=>label.startsWith('SELL')).map(t=>t[2])).size,2);
   if(method==='5'){
     assert.equal(await page.textContent('#sellStrategy option[value="5"]'),label);
     for(const selector of ['#basketLegend','#orderStats','#candidates','#flyCards']){
       assert((await page.textContent(selector)).includes(label),selector);
     }
     assert.equal(await page.evaluate(()=>strategyName('Safe')),label);
     assert.equal(await page.evaluate(()=>strategyName('Equilibrium Iron Condor · 300 + 600')),'Equilibrium Iron Condor · 300 + 600');
     assert(await page.isDisabled('#offset')&&await page.isDisabled('#width'));
     assert.match(await page.innerText('#flyCards'),/SELL 3% OTM · BUY 4% OTM/);
     assert.equal(await page.locator('#widths').isVisible(),false);
   }
   if(method==='1'){
     assert.match(await page.innerText('#basketLegend'),/Max profit point at expiry.*50,000/);
     assert.equal(await page.locator('#chart [data-zone="peak"]').count(),1);
     assert.match(await page.locator('#chart [data-level="SELL"] text').textContent(),/SELL PE.*SELL CE/);
   }
   assert(await page.locator('#curve polyline').first().isVisible());
 }
 assert.match(await page.innerText('#signals'),/1h basket signal · Bullish/s);
 assert.match(await page.innerText('#readout'),/IST.*Close .*EMA 10 .*EMA 20 .*EMA 50 .*EMA 200/s);
 assert.equal(await page.innerText('#place'),'PLACE PAPER ORDER AT CMP');
 assert.match(await page.innerText('#orderStats'),/Max net profit[\s\S]*Max loss[\s\S]*Expiry POP/);
 assert(await page.isDisabled('#place'));
 await page.evaluate(()=>window.scrollTo(0,0));
 if(process.env.HC_SCREEN) await page.screenshot({path:process.argv[3].replace('.png','-default.png'),fullPage:true});
 assert.equal(await page.inputValue('#orderStrip #lots'),'1');
 assert.equal(await page.locator('#orderStrip label:has(#lots) + #place').count(),1);
 for(const lots of ['2','1']){
   await page.selectOption('#lots',lots);
   await page.waitForFunction(q=>document.querySelector('#orderStats').innerText.includes(q+' × 600')&&!document.querySelector('#lots').disabled,String(30*Number(lots)));
   assert.match(await page.innerText('#orderStats'),/25% net profit target/);
 }
 assert.equal(await page.inputValue('#interval'),refreshDefault);
 await page.selectOption('#mode','LIVE');

 await page.selectOption('#width','300');

 await page.click('#test');
 await page.getByText(/Simulation only · 4 fills/).waitFor();
 await page.click('#hide');
 await page.evaluate(()=>document.querySelector('#testReport').open=false);
 await page.evaluate(()=>window.scrollTo(0,0));
 if(process.env.HC_SCREEN) await page.screenshot({path:process.argv[3],fullPage:true});
 assert.equal(await page.innerText('#place'),'PLACE KITE ORDER AT CMP');
 if(process.env.HC_SCREEN) await page.locator('#orderStrip').screenshot({path:process.argv[3].replace('.png','-entry.png')});
 await page.click('#place');
 await page.getByText(/10 seconds/).waitFor();
 assert(await page.isDisabled('#resumeAuto'));
 assert(await page.isDisabled('#holding'));
 await page.click('#cancel');
 await page.click('#place');
 await page.locator('#active h3').filter({hasText:'SHORT_PENDING'}).waitFor();
 await page.reload();
 await page.selectOption('#mode','LIVE');
 await page.locator('#active h3').filter({hasText:'OPEN'}).waitFor();
 await page.locator('#alertTitle').filter({hasText:'LOSS LIMIT REACHED'}).waitFor();
 await page.click('#hide');
 assert.match(await page.innerText('#positionChoice'),/2027-01-25/);
 assert.match(await page.textContent('#riskNotes'),/basket .*review Active positions/);
 await page.selectOption('#positionChoice',{index:0});
 assert.match(await page.innerText('#active'),/Live net MTM.*25% net target.*To target/s);
 assert.match(await page.innerText('#closePosition'),/CLOSE AT CMP/);
 assert.equal(await page.innerText('#autoStatus'),'DISARMED');
 assert(await page.isDisabled('#armExit'));
 await page.check('#autoProfit');
 const armedRefresh=page.waitForResponse(r=>r.url().endsWith('/monitor')&&r.request().postData().includes('hc_authorize'));
 page.once('dialog',d=>d.accept());
 await page.click('#armExit');
 await armedRefresh;
 await page.locator('#sync:enabled').waitFor();
 await page.locator('#autoStatus').filter({hasText:'DEGRADED'}).waitFor();
 assert.match(await page.innerText('#watchSummary'),/1 authorized/);
 // Simulate another selected row without creating a second order or enabling
 // a second live basket in this deliberately single-basket fixture.
 const changes=[];
 page.on('request',r=>{if(r.postData()?.includes('hc_authorize'))changes.push(r.url())});
 await page.evaluate(()=>{
   const a=rows[0],b={...a,id:'comparison-only',protection:{...a.protection,enabled:false,version:0,status:'DISARMED'}};
   positions([a,b]);
   const select=document.querySelector('#positionChoice');
   select.value=b.id;select.dispatchEvent(new Event('change'));
   Object.defineProperty(document,'hidden',{configurable:true,value:true});
   document.dispatchEvent(new Event('visibilitychange'))
 });
 assert.equal(await page.innerText('#autoStatus'),'DISARMED');
 assert.match(await page.innerText('#watchSummary'),/1 authorized/);
 assert.deepEqual(changes,[]);
 await page.reload();
 await page.selectOption('#mode','LIVE');
 await page.locator('#armExit').filter({hasText:'DISARM'}).waitFor();
 if(await page.isVisible('#hide'))await page.click('#hide');
 assert(await page.isChecked('#autoProfit'));
 await page.click('#armExit');
 await page.locator('#sync:enabled').waitFor();
 assert.equal(await page.innerText('#autoStatus'),'DISARMED');
 await page.click('#closePosition');
 if(process.env.HC_SCREEN) await page.locator('#review').screenshot({path:process.argv[3].replace('.png','-cmp.png')});
 assert.equal(await page.isChecked('#depth'),false);
 await page.click('#cancel');
 const move=async state=>{
  await page.evaluate(s=>fetch('/fixture/'+s,{method:'POST'}).then(r=>r.json()),state);
  const updated=page.waitForResponse(r=>r.url().endsWith('/monitor'));
  await page.click('#sync');
  await updated;
  await page.locator('#sync:enabled').waitFor()
 };
 await move('profit');
 await page.getByText('PROFIT TARGET ACHIEVED',{exact:true}).waitFor();
 await page.click('#hide');
 await move('profit');
 assert.equal(await page.locator('#alert').isVisible(),false);
 await move('flat');
 await page.locator('#alertTitle').filter({hasText:'LOSS LIMIT REACHED'}).waitFor();
 await page.click('#watch');
 await move('profit');
 if(process.env.HC_SCREEN) await page.locator('#alert').screenshot({path:process.argv[3].replace('.png','-target.png')});
 await page.click('#exitAlert');
 await page.getByText('1 · BUY back').first().waitFor();
 assert.deepEqual(await page.locator('#summary table').first().locator('tbody td:first-child').allTextContents(),['1 · BUY back','1 · BUY back','2 · SELL hedge','2 · SELL hedge']);
 await page.check('#depth');
 await page.selectOption('#ticks','2');
 assert.equal(await page.locator('#closeQuote table').first().locator('tbody tr').first().locator('td').nth(4).innerText(),'131.1');
 if(process.env.HC_SCREEN) await page.locator('#review').screenshot({path:process.argv[3].replace('.png','-exit.png')});
 await page.click('#confirm');
 await page.locator('#closed td').first().waitFor();
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
