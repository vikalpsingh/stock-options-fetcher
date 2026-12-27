// BANKNIFTY only. Keep research independent of the active strategy and ticket.
(()=>{
 let version=0, snapshot=null, movement=null, movementVersion=0, previousIV=null;
 const text=s=>esc(String(s??'—').replaceAll('_',' '));
 const summary=(label,html)=>'<details><summary>'+esc(label)+'</summary>'+html+'</details>';
 const historySettings=()=>({years:+val('mrYears'),sessions:+val('mrSessions'),percentile:+val('mrPercentile')});
 const status=s=>el('mrStatus').textContent=s;
 const titles={SELL_PE_SPREAD:'PE SELL WATCH · bull put spread',SELL_CE_SPREAD:'CE SELL WATCH · bear call spread',
  SELL_IRON_CONDOR:'SELL BOTH WATCH · iron condor',NO_TRADE:'NO TRADE'};
 function decision(d,m){
  const invalid=Array.isArray(d.invalidation)?d.invalidation.map(x=>n(x)).join(' / '):n(d.invalidation);
  el('mrDecision').innerHTML='<div class="mrHeadline"><strong>'+esc(titles[d.primary])+'</strong>'+text(d.regime)+' · '+text(d.confidence)+' confidence'+
   '<p>LIVE '+text(m.execution)+'</p></div>'+metrics({'Positional bias':d.positional,'Intraday bias':d.intraday,
    'PE spread':d.pe.replaceAll('_',' '),'CE spread':d.ce.replaceAll('_',' '),'Iron condor':d.ic.replaceAll('_',' '),
    'Invalidation · prior boundary':invalid})+
   '<p><b>Next confirmation</b> · '+esc(d.confirmation)+'</p><small>'+esc(d.reasons.join(' · '))+'</small>'+
   '<small class="mrAlert">'+esc(d.risks.join(' · '))+'</small><p>Hedged only · Buy a lower PE or higher CE before selling the matching option. Both sides require four legs.</p>';
 }
 function account(m,a){
  const l=a.month;
  el('mrOverview').innerHTML='<section><h2>Market &amp; portfolio risk</h2>'+metrics({
   'BANKNIFTY spot':n(m.spot),'India VIX · context':n(m.vix),'Today vs close':pct(m.change),'Near future':n(m.future),'ATM IV':m.iv?pct(m.iv):'IV UNAVAILABLE',
   'Portfolio max loss':cash(a.risk),'New risk capacity':cash(a.remaining),'Cost reserve / lot':cash(a.fees),'Shared loss cap':cash(a.cap),
   'Monthly guard':l.risk_state||'UNVERIFIED','Monthly booked P&L':cash(l.booked_pnl),'Loss budget used':cash(l.loss_used),
   'Monthly allowance left':cash(l.remaining_loss_budget),'Monthly budget':cash(l.max_monthly_loss),
   'Exchange session':m.session.status,'Completed / next':(m.session.last_trading_date||'—')+' / '+(m.session.next_trading_date||'—'),
   'Portfolio readiness':a.blocks.length||!a.remaining?'BLOCKED':'Review required'})+
   '<p class="mrAlert">'+esc(a.blocks.join(' · '))+'</p>'+summary('Shared limits, risk used and stress scenarios',
   metrics({'Risk scope':a.scope||'Broker net positions','NIFTY / BANKNIFTY rows':a.counts?a.counts.NIFTY+' / '+a.counts.BANKNIFTY:'—',
   'Margin used':cash(a.margin_used),'Available funds':cash(a.balance),'Hard limit / lot':cash(a.hard),
   'Basket requested / effective':cash(a.requested.basket)+' / '+cash(a.basket),
   'PE requested / hard / permitted':[a.requested.pe,a.effective.pe,a.permitted.pe].map(cash).join(' / '),
   'CE requested / hard / permitted':[a.requested.ce,a.effective.ce,a.permitted.ce].map(cash).join(' / ')})+
   '<p>'+a.lots+' lot(s) · '+esc(l.data_status||'No monthly source')+' · '+esc(l.updated_at||'—')+'. Booked P&amp;L requires a Kite monthly import. Limits are read-only.</p>'+
   (a.stress?metrics(Object.fromEntries(a.stress.map(([name,,,v])=>[name,cash(v)]))):'Stress estimates unavailable'))+'</section>';
 }
 function evidence(r){
  const {trend:t,mood:u,market:m,breadth:b}=r,d=t.daily;
  el('mrMood').innerHTML='<h2>BANKNIFTY Market Mood Index</h2><strong>'+n(u.value)+' / 100 · '+esc(u.band)+'</strong>'+
   '<div class="mrMeter">'+(u.value==null?'':'<i style="margin-left:'+u.value+'%"></i>')+'</div>'+
   '<small>Coverage '+u.coverage+'% · Research weights, normalized over available inputs. Sentiment only.</small>'+
   '<small>Missing · '+esc(Object.keys(u.factors).filter(k=>u.factors[k].value==null).join(', ')||'None')+'</small>'+
   summary('Factor scores and timestamps',table(['Factor','Weight','Score','As of'],Object.entries(u.factors).map(([k,f])=>[esc(k),f.weight,n(f.value),esc(f.at)])));
  el('mrHistory').srcdoc=r.chart;
  el('mrDirection').innerHTML='<h2>BANKNIFTY Trend Strength &amp; Directional Risk</h2>'+metrics({
   'Daily regime':r.decision.regime,'ADX14':n(d.adx14),'+DI / −DI':n(d.plus_di)+' / '+n(d.minus_di),'ER5 / ER10':n(d.er5)+' / '+n(d.er10),
   'EMA20 / 50 / 200':[d.ema20,d.ema50,d.ema200].map(v=>n(v)).join(' / '),'EMA20 slope · 3 sessions':n(d.ema_slope),
   '5-session return':pct(100*d.return_5d),'RSI14':n(d.rsi),'Futures VWAP':n(m.vwap)})+
   table(['Timeframe','Direction','ADX','Status','Candle IST'],Object.entries(t.frames).map(([k,f])=>[({day:'Daily','60minute':'1 hour','15minute':'15 min','5minute':'5 min'})[k],esc(f.bias),n(f.adx),esc(f.status),esc(f.asof?.slice(0,16).replace('T',' '))]))+
   '<p>'+esc(d.reasons?.PE||'Daily evidence unavailable')+' · '+esc(d.reasons?.CE||'')+'</p>'+
   metrics(Object.fromEntries(Object.entries(t.levels).map(([k,v])=>[k+' low / high',v.map(x=>n(x)).join(' / ')])));
  const contributions=items=>items?.map(([s,v])=>s+' '+n(v,3)+' pp').join(' · ')||'—';
  el('mrBreadth').innerHTML='<h2>Banking sector · weighted breadth</h2>'+(b.error?'<p>'+esc(b.error)+'. No equal-weight substitution.</p>':
   metrics({'Rising / falling':pct(b.up)+' / '+pct(b.down),'Positive / negative · pp':n(b.positive)+' / '+n(b.negative),'Above EMA20':pct(b.above),
   'Above VWAP':pct(b.vwap),'Private / PSU · pp':n(b.sectors.Private)+' / '+n(b.sectors.PSU),'Leaders':contributions(b.leaders),'Laggards':contributions(b.laggards)})+
   '<p>'+esc(m.change>0&&b.up<=b.down?'Rally not broadly confirmed':m.change<0&&b.down>60&&b.vwap!=null&&b.vwap<40?'Decline confirmed by breadth':'Participation is context only')+'</p>'+
   '<small>'+esc(b.source)+' · '+esc(b.asof)+' · Quotes from '+esc(b.observed)+'</small>');
  const band=v=>v?n(m.spot-v)+' – '+n(m.spot+v):'—';
  const delta=m.iv&&previousIV?.expiry===m.expiry?n(m.iv-previousIV.iv)+' pp':'Unavailable';
  if(m.iv)previousIV={expiry:m.expiry,iv:m.iv};
  el('mrVol').innerHTML='<h2>Volatility &amp; expected movement</h2>'+metrics({'ATR regime':t.volatility,'ATR14 / %':n(d.atr14)+' / '+pct(d.atr_pct),
   'ATR vs 5 sessions':pct(d.atr_change),'Realized · 20 sessions':pct(d.realized),'ATM straddle':n(m.straddle),'PE / CE IV':pct(m.atm_iv.PE)+' / '+pct(m.atm_iv.CE),
   'IV vs prior refresh':delta,'Daily ± points':n(m.daily),'Daily range':band(m.daily),
   'Daily straddle estimate':m.sessions>0&&m.straddle>0&&+val('moveFactor')>0?n(m.straddle/(+val('moveFactor')*Math.sqrt(m.sessions))):'Unavailable','Expiry ± points':n(m.move),'Expiry range':band(m.move),
   'Sessions to expiry':m.sessions??'Unverified'})+'<small>Kite · '+esc(m.expiry)+' · ATM '+n(m.atm)+' CE/PE mid IV · '+esc(m.quality)+' · '+esc(m.spot_time)+
   '. Annualized IV × √(sessions / 252) × spot. Magnitudes only.</small>';
 }
 function levels(){
  const a=movement,m=snapshot?.market,settings=historySettings();
  if(!a||!m||a.expiry!==m.expiry||a.end!==m.session.last_trading_date||(a.expiry_mode?0:a.horizon)!==settings.sessions||a.percentile!==settings.percentile||a.years!==settings.years){
   el('mrLevels').textContent='Recalculate for the selected expiry and settings.';return;
  }
  el('mrLevels').innerHTML=metrics({'Reference spot':n(a.reference),'Down / up':pct(a.down)+' / '+pct(a.up),'Max absolute':pct(a.absolute),
   'PE raw / listed':n(a.levels.PE.reference)+' / '+n(a.levels.PE.strike),'CE raw / listed':n(a.levels.CE.reference)+' / '+n(a.levels.CE.strike),
   'PE / CE crossing':pct(100-a.down_cover)+' / '+pct(100-a.up_cover),'Combined no-touch':pct(a.joint),'Windows':a.count})+
   '<p>'+esc(a.start)+' – '+esc(a.end)+' · '+a.horizon+' sessions · P'+a.percentile+' · '+esc(a.source)+'</p><small class="mrAlert">'+
   (m.sessions==null?'Expiry calendar unverified. ':m.sessions!==a.horizon?'HORIZON MISMATCH · '+m.sessions+' sessions to expiry. ':'')+
   'Historical no-touch is not option POP. '+esc(a.warnings.join(' '))+'</small>';
 }
 function showStudy(c,side){
  const box=el('mrCandidate');
  if(!side){box.replaceChildren();return;}
  box.innerHTML='<h3>'+esc(side)+' · Research preview</h3>'+(c?
   table(['Action','Contract','Qty','Price','Bid × qty','Ask × qty','Quote IST'],c.legs.map(l=>[esc(l.transaction_type),esc(l.tradingsymbol),n(l.quantity),n(l.price),n(l.bid)+' × '+n(l.bid_qty),n(l.ask)+' × '+n(l.ask_qty),esc(l.asof)]))+
   metrics({'Gross credit':cash(c.credit),'Costs incl. slippage':cash(c.costs),'Net credit':cash(c.profit),'Expiry max loss':cash(c.loss),'Reward / risk':n(c.ratio),
   'Worst stage / cap':cash(c.stage_loss)+' / '+cash(c.stage_cap),'Margin estimate':cash(c.margin),'Historical touch':pct(c.history?.touch),
   ...Object.fromEntries(Object.entries(c.budget.sides).map(([k,v])=>[k+' loss / limit',cash(v.loss)+' / '+cash(v.limit)]))})+
   '<p class="mrAlert">'+esc([...c.blocks,...(c.warnings||[])].join(' · ')||(c.passed?'Scanner checks passed at snapshot. Fresh review required.':'Comparison only'))+'</p>':
   '<p>No priced match. '+esc(snapshot.notes.join(' · ')||'Check expiry, depth, strike distance and budgets.')+'</p>')+
   '<button class="light" id="mrOpen">Open strategy scanner</button> <small>Existing choices stay intact until you explicitly rescan. A new quote and risk review are required.</small>';
  el('mrOpen').onclick=()=>{
   bankView(false);
   const btn=el(side==='BOTH'?'generateCondor':'spreads');
   const expiry=val('mrExpiry');
   note('Market risk · '+side+' · '+expiry+' · Research only. Refreshing will replace the current strategy selection.');
   const apply=document.createElement('button');
   apply.id='mrApply';
   apply.textContent=c?'Replace selection and recheck '+side:'Replace selection and rescan '+side;
   apply.onclick=()=>{
    if(!preferencesReady||el('ticket').open||c&&+val('lots')!==c.lots){
     note('Settings or ticket changed. Refresh market risk.');return;
    }
    apply.remove();
    positional=side==='BOTH';
    configuredSelection=true;
    el('strategy').value=side;
    el('manualTrend').checked=false;
    if(positional){el('holding').value='POSITIONAL';el('optimizer').value='BALANCED';}
    if(c)load('preview',{expiry,symbols:c.symbols,side},c);
    else load('scan',{expiry,side,find:true,condor:positional});
   };
   el('configNote').append(' ',apply);
   apply.focus();btn.scrollIntoView({block:'center'});
  };
 }
 async function refresh(side){
  const seq=++version,started=performance.now();
  const expiry=val('mrExpiry')||val('expiry');
  status('Checking BANKNIFTY market evidence…');
  el('mrDecision').replaceChildren();el('mrCandidate').replaceChildren();
  try{
   if(side&&!preferencesReady)throw Error('Wait for the profile settings to load.');
   const r=await api('market-risk',{expiry,study:side,policy:side?policy():undefined,history_settings:historySettings()});
   if(seq!==version)return;
   snapshot=r;
   const m=r.market;
   options('mrExpiry',Object.keys(m.dates).map(k=>[k,k]),m.expiry);
   status((m.cached?'Saved Kite session':'Kite')+' · '+m.quality+' · Spot '+m.spot_time+' · Future '+(m.future_time||'—')+' · '+m.session.reason+' · Research only');
   decision(r.decision,m);account(m,r.account);evidence(r);showStudy(r.candidate,side);
   movement=r.movement||movement||study;levels();
   if(m.quality==='LIVE')setTimeout(()=>{
    if(seq!==version)return;
    status('Snapshot · '+m.spot_time+' · Live quotes expired. Refresh market risk before using these estimates.');
    el('mrDecision').querySelector('.mrHeadline p').textContent='LIVE BLOCKED · Quotes expired. Direction is historical context only.';
   },Math.max(0,m.fresh_ms-(performance.now()-started)));
  }catch(e){
   if(seq!==version)return;
   snapshot=null;
   for(const k of ['mrOverview','mrMood','mrDirection','mrBreadth','mrVol','mrLevels'])el(k).replaceChildren();
   el('mrHistory').srcdoc='';
   status('NO TRADE · '+e.message);
  }
 }
 el('bankMarketTab').onclick=()=>{
  el('mrApply')?.remove();
  bankView(false,true);
  if(!snapshot){for(const key of ['years','sessions','percentile'])el('mr'+key[0].toUpperCase()+key.slice(1)).value=val(key);}
  refresh();
 };
 el('mrRefresh').onclick=el('mrAnalyze').onclick=el('mrExpiry').onchange=()=>refresh();
 for(const b of el('mrActions').querySelectorAll('[data-study]'))b.onclick=()=>refresh(b.dataset.study);
 el('mrWait').onclick=()=>{version++;el('mrCandidate').replaceChildren();el('mrDecision').textContent='NO TRADE · Waiting for confirmation.';status('Research paused. No order or schedule changed.');};
 for(const key of ['mrYears','mrSessions','mrPercentile'])el(key).onchange=()=>{
  movementVersion++;levels();
  if(snapshot?.candidate){el('mrWait').click();status('Historical settings changed. Recalculate and scan again.');}
 };
 el('mrMove').onclick=async()=>{
  const seq=++movementVersion;
  el('mrLevels').textContent='Checking completed historical sessions…';
  try{
   const a=await api('movement',{expiry:val('mrExpiry')||val('expiry'),...historySettings()});
   if(seq!==movementVersion)return;
   movement=a;levels();
  }catch(e){if(seq===movementVersion)el('mrLevels').textContent=e.message;}
 };
})();
