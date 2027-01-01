"""One compact advisor card; model text is rendered only through textContent."""
from html import escape


def render(selection):
    hidden=''.join('<input type="hidden" name="'+escape(k,quote=True)+'" value="'+escape(str(v),quote=True)+'">'
                   for k,v in selection.items() if k in {'mode','lots','expiry','short_pe','hedge_pe','short_ce','hedge_ce'})
    rows=''.join('<div class="ai-row"><span>'+label+'</span><strong data-ai="'+key+'">Not analyzed</strong></div>' for key,label in (
        ('intraday_direction','Intraday direction'),('positional_direction','Positional direction'),
        ('pe','PE spread to monitor'),('ce','CE spread to monitor'),('preferred_expiry','Preferred expiry'),
        ('size','Trade size now'),('entry_trigger','Entry trigger')))
    return '''<section id="nifty-ai" style="background:#203044;color:#f5f7fa;border-radius:12px;padding:18px">
<header><h2 style="color:white">Current NIFTY-Positions decision</h2><strong data-ai="status" style="color:#ffbd69">WAIT</strong></header>'''+rows+'''
<p data-ai="stamp">Data as of: unavailable</p><small data-ai="approval">Execution approval: BLOCKED</small><p data-ai="error" role="status"></p>
<form id="nifty-ai-form">'''+hidden+'''<button type="submit">Refresh &amp; Analyze</button>
<button type="submit" formaction="/nifty-2/preview" formmethod="post" name="refresh_market" value="yes" id="ai-market-refresh">Refresh Kite Only</button></form>
<form method="post" action="/nifty-2/gpt/preview"><input name="ai_decision_id" type="hidden" id="ai-decision-id"><button id="ai-preview" disabled>Load into Order Review</button></form>
<details><summary>Market outlook</summary><pre data-ai="outlook" style="white-space:pre-wrap;color:inherit"></pre></details><details><summary>Data health</summary><pre data-ai="health" style="white-space:pre-wrap;color:inherit"></pre></details><details><summary>PE / CE opportunities</summary><pre data-ai="details" style="white-space:pre-wrap;color:inherit"></pre></details>
<small>RESPONSES_SKILL · NIFTYOptions v0.5.0 · Advisory only. Score is not probability of profit.</small>
<style>#nifty-ai .ai-row{display:flex;justify-content:space-between;gap:18px;padding:8px 0;border-bottom:1px solid #526071}#nifty-ai .ai-row strong{text-align:right}#nifty-ai form{display:inline-block;margin:8px 5px 4px 0}</style>
</section>'''+SCRIPT


SCRIPT=r'''<script>(()=>{
const root=document.getElementById('nifty-ai'),form=document.getElementById('nifty-ai-form');if(!root)return;
const field=k=>root.querySelector('[data-ai="'+k+'"]'),preview=document.getElementById('ai-preview');let decision=null;
const watch=x=>!x?'Await confirmed data':x.status==='RULE_ONLY'||x.status==='UNAVAILABLE'?(x.entry_trigger||x.reason||'Await price confirmation'):('SELL '+x.short_strike+' | BUY '+x.hedge_strike+' hedge · '+(x.status==='INDICATIVE_LEVELS'?'Hypothetical · not broker verified':'Broker candidate · '+(x.executable?'eligible':'watch only')));
const spread=x=>x?'SELL '+x.short_strike+' '+(x.short_symbol.endsWith('PE')?'PE':'CE')+' | BUY '+x.hedge_strike+' hedge · '+x.eligibility:'No verified candidate';
function show(payload){decision=payload.decision;preview.disabled=true;if(!decision){field('error').textContent=payload.error||'No saved analysis for this profile/mode.';field('size').textContent='0 lots';return;}
 for(const key of ['intraday_direction','positional_direction','preferred_expiry','entry_trigger'])field(key).textContent=(decision.market_view?.[key]??decision[key]??'Unavailable').replaceAll('_',' ');
 if(['INSUFFICIENT DATA','UNAVAILABLE'].includes(field('entry_trigger').textContent))field('entry_trigger').textContent='Await current price confirmation and verified candidate quotes.';
 field('pe').textContent=decision.PE?watch(decision.PE):spread(decision.pe_spread);field('ce').textContent=decision.CE?watch(decision.CE):spread(decision.ce_spread);
 field('status').textContent=decision.action==='TRADE'?({BULL_PUT_SPREAD:'PE SELL',BEAR_CALL_SPREAD:'CE SELL',IRON_CONDOR:'IRON CONDOR'}[decision.strategy]||'WAIT'):decision.action.replaceAll('_',' ');
 field('status').style.color=decision.execution_permitted?'#90e6b0':decision.action==='NO_TRADE'?'#ff9292':'#ffbd69';
 field('stamp').textContent='Data as of: '+(decision.market_view?.data_asof_ist||decision.asof_ist)+' · Analysis '+decision.asof_ist;
 field('approval').textContent='Execution approval: '+(payload.execution_approval||'BLOCKED');
 field('outlook').textContent=JSON.stringify(decision.market_view||{intraday:decision.intraday_direction,positional:decision.positional_direction},null,2);
 field('health').textContent=(decision.data_issues||[]).concat(decision.risk_vetoes||[]).join('\n');
 field('size').textContent=(decision.execution_permitted?decision.suggested_lots:0)+' lots';
 field('error').textContent=payload.status==='AI_UNAVAILABLE'?'AI unavailable — no new trade. '+decision.reasons.join('; '):decision.risk_vetoes.join('; ');
 field('details').textContent=JSON.stringify({PE:decision.PE||decision.pe_spread,CE:decision.CE||decision.ce_spread,condor:decision.iron_condor,profit_target:decision.profit_target,stop_loss:decision.stop_loss,invalidation:decision.invalidation_trigger,reasons:decision.reasons.slice(0,3),risk_vetoes:decision.risk_vetoes,news:decision.market_news,provider:payload.metadata},null,2);
 document.getElementById('ai-decision-id').value=payload.id||'';preview.disabled=!decision.execution_permitted;expire();}
function expire(){if(decision && Date.now()>=Date.parse(decision.decision_valid_until)){preview.disabled=true;field('size').textContent='0 lots';field('approval').textContent='Execution approval: EXPIRED — refresh before an order';}}
setInterval(expire,1000);
form.addEventListener('submit',async event=>{if(event.submitter?.id==='ai-market-refresh')return;event.preventDefault();const button=event.submitter;button.disabled=true;button.textContent='Analyzing current snapshot…';preview.disabled=true;
 try{const values=new FormData(form);const selectionForm=document.querySelector('form[action="/nifty-2/preview"]');if(selectionForm)for(const key of ['mode','lots','expiry','short_pe','hedge_pe','short_ce','hedge_ce','structure']){const control=selectionForm.elements.namedItem(key);if(control)values.set(key,control.value);}
 const response=await fetch('/nifty-2/gpt/analyze',{method:'POST',body:new URLSearchParams(values),credentials:'same-origin'});if(!response.ok)throw Error('request');show(await response.json());}
 catch(error){field('error').textContent='AI unavailable — no new trade. Check login, API configuration and connection.';field('size').textContent='0 lots';}
 finally{button.disabled=false;button.textContent='Refresh & Analyze';}});
fetch('/nifty-2/gpt/decision/latest?mode='+encodeURIComponent(form.elements.mode.value),{credentials:'same-origin'}).then(r=>{if(!r.ok)throw Error('request');return r.json();}).then(show).catch(()=>{field('error').textContent='Saved AI analysis unavailable; analyze again.';});
})();</script>'''
