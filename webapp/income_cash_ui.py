"""INCOME-only compact shortlist UI. Account selection stays in the app header."""
from html import escape as e

def money(v):
    try:return '₹'+format(float(v),',.0f')
    except (TypeError,ValueError):return 'UNKNOWN'

def number(v,suffix=''):
    try:return format(float(v),'.2f')+suffix
    except (TypeError,ValueError):return 'UNKNOWN'

STYLE='''<style>#income-panel .income-cash-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}#income-panel .income-cash-head p{margin:5px 0;color:#526b78}#income-panel .income-cash-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:12px}#income-panel .income-cash-card{padding:14px;border:1px solid #cbdfe2;border-radius:12px;background:#fff;min-width:0}#income-panel .income-cash-card h3{margin:0;font-size:17px;color:#124a55}#income-panel .income-cash-tag{display:inline-block;font-size:11px;padding:4px 7px;border-radius:5px;background:#e7f6ed;color:#156343;margin:8px 0}#income-panel .income-cash-tag.watch{background:#fff3dc;color:#855713}#income-panel .income-premium{font-size:25px;color:#12695e;font-weight:750;display:block;margin:3px 0 10px}#income-panel .income-facts{display:grid;grid-template-columns:1fr 1fr;gap:8px}#income-panel .income-facts span{font-size:11px;color:#526b78}#income-panel .income-facts strong{display:block;color:#193b48;font-size:13px}#income-panel .income-cash-card p{font-size:12px;line-height:1.5}#income-panel .income-cash-card details{margin-top:10px;font-size:12px}#income-panel .cash-config{display:flex;flex-wrap:wrap;align-items:end;gap:10px;margin:12px 0}#income-panel .cash-config label{font-size:12px}#income-panel .cash-config input{width:140px;padding:8px;border:1px solid #bdd2d6;border-radius:6px}#income-panel .cash-warning{padding:10px;border-left:4px solid #b94438;background:#fff3ef;color:#903528}#income-panel .panel{margin-bottom:12px}#income-panel .cash-meta{font-size:12px;color:#58717e}#income-panel .income-cash-card.income-held{background:#eef0f2;border-color:#cbd0d5;color:#66717b}#income-panel .income-held .income-premium,#income-panel .income-held h3{color:#66717b}#income-panel .income-held .income-cash-tag{background:#dde1e5;color:#505b65}</style>'''

def movement_strip(price,points=None):
    """Dated underlying returns from the same evaluation as the investment rank."""
    from math import isfinite
    if not price or 'price_date' not in price:
        return '<small class="cash-meta">1M · 1Y · 52W high unavailable. Evaluate Master Watchlist to load history.</small>'
    cells=[]
    for label,key in [('1 month','month_pct'),('1 year','year_pct'),('Below 52W high','correction')]:
        v=price.get(key)
        color,bg,text='#475569','#f1f5f9','—'
        if v is not None and isfinite(v):
            if key=='correction':
                text=f'{v:.2f}%'
                if v>0:color,bg='#92400e','#fef3c7'
            else:
                text=f'{v:+.2f}%'
                if v>0:color,bg='#065f46','#d1fae5'
                if v<0:color,bg='#991b1b','#fee2e2'
        cells.append(f'<div style="padding:6px;border-radius:6px;color:{color};background:{bg}">{label}<b style="display:block;font-size:15px">{text}</b></div>')
    score='Unrated' if points is None else f'{points:.2f}/5'
    return ('<div style="margin:8px 0;font-size:12px"><div style="display:grid;grid-template-columns:repeat(3,minmax(78px,1fr));gap:4px">'+
            ''.join(cells)+'</div>Stock · '+e(price['price_date'])+' · Movement '+score+'</div>')


def card(r,notes,blocked=False,investment=None):
    eligible=r.get('eligible') is True;fundable=r.get('fundable') is True
    blocked=blocked or r.get('existing_short_pe',False)
    status='PE SELL ALREADY OPEN / PENDING' if blocked else 'ELIGIBLE · FUNDED' if eligible and fundable else 'ELIGIBLE · CASH / MARGIN REVIEW' if eligible else 'RESEARCH · NOT ELIGIBLE'
    out='<article class="income-cash-card'+(' income-held' if blocked else '')+'"><h3>'+e(r['symbol'])+'</h3><span class="income-cash-tag '+('' if eligible and fundable else 'watch')+'">'+status+'</span><small>Expected net premium · one lot</small><strong class="income-premium">'+money(r.get('net'))+'</strong><div class="income-facts">'
    for label,value in [('Gross delivery cash',money(r.get('assignment'))),('Net yield',number(r.get('yield_pct'),'%')),('Strike',money(r.get('strike'))),('Expiry / calendar DTE',str(r.get('expiry','UNKNOWN'))+' / '+str(r.get('dte','?'))),('OTM',number(r.get('otm'),'%')),('Bid / ask',number(r.get('bid'))+' / '+number(r.get('ask'))),('Lot quantity',str(r.get('lot','UNKNOWN'))),('Delta',number(r.get('delta')))]:
        out+='<span>'+label+'<strong>'+e(value)+'</strong></span>'
    out+='</div><p>'+e(r.get('contract',''))+'</p>'
    snapshot=investment or {}
    out=out.replace('</h3>','</h3>'+movement_strip(snapshot.get('price'),snapshot.get('parts',{}).get('movement')),1)
    note=next((n for n in notes if n['id']==r['id']),None)
    if note:out+='<p><b>OpenAI view:</b> '+e(note['ownership_case'])+'</p><details><summary>Risk &amp; invalidation</summary><p>'+e(note['key_risk'])+'</p><p>'+e(note['invalidation'])+'</p></details>'
    else:out+='<p class="cash-meta">OpenAI supplied no recommendation for this contract. Python research facts only.</p>'
    if not blocked:out+='<button type="button" class="income-pe-order-button" data-candidate="'+e(r['id'],quote=True)+'" data-underlying="'+e(r['symbol'],quote=True)+'" data-strike="'+e(r['strike'],quote=True)+'">Review PE SELL · 10 seconds</button>'
    else:out+='<button type="button" disabled>PE SELL already open / pending</button>'
    if not blocked and not fundable:out+='<p class="cash-meta">Manual review refreshes this contract, cash and margin. Research signals are advisory. '+e(r.get('funding_reason') or 'Confirm willingness to own the stock in the review popup.')+'</p>'
    out+='<details><summary>Scenario risk &amp; data checks</summary><p>Effective entry '+money(r.get('effective_entry'))+' · maximum loss at zero '+money(r.get('maximum_loss'))+'</p><p>Expiry P&amp;L if stock falls 20%: '+money(r.get('scenario20'))+'; 35%: '+money(r.get('scenario35'))+'. Scenarios are not worst-case losses.</p><p>'+e('; '.join(r.get('reasons',[])))+'</p><small>Quote: '+e(str(r.get('timestamp','UNKNOWN')))+'</small></details></article>'
    return out

def render(profile,profiles,config,watch,sources,data,*,investments=None):
    data=data or {};cash=data.get('cash',{});watch={s:a for s,a in watch.items() if s!='NUVAMA'}
    out=STYLE+'<input type="hidden" name="kite_profile" value="'+e(profile,quote=True)+'"><input type="hidden" name="income_ai" value="yes"><section class="panel"><div class="income-cash-head"><div><div class="panel-title">Cash-Secured PE Income</div><p>Top 5 stock ideas · ownership quality first, premium second</p></div><button formaction="/income/load">Refresh candidates &amp; OpenAI review</button></div><p class="cash-meta">Uses the account selected in the app header. Results load automatically; cached analysis is reused for five minutes. An API review does not import your ChatGPT conversations.</p></section>'
    out+='<section class="panel"><div class="income-pnl-grid">'+''.join('<div class="income-pnl-card"><span>'+label+'</span><strong>'+money(value)+'</strong></div>' for label,value in [('Gross delivery cash · existing',cash.get('reserve')),('Broker cash · conservative bound',cash.get('cash')),('Remaining cash for assignments',cash.get('remaining'))])+'</div><div class="cash-config"><label>Assignment cash buffer ₹<br><input name="cash_buffer" type="number" min="0" step="1" value="'+e(str(config['buffer']),quote=True)+'"></label><button formaction="/income/cash/config">Save cash buffer</button></div><small>Gross delivery cash = strike × short quantity, plus unfilled opening SELL quantity. Premium, collateral and external reserves do not replace delivery cash. Liquidity and risk checks remain active.</small>'
    if cash.get('shortfall') and float(cash['shortfall'])>0:out+='<p class="cash-warning">Assignment funding shortfall: '+money(cash['shortfall'])+'. New orders are not funded by broker margin alone.</p>'
    if cash.get('error'):out+='<p class="cash-warning">'+e(cash['error'])+'</p>'
    out+='</section><section class="panel"><div class="income-cash-head"><div class="panel-title">Top 5 PE candidates</div><small>'+str(len(data.get('shortlist',[])))+' eligible · '+str(len(data.get('funded',[])))+' simultaneously fundable</small></div><p class="cash-meta">'+e(data.get('ai_status','OpenAI review runs with the next evaluation.'))+'</p><div class="income-cash-grid">'
    rows=[r for r in data.get('shortlist',[])+data.get('research',[]) if r['symbol']!='NUVAMA']
    blocked=set(cash.get('blocked',[]))
    blocked.update(p.get('underlying') for p in cash.get('positions',[]) if float(p.get('quantity',0))<0)
    for r in rows[:5]:out+=card(r,data.get('notes',[]),r['symbol'] in blocked,(investments or {}).get(r['symbol']))
    if not rows:out+='<p>No quoted candidates currently pass the data requirements. Refresh or inspect Watch / Blocked below. Five trades are never forced.</p>'
    out+='</div><p class="cash-meta">Expected premium uses executable bid × one lot less estimated costs; not guaranteed income. “Research” cards are not eligible SELL recommendations.</p></section>'
    positions=cash.get('positions',[])
    pnl=None if cash.get('reserve') is None or any(p.get('pnl') is None for p in positions) else sum(float(p['pnl']) for p in positions)
    out+='<section class="panel"><div class="panel-title">Open stock short PEs · P&amp;L '+money(pnl)+'</div><div class="table-wrap"><table><tr><th>Contract</th><th>Qty</th><th>Expiry</th><th>Strike</th><th>P&amp;L</th><th>Gross delivery cash</th></tr>'
    for p in positions:out+='<tr>'+''.join('<td>'+e(str(v))+'</td>' for v in [p['tradingsymbol'],p['quantity'],p['expiry'],p['strike'],money(p.get('pnl')),money(p['delivery'])])+'</tr>'
    out+='</table></div></section><details class="panel"><summary>Watchlist / ownership approval</summary><label>NSE stock<input name="watch_stock" placeholder="NSE:INFY"></label><label><input name="watch_approved" type="checkbox" value="yes"> I am willing to own this stock after assignment</label><label>Maximum purchase price (optional)<input name="watch_ceiling" type="number" min="0" step="0.01"></label><button formaction="/income/cash/watch">Add / update stock</button><p>'+', '.join(e(s)+(' · Approved' if a['approved'] else ' · Watch only') for s,a in watch.items())+'</p></details><details class="panel"><summary>Watch / Blocked · evidence and cash plan</summary>'
    out+='<p>Funded plan: '+(', '.join(e(r['symbol'])+' '+money(r['assignment']) for r in data.get('funded',[])) or 'No funded entries')+'</p>'
    for r in data.get('blocked',[]):
        if r['symbol']!='NUVAMA':out+='<p><b>'+e(r['symbol'])+'</b> '+e(r.get('contract',''))+' — '+e('; '.join(r['reasons']))+'</p>'
    out+='<p>'+e(data.get('gaps',''))+'</p><p>'+e('; '.join(data.get('errors',[])))+'</p></details><p class="cash-meta">Evaluated '+e(data.get('at','Not yet evaluated'))+'</p>'
    return out
