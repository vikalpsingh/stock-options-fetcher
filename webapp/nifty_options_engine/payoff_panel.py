"""Read-only NIFTY position summaries, grouped independently of ticket ownership."""
import json
from .payoff_selection import snapshot, balance
from hashlib import sha256
from html import escape
from math import inf
from app_time import is_quote_fresh
from .position_payoff import analyze, groups, num, contribution
from .payoff_chart import chart, STYLE, SCRIPT


def fmt(v):
    return 'Unknown' if v is None else 'Unlimited' if v==inf else f'{v:,.2f}'


def cash(v):
    return fmt(v) if v is None or v==inf else '₹'+fmt(v)


def interval(a,b):
    return fmt(a) if a==b else fmt(a)+' – '+('∞' if b==inf else fmt(b))


def payoff_key(account,expiry):
    return sha256(str((account,expiry)).encode()).hexdigest()[:24]


def panels(rows,context,config,*,defer_script=False):
    out = [STYLE]
    spot = num(context.get('spot'))
    if not spot or spot<=0: spot=None
    quotes = context['quotes']
    for (account,expiry),legs in sorted(groups(rows).items()):
        key=payoff_key(account,expiry)
        encoded=escape(json.dumps(snapshot(legs,context),default=str),quote=True)
        out.append(f'<details data-snapshot="{encoded}" class="pf" data-match-expiry="{escape(expiry)}" data-key="{key}">')
        out.append(_view(account,expiry,legs,context,config,spot,quotes))
        out.append('</details>')
        for kind in ('PE','CE'):
            wing=[r for r in legs if r.get('option_type')==kind]
            if wing and len(wing)<len(legs):
                out.append(f'<template data-wing="{kind}" data-owner="{key}">')
                out.append(_view(account,expiry,wing,context,config,spot,quotes))
                out.append('</template>')
    return ''.join(out) + ('' if defer_script else SCRIPT)


def _view(account,expiry,legs,context,config,spot,quotes):
    # Selecting a whole side retains every same-type hedge allocation.
    out=[]
    if not expiry or any(not r.get('strike') or r['strike']<=0 or r.get('option_type') not in ('PE','CE') for r in legs):
        out.append('<summary class="warn">Incomplete contract metadata · payoff unavailable</summary>')
        return out[0]
    d=analyze(legs,spot)
    warnings=[]
    if d['uncovered']: warnings.append(f"Uncovered short {d['uncovered']:g}")
    if d['excess']: warnings.append(f"Excess long {d['excess']:g}")
    if d['suggested']: warnings.append(f"Suggested hedge qty {d['suggested']:g} · verify ownership")
    coverage='No shorts' if d['coverage'] is None else f"{d['coverage']:.1f}% matched"
    if not spot or not is_quote_fresh(quotes.get('NSE:NIFTY 50') or {'timestamp':context.get('spot_timestamp')},120,context['now']):
        warnings.append('CMP stale or missing')
    marks=[]
    for r in legs:
        q=quotes.get('NFO:'+r['tradingsymbol']) or {}
        ltp=num(q.get('last_price'))
        if not ltp or ltp<=0 or not is_quote_fresh(q,120,context['now']):
            if 'Option quotes stale or missing' not in warnings: warnings.append('Option quotes stale or missing')
        elif 'points' in d:
            marks.append((ltp-r['average_price'])*r['quantity'])
    pnl=[num(r.get('pnl')) for r in legs]
    current=sum(pnl) if None not in pnl else sum(marks)+d['realised'] if len(marks)==len(legs) else None
    if current is None: warnings.append('Current P&L unavailable')
    zone='Unknown'
    plot=risk=''
    if 'points' not in d:
        warnings.append('Entry premium or realised P&L unavailable')
    else:
        zone=', '.join(interval(*z) for z in d['zones']) if d['peak']>0 else 'No positive payoff'
        if d['peak']==inf: zone='Unbounded upside'
        if d['loss']==inf: warnings.append('Unlimited upside loss')
        cap=num(config.get('max_basket_loss_inr') or config.get('max_total_nifty_defined_loss_inr'))
        if cap and d['loss']>cap: warnings.append('Expiry loss exceeds '+cash(cap)+' cap')
        limit=num(config.get('max_loss_per_lot') or config.get('max_loss_per_lot_inr'))
        lots=max((abs(r['quantity'])/r['lot_size'] for r in legs if r.get('lot_size')),default=0)
        if limit and lots and d['loss']>lots*limit: warnings.append('Per-lot loss limit exceeded')
        if spot and any(abs(k-spot)<=spot*.005 for k in d['roots']): warnings.append('Within 0.5% of breakeven')
        if spot and d['realised']+sum(contribution(r,spot) for r in legs)<0: warnings.append('CMP in expiry loss region')
        distances={'PE':[],'CE':[]}
        for kind,k,dist in d['distances']:
            distances[kind].append(f'{k:g}: {dist:+,.1f} pts ({100*dist/spot:+.2f}%)')
            if dist<=0: warnings.append(f'CMP at or beyond {k:g} {kind}')
        capture=f"{100*current/d['credit']:.1f}%" if current is not None and d['credit']>0 else 'N/A'
        metrics=[('Max profit',cash(max(0,d['peak']))),('Max loss',cash(d['loss'])),('Net credit',cash(d['credit'])),
                 ('Profit captured',capture),('PE distance',' · '.join(distances['PE']) or '—'),
                 ('CE distance',' · '.join(distances['CE']) or '—'),('Hedge coverage',coverage)]
        plot=chart(d,legs,spot,wide=True)
        risk='<div class="pf-grid">'+''.join(f'<span>{k}<b>{v}</b></span>' for k,v in metrics)+'</div>'
        risk+='<b>Breakevens</b> · '+(' · '.join(fmt(k)+(f' ({k-spot:+,.1f} pts)' if spot else '') for k in d['roots']) or 'None')
        risk+='<details><summary>Payoff assumptions and flat regions</summary><p>Flat regions: '+(' · '.join(interval(a,b)+' at '+cash(v) for a,b,v in d['flats']) or 'None')+'</p>'
        risk+='<small>Before fees · Includes reported realised P&amp;L '+cash(d['realised'])+' · Capture uses net credit. Negative distance means the short strike was crossed.</small></details>'
    summary=[str(account or 'Account unavailable'),expiry,d['strategy'],'P&L '+cash(current),'Max profit zone '+zone,'CMP '+fmt(spot),coverage]
    out.append('<summary>'+''.join('<span>'+escape(t)+'</span>' for t in summary))
    if warnings: out.append('<strong class="warn">'+escape(' · '.join(warnings))+'</strong>')
    proposal={}
    advice=escape(balance(legs,d,context,spot,proposal=proposal))
    body=f'<div style="background:#eef6f8;padding:6px;margin:3px 0"><b>{escape(expiry)} · Balance review · selected legs</b><p>{advice}</p><small>Strike symmetry only, not delta neutrality. India VIX is an annualised proxy scaled by √(days/365). Indicative levels, not verified orders.</small></div>'
    if proposal:
        encoded=escape(json.dumps(proposal),quote=True)
        body+=f'<button type="button" data-balance="{encoded}">Preview suggested {proposal["side"]} pair at CMP</button><div class="balance-result" aria-live="polite"></div>'
    if risk:
        plot+=f'<div class="pf-risk"><b>{escape(expiry)} · Expiry risk</b> · Before fees{risk}</div>'
    out.append('</summary>'+plot+'<div class="pf-analysis">'+body+'</div>')
    return ''.join(out)
