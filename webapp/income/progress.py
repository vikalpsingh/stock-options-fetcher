"""INCOME navigation and form progress. Never replay a submitted form."""

LOADING_PAGE = b"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Loading INCOME</title>
<style>
body{margin:0;display:grid;place-items:center;min-height:100vh;background:#eef6f6;color:#123943;font:15px system-ui}
main{padding:24px;width:min(400px,78vw);background:white;border:1px solid #c4dfdf;border-radius:14px}
h1{font-size:20px;margin:0 0 12px}progress{width:100%;height:14px;accent-color:#0f766e}
p{color:#476775;margin:8px 0}small{color:#116761}
</style></head><body><main role="status">
<h1>Updating INCOME</h1>
<progress aria-label="Loading income candidates"></progress>
<p>Checking Kite quotes, available cash and candidate reviews.</p>
<small id="elapsed">Waiting for results...</small>
<noscript><a href="/income?income_loading=1">Continue to INCOME</a></noscript>
</main><script>
const next=new URL(location.href);
next.searchParams.set('income_loading','1');
const started=performance.now();
setInterval(()=>document.getElementById('elapsed').textContent=
  Math.floor((performance.now()-started)/1000)+' seconds elapsed',1000);
setTimeout(()=>location.replace(next.href),40);
</script></body></html>"""


def send_loading(handler):
    handler.send_response(200)
    handler.send_header("Content-Type","text/html; charset=utf-8")
    handler.send_header("Cache-Control","no-store")
    handler.send_header("Content-Length",str(len(LOADING_PAGE)))
    handler.end_headers()
    handler.wfile.write(LOADING_PAGE)


SCRIPT = """
const incomeWork = {
  '/income/load':'Refreshing cash-covered put candidates',
  '/income/cash/monthly-master':'Evaluating master watchlist',
  '/income/cash/monthly-generate':'Ranking stocks for the monthly Top 10',
  '/income/cash/monthly-evaluate':'Comparing strikes, premiums and assignment cash',
  '/income/cash/monthly-refresh':'Refreshing live premiums and checking risk',
  '/income/cash/discover':'Checking listed stock options'
};
if(location.pathname==='/income'){
  const url=new URL(location.href);
  if(url.searchParams.has('income_loading')){
    url.searchParams.delete('income_loading');
    history.replaceState(history.state,'',url.href);
  }
}
let incomeTimer=null;
function startIncomeProgress(label){
  if(incomeTimer!==null)return;
  const bar=document.getElementById('income-work-progress');
  const started=performance.now();
  bar.hidden=false;
  beginGlobalWork(label,'Waiting for results…');
  incomeTimer=setInterval(()=>{
    globalWorkDetail.textContent=Math.floor((performance.now()-started)/1000)+' seconds elapsed';
  },1000);
}
window.addEventListener('pageshow',()=>{
  if(incomeTimer===null)return;
  clearInterval(incomeTimer);
  incomeTimer=null;
  document.getElementById('income-work-progress').hidden=true;
  endGlobalWork();
});
"""
