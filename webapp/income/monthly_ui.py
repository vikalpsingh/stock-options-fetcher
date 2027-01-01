"""Presentation of monthly research snapshots only. No execution buttons."""
from datetime import datetime
from html import escape
from json import dumps
from urllib.parse import quote
from math import isfinite
from income_cash_policy import IST, fresh
from income_cash_ui import movement_strip
from investing.schemas import Observation
from .monthly_store import connect,latest,performance,unit,evidence
from nifty_options_engine.market_session import get_nse_market_session
from .monthly_score import CORE,LENDER,INDUSTRIAL,EVENTS,MOAT,FUTURE,CAUSE,THESIS
from .monthly import MASTER


def money(v):
    if v is None:return '—'
    return '₹'+num(v) if isfinite(float(v)) else '—'


def e(x):
    return escape(str(x if x is not None else '—'))


def num(x):
    return '—' if x is None else f'{float(x):,.2f}'


def table(headers,rows):
    return ('<div style="overflow:auto"><table style="white-space:nowrap"><thead><tr>'+
        ''.join('<th>'+e(k)+'</th>' for k in headers.split('|'))+'</tr></thead><tbody>'+
        ''.join('<tr>'+''.join('<td>'+v+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>')


def detail(label,payload):
    return '<details><summary>'+e(label)+'</summary><pre style="white-space:pre-wrap;max-width:38em">'+e(dumps(payload,indent=2,ensure_ascii=False))+'</pre></details>'


def button(key,label):
    return '<button type="submit" formaction="/income/cash/monthly-'+key+'">'+e(label)+'</button>'


def render(path,profile,watch,config,now=None,*,snapshot=None):
    now=now or datetime.now(IST)
    data=latest(path,profile) if snapshot is None else snapshot
    rows=data.get('rows',[])
    top=data.get('top',[])
    selected={r['symbol']:r for r in rows}
    cash=data.get('cash',{})
    limits={s:watch.get(s,{}) for s in set(watch)|set(MASTER)}
    warnings=list(data.get('warnings',[]))
    ideas=data.get('opportunities',[])
    legacy=any(r.get('parts') and 'movement' not in r['parts'] for r in rows)
    if legacy:
        warnings.append('Saved ranking predates movement scoring. Generate Monthly Top 10 to update it.')
    def movement(r):
        return movement_strip(r.get('price'),r.get('parts',{}).get('movement'))
    if data and (data.get('limits')!=limits or data.get('config')!=config or data['at'][:7]!=now.date().isoformat()[:7]):
        warnings.append('Settings, watchlist or month changed. Regenerate before using these results.')
    if ideas and any(not fresh({'timestamp':c.get(k)},now) for c in ideas for k in ('timestamp','quote_at')):
        warnings.append('Saved premiums expired. Refresh live premiums.')
    if ideas and not get_nse_market_session(now)['regular_session_open']:
        warnings.append('Market closed. Refresh premiums in the next session.')
    if ideas and not warnings:
        current=evidence(path,profile,now)
        if any(current.get(s,{}).get('sources')!=selected[s].get('sources') or
               current.get(s,{}).get('facts')!=selected[s].get('facts') for s in top):
            warnings.append('Evidence changed or expired. Re-evaluate the master list.')
    if warnings:ideas=[]
    out=['<section class="panel" id="income-monthly"><div class="panel-title">Monthly Investment Intelligence · Top 10</div>',
         '<p>'+e(profile)+' · NSE cash-covered puts · Current or next month · Minimum 25 calendar DTE · One lot · Research only</p>',
         '<div style="display:flex;gap:8px;flex-wrap:wrap">'+''.join(button(k,t) for k,t in (
             ('master','Evaluate Master Watchlist'),('generate','Generate Monthly Top 10'),
             ('evaluate','Evaluate PE Opportunities'),('refresh','Refresh Live Premiums')))+'</div>']
    out.append('<p>Research '+e(data.get('research_at'))+' · Selection '+e(data.get('selected_at'))+' · Snapshot '+e(data.get('at'))+'</p>')
    if not data:
        out.append('<p>Start with Evaluate Master Watchlist. Import sourced observations below for missing financials. Generate ranks only after reviewing evidence.</p>')
    out.extend('<p class="cash-warning">'+e(w)+'</p>' for w in warnings)
    out.append('<div class="income-pnl-grid">'+''.join('<div class="income-pnl-card"><span>'+label+'</span><strong>'+e(v)+'</strong></div>' for label,v in (
        ('Stocks evaluated',len(rows)),('Top 10 selected',len(top)),('Corrected >25%',sum(r.get('price',{}).get('correction',0)>25 for r in rows)),
        ('Ownership approved',sum(bool(v.get('approved') and v.get('ceiling')) for v in limits.values())),
        ('PE eligible',len(ideas)),('Uncommitted cash',money(cash.get('remaining'))),('Already reserved',money(cash.get('reserve')))))+'</div>')
    out.append('<p>Stock movement · Up to 2 points for a 5% monthly gain and 3 for a 15% yearly gain, scaled from zero. A decline from the 52-week high contributes up to 20 separate points.</p>')
    out.append('<details'+(' open' if rows and not top else '')+'><summary>Master Investment Ranking · '+str(len(limits))+' stocks</summary>')
    master=[]
    for r in rows:
        p=r.get('price',{})
        parts=r.get('parts',{})
        info={k:v for k,v in r.items() if k not in ('price','choice','comparisons')}
        info['Kite daily history']={k:v for k,v in p.items() if k!='sessions'}
        description='<details><summary>'+e(r['symbol'])+'</summary><div style="white-space:normal;max-width:34em">'
        if r.get('error'):
            description+=e(r['error'])
        else:
            description+='<p>'+e(r['reason'])+' · '+e(r['signal'])+'</p>'
            description+='<p>Strengths · '+e(', '.join(r['positives']) or 'No verified positives')+'</p>'
            description+='<p>Risks · '+e(', '.join(r['risks']) or 'Review underlying evidence')+'</p>'
            description+='<p>'+e(r['next_trigger'])+'</p>'
            description+='<p>Fair value '+money(r['fair'])+' · Accumulate near '+money(r['preferred'])+' · Estimated maximum '+money(r['maximum'])+' · Safety '+num(r['safety'])+'%</p>'
            description+='<p>5Y IRR · '+' · '.join(e(k)+' '+num(v['irr'])+'%' for k,v in r['cases'].items())+'</p>'
        description+=detail('Assumptions, sources and dates',info)+'</div></details>'
        master.append([e(r['rank']),description,money(p.get('cmp')),movement(r),money(p.get('high'))]+
            [num(parts.get(k)) for k in ('correction','growth','financial','valuation','moat','future')]+
            [num(r.get('score')),num(r.get('neff')),num(r.get('cases',{}).get('base',{}).get('irr')),e(r['thesis']),
             e(r['decision']),e(r.get('signal','')),detail('Missing inputs',r['error']) if r.get('error') else
             e('STRICT_INVESTMENT_CRITERIA_PASS' if r.get('strict') else 'STRICT_INVESTMENT_CRITERIA_FAIL')])
    out.append(table('Rank|Symbol · details|CMP|Stock movement|52W high|Correction /'+('25' if legacy else '20')+'|Growth /20|Financial /20|Value /15|Moat /10|Future /10|Score /100|Neff|Base IRR %|Thesis|Decision|Signal|Criteria',master) if rows else e(', '.join(sorted(limits))))
    out.append('</details><h3>Monthly Top 10 · Ownership research</h3>')
    active=[]
    for i,s in enumerate(top,1):
        r=selected[s]
        c=r.get('choice',{})
        decision=r.get('pe_error') or ' · '.join(c.get('reasons',[])) or ('PE SELL — ELIGIBLE' if c in ideas else 'Evaluate PE Opportunities')
        active.append([str(i),e(s),num(r.get('score')),movement(r),
                      money(limits.get(s,{}).get('ceiling')),num(c.get('score')),e(decision),
                      detail('Compare strikes',r.get('comparisons',[]))])
    out.append(table('Rank|Symbol|Investment|Stock movement|Approved buy ₹|PE /100|Decision|Action',active) if top else '<p>No active selection. Only qualifying research scores ≥65 can enter.</p>')
    out.append('<h3>Top 3 Cash Covered PE Opportunities</h3>')
    if ideas:
        out.append(table('Rank|Symbol|CMP|Expiry|DTE|Strike|Delta|Bid|Effective buy|Lot|Cash required|Net premium|Monthly yield %|Cushion %|PE /100|Risk status|Action',[
            [str(i),e(c['symbol'])+movement(selected[c['symbol']]),money(c['cmp']),e(c['expiry']),e(c['dte']),money(c['strike']),num(c['delta']),money(c['bid']),
             money(c['effective_entry']),e(c['lot']),money(c['assignment']),money(c['net']),num(c['monthly']),num(c['cushion']),num(c['score']),
             e('UNVALIDATED EDGE' if c['expectancy'] is None else 'Estimated expectancy ₹'+num(c['expectancy'])),('<details><summary>Review assignment &amp; risks</summary><div style="max-width:32em;white-space:normal">'
              +e(f"At assignment take {c['lot']} shares at {money(c['strike'])}. Reserve {money(c['assignment'])}. "
                  f"Effective cost {money(c['effective_entry'])}. Loss at zero {money(c['maximum_loss'])}. "
                  f"Support {money(c['verified_facts']['support'])}, expected move ±{money(c['move'])}. "
                  f"Ranked by PE score among qualifying contracts, then historical edge, proximity to 30 DTE and spread.")
              +detail('Score components, depth and stress',c)+'</div></details>')]
            for i,c in enumerate(ideas,1)]))
    else:out.append('<p>No funded opportunity in this snapshot. Check ownership, technicals, cash and dated evidence.</p>')
    out.append('<small>Snapshot only. Delta is modelled from the bid, not a win probability. A short put can require delivery of the entire lot. The separate manual scanner below uses its own checks.</small>')
    with connect(path) as db:
        enabled=db.execute('SELECT enabled FROM income_monthly_schedule WHERE profile=?',(profile,)).fetchone()
        months=db.execute("SELECT month,payload FROM income_monthly WHERE profile=? AND action='generate' ORDER BY id DESC LIMIT 12",(profile,)).fetchall()
    from json import loads
    out.append('<details><summary>Monthly history &amp; performance</summary>')
    for month,payload in months:
        snap=loads(payload)
        out.append(detail(snap['selected_at'],[{k:r.get(k) for k in ('symbol','monthly_rank','previous','change','score','previous_score','return_since')} for r in snap['rows'] if r['symbol'] in snap['top']]))
    records=performance(path,profile,now)
    if records:
        for month in sorted({r['closed'][:7] for r in records},reverse=True):
            batch=[r for r in records if r['closed'].startswith(month)]
            net=sum(r['net'] for r in batch)
            secured=sum(r['cash'] for r in batch)
            out.append(detail(month,dict(premiums=sum(r['premium'] for r in batch),realised_options=net,
                equity_marks=sum(r['equity_pnl'] for r in batch),assigned=sum(r['assigned'] for r in batch),
                cumulative_secured=secured,net_return_pct=100*net/secured,worst_trade_drawdown_pct=max(r['drawdown_pct'] for r in batch))))
    else:out.append('<p>UNVALIDATED EDGE · No verified outcome history.</p>')
    out.append('</details><details><summary>Research data, settings &amp; monthly schedule</summary>')
    out.append('<label><input type="checkbox" name="monthly_auto" value="yes" '+('checked' if enabled and enabled[0] else '')+'> Generate on the first trading day after 10 AM IST, while the scheduler is running</label>'+button('schedule','Save schedule'))
    out.append('<p>Combined exposure limits, including current holdings and obligations. These also apply to the INCOME cash scanner.</p>')
    for k in ('stock_cap_pct','sector_cap_pct'):
        out.append('<label>'+e(k)+'<input type="number" min="0" max="100" step="any" name="monthly_'+k+'" value="'+e(config[k])+'"></label>')
    out.append(button('limits','Save exposure limits'))
    out.append('<p>Import verified Investing observations as CSV, one row per metric. Use NSE symbols without prefix, verified ISIN, industry sector, ISO dates, timezone-aware fetched_at, confidence ≥80 and VERIFIED status. Include specific qualitative evidence in source. Financial periods ≤180 days, refresh ≤90 days.</p>')
    fields=CORE+LENDER+INDUSTRIAL+EVENTS+['activation','sector_drawdown','sector_breakdown']
    template=','.join(Observation.__dataclass_fields__)+'\n'
    template+='\n'.join(f',,NSE,,{k},,{unit(k)},,,,,,' for k in fields)
    out.append('<a download="income-evidence.csv" href="data:text/csv;charset=utf-8,'+quote(template)+'">Download blank metric template</a> · Copy per stock and remove inapplicable rows. Each qualitative source should explain its points.')
    out.append(detail('CSV columns and required metrics',dict(columns=','.join(Observation.__dataclass_fields__),common=CORE,
        lenders=LENDER,other=INDUSTRIAL,moat_max=MOAT,future_max=FUTURE,thesis=dict(enumerate(THESIS)),correction_reason=dict(enumerate(CAUSE)),
        flags='0 false / 1 true · lender, adjusted_history, consistent_guidance, governance_clear, hard_risk, alm_clear, funding_stable, sector_breakdown',
        units='Growth, returns, dividend, dilution, pledge, CFO/PAT and *_pct in percent. Multiples and leverage in ratio. Market cap in INR crore. EPS in INR.',
        pe=EVENTS+['sector_breakdown','activation (new F&O)'],dates='YYYYMMDD for activation and events_through. Verify ban, results, corporate actions and physical settlement through expiry. Refresh events and ban daily.')))
    out.append('<textarea name="monthly_input" rows="4" style="width:100%" placeholder="Verified observations CSV or realised outcomes JSON"></textarea><label><input type="checkbox" name="monthly_verified" value="yes"> I verified identity, sources, adjustments and risk flags</label>'+button('import','Import research CSV'))
    out.append(detail('Optional outcomes JSON array · fields per closed trade','reference, source, symbol, closed (ISO), assigned (boolean), marked (ISO 30 calendar days after assignment if assigned), premium, exit_cost, fees, slippage, cash, equity_pnl (assignment mark versus strike), drawdown_pct, delta, dte, correction, regime'))
    out.append(button('outcomes','Import verified outcomes')+'</details></section>')
    return ''.join(out)

