const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {html,results,snapshot}=JSON.parse(require('fs').readFileSync(process.argv[3],'utf8'));
(async()=>{
 const browser=await chromium.launch({channel:process.platform==='win32'?'chrome':undefined});
 try{
  const page=await browser.newPage({viewport:{width:1360,height:840}});
  const errors=[],unknown=[];
  const capture=async name=>{
   if(process.env.CHART_SHOTS)await page.locator('#workspace').screenshot({path:require('path').join(process.env.CHART_SHOTS,name+'.png')});
  };
  page.on('pageerror',e=>{console.error(e.message);errors.push(e.message)});
  page.setDefaultTimeout(7000);
  await page.addInitScript(()=>{
   window.labels=[];
   const text=CanvasRenderingContext2D.prototype.fillText;
   CanvasRenderingContext2D.prototype.fillText=function(s,...args){
    if(/^\d{2},\d{3}\.\d{2}$/.test(s))window.labels.push(s);
    return text.call(this,s,...args);
   };
  });
  const bank=results[0].instrument;
  await page.route('**/*',route=>{
   const u=new URL(route.request().url());
   if(u.hostname==='cdn.jsdelivr.net')return route.fulfill({path:process.argv[2],contentType:'application/javascript'});
   if(u.pathname==='/chart')return route.fulfill({body:html.replace('chart=LightweightCharts.createChart','chart=window.testChart=LightweightCharts.createChart'),contentType:'text/html; charset=utf-8'});
   if(u.pathname==='/chart/state')return route.fulfill({json:{instruments:[bank],categories:['Index'],settings:{selected:bank.id,timeframe:'day',category:'Index',recent:[]}}});
   if(u.pathname==='/chart/data')return route.fulfill({json:results[u.searchParams.get('interval')==='week'?'weekly':u.searchParams.get('months')||0]});
   if(u.pathname==='/chart/direction')return route.fulfill({json:snapshot});
   if(u.pathname==='/chart/update'&&route.request().postData().includes('action=settings'))return route.fulfill({json:{ok:true}});
   unknown.push(u.pathname);return route.abort();
  });
  await page.goto('http://localhost/chart');
  await page.locator('#canvas canvas').first().waitFor();
  for(const m of [1,3,6,12,24,36,60]){
   await page.selectOption('#period',String(m));
   await page.waitForFunction(count=>document.querySelector('#chartCaption').textContent.includes(count+' bars'),results[m].candles.length);
  }
  await page.waitForFunction(()=>window.labels.length>2);
  await page.waitForTimeout(200);
  await capture('bank-daily');
  await page.check('#weekly');
  await page.locator('#chartCaption').filter({hasText:'Weekly'}).waitFor();
  await page.check('#watchLevels');
  await page.check('#legLevels');
  await page.selectOption('#peLeg','57000');
  // Lightweight Charts applies the requested range on its animation frame.
  const before=await page.evaluate(()=>window.testChart.timeScale().getVisibleLogicalRange());
  await page.click('#zoomIn');
  await page.waitForFunction(span=>{
    const range=window.testChart.timeScale().getVisibleLogicalRange();
    return range && range.to-range.from<span*.85;
  },before.to-before.from);
  const height=async()=> (await page.locator('#canvas').boundingBox()).height;
  const initial=await height();
  const visible=()=>page.evaluate(()=>window.testChart.timeScale().getVisibleLogicalRange());
  const zoomed=await visible();
  await page.click('#fullscreen');
  await page.waitForFunction(()=>document.fullscreenElement?.id==='workspace');
  await page.waitForTimeout(300);
  assert(await height()>initial);
  await capture('bank-full');
  await page.keyboard.press('Escape');
  await page.waitForFunction(()=>!document.fullscreenElement&&!document.querySelector('.expanded'));
  await page.waitForTimeout(150);
  const restored=await visible();
  assert(Math.abs(restored.from-zoomed.from)<1&&Math.abs(restored.to-zoomed.to)<1,JSON.stringify({zoomed,restored}));
  assert.equal(await page.inputValue('#period'),'60');
  assert.equal(await page.inputValue('#peLeg'),'57000');
  assert(await page.isChecked('#weekly'));
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(()=>document.querySelector('#workspace').requestFullscreen=undefined);
  await page.click('#fullscreen');
  await page.locator('.expanded').waitFor();
  await page.waitForTimeout(250);
  assert(await page.evaluate(()=>document.querySelector('#canvas').scrollWidth<=390));
  await capture('bank-mobile');
  await page.click('#fullscreen');
  await page.waitForFunction(()=>!document.querySelector('.expanded'));
  await page.uncheck('#indicators');
  assert.equal(await page.locator('#canvas .tv-lightweight-charts').count(),1);
  assert.deepEqual(errors,[]);assert.deepEqual(unknown,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
