"""Recommendation-only probability cards; no order or permission controls."""
HTML='''<section id="probability-panel"><div class="section-head"><div><h2>Probability-First Action Intelligence</h2><small>No Hopes. Just Probabilities. · Recommendation only</small></div><span>No automatic orders</span></div><div id="probability-focus" role="status">Generate a basket or refresh indicators to evaluate.</div><div id="probability-horizons" class="metrics"></div><div id="probability-actions" class="grid"></div><details><summary>Probability evidence, charts &amp; limitations</summary><p id="probability-meta"></p><div id="probability-evidence" class="table"></div><div id="probability-chart"></div><p>Option action comparison: UNKNOWN until synchronized position pricing, IV transitions and costs are verified. Direction probability is not option-profit probability.</p><ul id="probability-limits"></ul></details></section>'''
CSS='''#probability-focus{padding:12px 14px;margin:8px 0 12px;background:#edf7f5;border-left:4px solid #16877f;border-radius:6px;font-weight:600}#probability-focus[data-priority="true"]{background:#fff2e7;border-color:#bf6521}#probability-actions{margin-top:12px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}#probability-actions article{padding:12px;border:1px solid #d4e3e7;border-radius:8px;background:#fbfdfe}#probability-actions h3{font-size:14px;margin:0 0 6px}#probability-actions p{font-size:12px}#probability-actions .priority{border-left:4px solid #bf6521}#probability-horizons{grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}#probability-chart svg{width:100%;max-width:520px;height:140px;display:block}'''
SCRIPT='''
function showProbability(p){
const horizons=$('probability-horizons'),actions=$('probability-actions'),evidence=$('probability-evidence'),charts=$('probability-chart');
for(const el of [horizons,actions,evidence,charts,$('probability-limits')])el.replaceChildren();
$('probability-focus').dataset.priority=String(p?.focus?.priority?.startsWith('P0')||false);
$('probability-focus').textContent=p?p.focus.action+' · '+p.focus.priority+' — '+p.focus.reason:'Generate a basket or refresh indicators to evaluate.';
$('probability-meta').textContent=p?p.model_version+' · evaluated '+p.asof+' · Daily regime baseline; not live intraday probabilities.':'';
if(!p)return;
const text=(parent,tag,value)=>{const n=document.createElement(tag);n.textContent=value;parent.append(n);return n;};
const pct=e=>e?Math.round(e.probability)+'% (95% interval '+e.confidence_interval.map(Math.round).join('–')+'%)':'UNVERIFIED';
for(const h of p.horizons){
const card=document.createElement('div');card.className='metric';text(card,'small',h.horizon+' TRADING DAY'+(h.horizon>1?'S':''));
text(card,'strong',h.status==='BASELINE_VALIDATED'?'Daily baseline validated':'PROBABILITY UNVERIFIED');
text(card,'p','Higher: '+pct(h.events.higher)+' · Lower: '+pct(h.events.lower));
text(card,'small','Effective samples '+h.effective_samples+' · as of '+(h.asof||'unavailable'));
text(card,'p','90% historical move range: '+(h.range_90?h.range_90.map(v=>Math.round(v)+'%').join(' to '):'UNVERIFIED'));horizons.append(card);
const detail=document.createElement('details');text(detail,'summary',h.horizon+' day evidence · '+h.regime);
text(detail,'p',h.reason);text(detail,'p','Calibration: '+(h.calibration.status||'UNVERIFIED')+' · chronological test observations '+(h.calibration.samples||0));
for(const [name,event] of Object.entries(h.events))text(detail,'p',name.replaceAll('_',' ')+' — '+pct(event)+(name.includes('_')?' · empirical threshold research':''));
for(const t of h.touch)text(detail,'p','Intraperiod touch '+t.label+': '+pct(t.estimate)+' · '+t.status);
if(!h.touch.length)text(detail,'p','Strike touch: UNVERIFIED; complete historical high/low paths required.');
if(h.calibration.brier!=null)text(detail,'p','Brier '+h.calibration.brier.toPrecision(3)+' · baseline '+h.calibration.baseline_brier.toPrecision(3)+' · log loss '+h.calibration.log_loss.toPrecision(3));
evidence.append(detail);
if(h.distribution.length){text(charts,'strong',h.horizon+' day empirical return distribution (not option P&L)');const bins=Array(12).fill(0),lo=Math.min(...h.distribution),hi=Math.max(...h.distribution);for(const v of h.distribution)bins[Math.min(11,Math.floor((v-lo)/(hi-lo||1)*12))]++;const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 480 140');svg.setAttribute('role','img');svg.setAttribute('aria-label',h.horizon+' day historical return frequency histogram');for(let i=0;i<12;i++){const rect=document.createElementNS(svg.namespaceURI,'rect');const height=100*bins[i]/Math.max(...bins);for(const [k,v] of Object.entries({x:5+i*39,y:110-height,width:34,height,fill:'#16877f'}))rect.setAttribute(k,v);svg.append(rect);}charts.append(svg);text(charts,'small',Math.round(lo)+'% to '+Math.round(hi)+'% · sample frequency, no future realized outcomes');}
}
for(const a of p.cards){const card=document.createElement('article');if(a.priority==='P0')card.className='priority';text(card,'h3',a.action+' · '+a.status);text(card,'small',a.purpose+' · '+a.priority);text(card,'p','Existing short quantity: '+(a.quantity??'UNKNOWN'));text(card,'p',a.reason);text(card,'small','Score: INCOMPLETE · Net benefit / EV: UNKNOWN · No execution permission');if(a.remaining_risk!=null)text(card,'p','Account remaining risk: ₹'+Math.round(a.remaining_risk).toLocaleString('en-IN'));actions.append(card);}
for(const reason of p.limitations)text($('probability-limits'),'li',reason);
}
'''
