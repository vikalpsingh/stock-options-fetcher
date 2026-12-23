"""Numeric settlement axis. Time-series bar spacing would distort uneven wings."""
import json
from html import escape


def chart(data, rows, spot, *, profit_level=None, wide=False):
    pts = data['points']
    lo,hi = pts[0][0],pts[-1][0]
    low,high = min(0,*[v for _,v in pts]),max(0,*[v for _,v in pts])
    width = max(820, 140 + 48 * len(rows)) if wide else 820
    def x(k): return 90+(width-140)*(k-lo)/(hi-lo)
    def y(v): return 45+166*(high-v)/(high-low or 1)
    zero = y(0)
    payload = dict(lo=lo,hi=hi,spot=spot,realised=data['realised'],
                   legs=[[r['option_type'],r['strike'],r['quantity'],r['average_price'],
                          r['tradingsymbol'],r.get('product') or 'NRML',float(r.get('realised',0))] for r in rows])
    height = 277 if wide else 295
    style = f' style="min-width:{width}px"' if wide else ''
    if wide:
        payload['axisWidth'] = width-140
    out = [f'<output class="pf-total">Hover or touch the chart for settlement, expiry P&amp;L and distance from CMP.</output><div class="pf-scroll"><svg viewBox="0 0 {width} {height}"{style} data-payoff="{escape(json.dumps(payload),quote=True)}" aria-label="Combined expiry payoff in rupees" role="img">']
    for a,b in data['zones']:
        if data['peak']>0:
            out.append(f'<rect x="{x(max(a,lo))}" y="40" width="{max(2,x(min(b,hi))-x(max(a,lo)))}" height="176" fill="#ddf7e7"/>')
    for (a,v),(b,w) in zip(pts,pts[1:]):
        color = '#087950' if v+w>=0 else '#be273d'
        out.append(f'<polygon points="{x(a)},{zero} {x(a)},{y(v)} {x(b)},{y(w)} {x(b)},{zero}" fill="{color}" opacity=".14"/>'
                   f'<line x1="{x(a)}" y1="{y(v)}" x2="{x(b)}" y2="{y(w)}" stroke="{color}" stroke-width="3"/>')
    if profit_level is not None and low <= profit_level <= high:
        out.append(f'<path class="profit-guide" d="M90 {y(profit_level)}H{width-50}" stroke="#087950" stroke-width="1.6" stroke-dasharray="7 4" fill="none"/>')
    out.append(f'<path d="M90 40V216 M90 {zero}H{width-50}" stroke="#687b89" fill="none"/>')
    for v in {high,low,0}:
        if v==0 or abs(y(v)-zero)>14:
            out.append(f'<text x="84" y="{y(v)+4}" text-anchor="end">{v:,.0f}</text>')
    out.append('<text x="8" y="17">P&amp;L (₹)</text>')
    if spot:
        out.append(f'<path d="M{x(spot)} 25V216" stroke="#2563eb" stroke-width="2" stroke-dasharray="5 4"/><text x="{x(spot)}" y="18" text-anchor="middle" style="fill:#164dbc">CMP {spot:,.2f}</text>')
    for k in data['roots']:
        out.append(f'<circle cx="{x(k)}" cy="{zero}" r="5" fill="white" stroke="#354658" stroke-width="2"/>')
    # A separate numeric axis keeps strike labels clear of the payoff curve.
    out.append(f'<path d="M90 218H{width-50}" stroke="#8297a8"/>')
    if wide:
        return _wide_chart(out,rows,x,width)
    ticks=[]
    for k in sorted({r['strike'] for r in rows}):
        lane=next((i for i,last in enumerate(ticks) if x(k)-last>55),len(ticks))
        if lane==len(ticks): ticks.append(0)
        ticks[lane]=x(k)
        out.append(f'<path d="M{x(k)} 218v5" stroke="#526b78"/>'
                   f'<text class="pf-strike" x="{x(k)}" y="{237+16*lane}" text-anchor="middle" font-weight="700">{k:,.0f}</text>')
    lanes = []
    for r in sorted(rows,key=lambda r:r['strike']):
        k = r['strike']
        lane = next((i for i,last in enumerate(lanes) if x(k)-last>92),len(lanes))
        if lane==len(lanes): lanes.append(0)
        lanes[lane]=x(k)
        color = '#a42439' if r['quantity']<0 else '#00695c'
        label = ('SELL' if r['quantity']<0 else 'BUY')+' '+r['option_type']
        out.append(f'<path d="M{x(k)} 39V221" stroke="{color}" opacity=".4" stroke-dasharray="2 3"/>'
                   f'<text x="{x(k)}" y="{240+16*len(ticks)+17*lane}" text-anchor="middle" style="fill:{color}">{label}</text>')
    height=265+16*len(ticks)+17*len(lanes)
    out[0]=out[0].replace('820 295',f'820 {height}')
    out.append(f'<text x="430" y="{height-8}" text-anchor="middle">NIFTY expiry settlement · ○ Breakeven</text></svg></div><div class="pf-legs"></div>')
    return ''.join(out)



def _wide_chart(out, rows, x, width):
    # Shift only captions. Guides retain numeric settlement spacing.
    legs = sorted(rows, key=lambda r: r['strike'])
    centers = []
    for leg in legs:
        anchor = x(leg['strike'])
        centers.append(max(anchor, centers[-1]+48) if centers else anchor)
    limit = width-50
    for i in reversed(range(len(centers))):
        centers[i] = min(centers[i], limit)
        limit = centers[i]-48
    for leg, cx in zip(legs, centers):
        strike = leg['strike']
        anchor = x(strike)
        side, color = ('S', '#ae233b') if leg['quantity'] < 0 else ('B', '#00695c')
        kind = escape(leg['option_type'])
        out.append(f'<path d="M{anchor} 39V218" stroke="{color}" opacity=".4" stroke-dasharray="2 3"/>'
                   f'<path d="M{anchor} 218L{cx} 228" stroke="{color}" opacity=".7"/>'
                   f'<text class="pf-strike" x="{cx}" y="239" text-anchor="middle" font-size="10" font-weight="700">{strike:,.0f}</text>'
                   f'<text x="{cx}" y="252" text-anchor="middle" style="fill:{color}" font-size="10" font-weight="700">{side} {kind}</text>')
    out.append(f'<text x="{width/2}" y="271" text-anchor="middle" font-size="10">NIFTY expiry settlement · B = Buy · S = Sell · ○ Breakeven</text>'
               '</svg></div><div class="pf-legs"></div></div>'
               '<aside class="pf-focus" aria-label="Trading reminders"><strong>Trading reminders</strong>'
               '<p>Markets can move in any direction.</p><p>Follow the market without bias.</p></aside></div>')
    return '<div class="pf-wide"><div class="pf-plot">' + ''.join(out)


STYLE = """<style>
.pf .pf-wide svg{max-height:none}
.pf .pf-wide{display:grid;grid-template-columns:minmax(0,1fr) clamp(185px,16vw,238px);gap:12px;align-items:center}
.pf .pf-plot{min-width:0}
.pf .pf-focus{padding:18px;border-radius:12px;background:#10354a;color:white}
.pf .pf-focus strong{font-size:11px;letter-spacing:.09em;text-transform:uppercase;color:#98eee0}
.pf .pf-focus strong:before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:7px;background:#69ead2}
.pf .pf-focus p{font:650 clamp(16px,1.32vw,21px)/1.35 system-ui;margin:14px 0 0;color:white}
.pf .pf-focus p+p{border-top:1px solid #477082;padding-top:14px;color:#ffdf9b}
@media(prefers-reduced-motion:no-preference){.pf .pf-focus strong:before{animation:pfPulse 2.6s ease-in-out infinite}}
@keyframes pfPulse{50%{box-shadow:0 0 0 5px #69ead232;opacity:.65}}
@media(max-width:1100px){
 .pf .pf-wide{grid-template-columns:minmax(0,1fr)}
 .pf .pf-focus{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center;padding:12px}
 .pf .pf-focus p,.pf .pf-focus p+p{margin:0;padding:0;border:0;font-size:15px}
}
.pf{border:1px solid #c8dedd;padding:10px 12px;border-radius:10px;margin:8px 0;font-size:13px;background:white}
.pf summary{cursor:pointer;color:#164954;line-height:1.8}.pf summary span{display:inline-block;margin-right:14px}
.pf .warn{display:block;color:#a22b27;font-weight:600}
.pf-scroll{overflow:auto}.pf svg{width:100%;min-width:680px;display:block;max-height:340px;font:12px system-ui;fill:#314b5b}
.pf .pf-total{display:block;background:#eff6ff;border-radius:5px;padding:6px 9px;color:#174282;font-weight:650;font-variant-numeric:tabular-nums}
.pf-legs{display:flex;gap:4px 14px;flex-wrap:wrap;font-size:12px;font-variant-numeric:tabular-nums}
.pf-legs span{white-space:nowrap}
.pf-legs .negative,.pf-total .negative{color:#ae2525}
.pf-legs .positive,.pf-total .positive{color:#047153}
#active-positions .pf{padding:6px 9px;margin:5px 0}
#active-positions .pf-analysis p{margin:5px 0}
#active-positions #selected-close-note:empty{display:none}
#active-positions #expiry-close-groups{margin:6px 0;gap:6px}
#active-positions .pf[hidden]{display:none}
.pf-risk{margin-top:5px;border-top:1px solid #d7e8e7;padding-top:5px;font-size:12px}
.pf-risk details{display:inline-block;margin-left:8px}
.pf-risk details[open]{display:block;margin:4px 0}
.pf-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(132px,100%),1fr));gap:4px;margin:4px 0}
.pf-grid span{padding:5px 7px;overflow-wrap:anywhere;background:#f2f8f8;border-radius:6px}.pf-grid b{display:block;margin-top:4px}
</style>"""
SCRIPT = """<script>
for(const panel of document.querySelectorAll('#active-positions details.pf')){
 const key='nifty2.payoff.'+panel.dataset.key;
 try{panel.open=localStorage.getItem(key)==='open'}catch{}
 panel.addEventListener('toggle',()=>{try{localStorage.setItem(key,panel.open?'open':'closed')}catch{}});
 const full=document.createElement('template');
 full.content.append(...[...panel.childNodes].map(n=>n.cloneNode(true)));
 const views={ALL:full};
 for(const t of panel.parentNode.querySelectorAll('template[data-owner="'+panel.dataset.key+'"]'))views[t.dataset.wing]=t;
 const host=document.getElementById('payoff-details');
 const detail=document.createElement('div');
 detail.className='pf';
 (host||panel.parentElement).append(detail);
 function syncDetail(){
   const analysis=panel.querySelector('.pf-analysis');
   if(analysis)detail.replaceChildren(analysis);
   detail.hidden=panel.hidden||!panel.open||!detail.childElementCount;
 }
 panel.addEventListener('toggle',syncDetail);
 syncDetail();
 // Match the broker row rather than the chart order (subsets and previews reorder legs).
 const cells=new Map();
 for(const row of document.querySelectorAll('#active-positions tr[data-payoff-key]')){
   if(row.dataset.payoffKey!==panel.dataset.key)continue;
   const cell=row.querySelector('td.projection');
   if(cell)cells.set(row.querySelector('.close-position-choice').value+'|'+cell.dataset.product,cell);
 }
 function clearProjection(){
   for(const cell of cells.values()){
     cell.textContent='—';
     delete cell.dataset.tone;
     cell.title='Move over the payoff chart for expiry P&L before fees';
   }
 }
 panel.addEventListener('toggle',()=>{if(!panel.open)clearProjection();});
 let request;
 panel.addEventListener('payoff-selection',async ev=>{
   request?.abort();
   clearProjection();
   const {kind,indices}=ev.detail;
   detail.replaceChildren();
   detail.hidden=true;
   if(panel.hidden)return;
   if(kind==='CUSTOM'){
     const controller=request=new AbortController();
     const summary=document.createElement('summary');
     summary.textContent='Calculating selected positions…';
     panel.replaceChildren(summary);
     panel.open=true;
     try{
       const data=JSON.parse(panel.dataset.snapshot);
       data.legs=indices.map(i=>data.legs[i]);
       const response=await fetch('/nifty-2/preview',{method:'POST',signal:controller.signal,
         body:new URLSearchParams({payoff_selection:JSON.stringify(data)})});
       const result=await response.json();
       if(controller.signal.aborted)return;
       if(!response.ok||!result.html)throw Error();
       panel.innerHTML=result.html;
     }catch{
       if(!controller.signal.aborted)summary.textContent='Selected payoff unavailable. Refresh positions.';
       return;
     }
   }else{
     panel.replaceChildren((views[kind]||full).content.cloneNode(true));
   }
   if(kind){
     const caption=document.createElement('strong');
     caption.textContent=indices.length+' selected · Expiry payoff';
     panel.querySelector('summary').prepend(caption,document.createElement('br'));
     panel.open=true;
   }
   syncDetail();
 });
 detail.addEventListener('click',async ev=>{
   const button=ev.target.closest('button[data-balance]');
   if(!button || button.disabled)return;
   const result=detail.querySelector('.balance-result');
   button.disabled=true;
   result.textContent='Verifying positions and fetching both CMPs…';
   try{
     const response=await fetch('/nifty-2/preview',{method:'POST',body:new URLSearchParams({balance_preview:button.dataset.balance})});
     if(!response.ok)throw Error();
     const data=await response.json();
     if(!result.isConnected)return;
     if(data.error){result.textContent=data.error;return;}
     if(!data.html||!data.fields)throw Error();
     result.innerHTML=data.html;
     const form=document.createElement('form');
     form.method='post';form.action='/nifty-2/review';
     for(const [key,value] of Object.entries(data.fields)){
       const field=document.createElement('input');
       field.type='hidden';field.name=key;field.value=value;form.append(field);
     }
     const review=document.createElement('button');
     review.textContent='Review '+data.fields.mode+' pair · Start 10-second countdown';
     form.onsubmit=()=>{review.disabled=true;};
     form.append(review);result.append(form);
     result.scrollIntoView({block:'nearest'});
   }catch{result.textContent='Preview unavailable. Refresh positions and retry.';}
   finally{button.disabled=false;}
 });
 function inspect(ev,preview=false){
   const svg=ev.target.closest('svg[data-payoff]');
   if(!svg)return;
   const d=JSON.parse(svg.dataset.payoff),fmt=v=>v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
   function amount(label,value){
     const item=document.createElement('span');
     item.className=value<0?'negative':value>0?'positive':'';
     item.textContent=label+' ₹'+fmt(value);
     return item;
   }
   const x=new DOMPoint(ev.clientX,ev.clientY).matrixTransform(svg.getScreenCTM().inverse()).x;
   const s=d.lo+(d.hi-d.lo)*Math.min(1,Math.max(0,(x-90)/(d.axisWidth||680)));
   let total=d.realised;
   const parts=d.legs.map(([kind,k,q,p,symbol,product,realised])=>{
     const value=q*(Math.max(0,(s-k)*(kind==='CE'?1:-1))-p);
     total+=value;
     const cell=!preview&&cells.get(symbol+'|'+product);
     if(cell){
       const projected=Math.round((value+realised)*100)/100;
       cell.textContent='₹'+fmt(projected);
       cell.dataset.tone=projected>0?'profit':projected<0?'loss':'flat';
       cell.title='Expiry at '+fmt(s)+' · Includes realised P&L before fees';
     }
     return amount((q>0?'BUY ':'SELL ')+k+kind,value);
   });
   const wrap=svg.closest('.pf-scroll');
   const distance=d.spot?(s>d.spot?'+':'')+fmt(s-d.spot)+' pts from CMP':'CMP unavailable';
   wrap.previousElementSibling.replaceChildren('Settlement '+fmt(s)+' · ',amount('Expiry P&L',total),' · '+distance);
   wrap.nextElementSibling.replaceChildren(...parts,amount('Realised',d.realised));
 }
 if(!window.niftyRepairInspect){
   window.niftyRepairInspect=event=>inspect(event,true);
 }
 for(const area of [panel,detail]){
   area.addEventListener('pointermove',inspect);
   area.addEventListener('pointerdown',inspect);
 }
}
</script>"""
