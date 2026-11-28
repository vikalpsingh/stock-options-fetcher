"""Presentation-only AgenticDhan workflow. Existing endpoints remain authoritative."""
from html import escape


def render_workflow(account, config, message, entry, monitor, positions, smart_monitor):
    e=lambda value:escape(str(value),quote=True)
    positions=[p for p in (positions or []) if p.get('account')==account and p.get('mode')=='PAPER']
    active=[p for p in positions if p.get('state')!='CLOSED']
    closed=[p for p in positions if p.get('state')=='CLOSED']
    active_states={p.get('state') for p in active}
    recovery=bool(active_states & {'RECONCILIATION_REQUIRED','REVIEW_REQUIRED','FAILED_SAFE'})
    status=entry.get('status') or 'NOT EVALUATED'
    running=config.get('enabled');monitoring=config.get('monitor_enabled')
    def table(rows):
        if not rows:return '<p class="empty">No registered positions in this stage.</p>'
        body=''.join(f'<tr><td>{e(p.get("execution_id","Unknown"))}</td><td>{e(p.get("state","UNKNOWN"))}</td><td>{e(p.get("opened_at","Unknown"))}</td><td>₹{e(p.get("initial_capital","Unknown"))}</td><td>PAPER</td></tr>' for p in rows)
        return '<div class="table-scroll"><table><thead><tr><th>Execution</th><th>Last recorded state</th><th>Opened</th><th>Allocated capital</th><th>Mode</th></tr></thead><tbody>'+body+'</tbody></table></div>'
    steps=[('smart-entry','1','Smart Entry','Research · '+str(status)),
           ('entry-execution','2','Take position','New entry disabled'),
           ('position-monitor','3','Monitor position',str(len(active))+' registered open'),
           ('exit-execution','4','Close position','Review required' if recovery else 'Short first · hedge second')]
    strip=''.join(f'<a href="#{key}"><span>{number}</span><div><b>{label}</b><small>{e(detail)}</small></div></a>' for key,number,label,detail in steps)
    notice=f'<p class="notice" role="status">{e(message)}</p>' if message else ''
    next_action=('Review unresolved executions before further action.' if recovery else
                 'Existing positions: monitor recorded fills and exit status below.' if active else
                 'Enable Smart Entry research in Kite Setup, then start the scheduler.' if not config.get('smart_entry_enabled') else
                 'Start the scheduler to evaluate candidates.' if not running else
                 'Review candidate confirmation and blockers in stage 1. New entries remain disabled.')
    return f'''<header class="workflow-title"><div><h1>AgenticDhan</h1><p>Find a setup → Enter protected → Monitor the pair → Close safely</p></div><a href="/kite-setup">Profile &amp; risk settings ↗</a></header>
{notice}<section class="control-panel" aria-label="AgenticDhan scheduler controls">
<div class="control-summary"><div><small>Account / execution</small><b>{e(account)} · PAPER</b></div><div><small>Scheduler switch</small><b>{'STARTED' if running else 'STOPPED'}</b></div><div><small>Position monitor switch</small><b>{'STARTED' if monitoring else 'STOPPED'}</b></div><div><small>Maximum deployed capital</small><b>₹{e(config.get('capital_limit') or 'Not configured')}</b></div></div>
<div class="control-actions"><form method="post" action="/agentic-dhan/scheduler/start"><label><input type="checkbox" name="acknowledged" value="yes" required> Start read-only research and existing PAPER position monitoring.</label><button {'disabled' if running else ''}>START scheduler · PAPER</button></form><form method="post" action="/agentic-dhan/scheduler/stop"><button class="danger">STOP scheduler &amp; monitor</button></form><a href="/agentic-dhan">Refresh status</a></div>
<p class="warning"><b>New entry orders are disabled.</b> READY is a research result; no new entry orders are sent. LIVE entry remains disabled. LIVE orders are disabled. Stop does not cancel pending orders; they can still fill. Global scheduler master must be enabled.</p>
<p><b>Next action:</b> {next_action}</p></section>
<nav class="workflow-steps" aria-label="Trading workflow">{strip}</nav>
<section id="smart-entry" class="workflow-stage"><h2><span class="step">1</span> Smart Entry</h2><p>Observe the opening, validate the setup, then rank confirmed TRADE opportunities. No fixed-time order submission.</p>
<div class="schedule"><span>09:15–09:30 · Observe</span><span>09:30–09:50 · Preparation pending</span><span>09:50 · Validate candidates</span><span>{e(config.get('smart_entry_start','10:00'))}–{e(config.get('smart_entry_end','11:15'))} · Evaluate every 5 min</span></div>
<p><b>Latest decision: {e(status)}</b> · Evaluated: {e(entry.get('day') or 'Not yet')}</p>
<details open><summary>Candidate, risk checks &amp; intraday chart</summary>{smart_monitor}</details></section>
<section id="entry-execution" class="workflow-stage"><h2><span class="step">2</span> Take a protected position</h2><p class="warning"><b>NOT ACTIVE — automatic entry remains disabled.</b> The following is the required execution sequence, not completed work.</p>
<ol class="sequence"><li>Approve fresh risk, capital and complete-pair economics.</li><li>Register the pair and submit the protective BUY.</li><li>Confirm actual BUY fills; then SELL only the covered quantity.</li><li>Reconcile both legs before position monitoring.</li></ol>
<p>New Smart Entry target: {e(config.get('smart_entry_target_pct',10))}% of allocated capital · maximum planned horizon {e(config.get('smart_entry_holding_days',5))} trading days. An unattainable target blocks readiness.</p>
<p>Pending dependencies: verified event coverage, portfolio allocations, closing handoff and replay validation. Existing pending PAPER entries use their established recovery workflow.</p></section>
<section id="position-monitor" class="workflow-stage"><h2><span class="step">3</span> Monitor registered positions <small>{len(active)} open / unresolved</small></h2>
<p>Existing PAPER positions only · exchange hours 09:10–15:40 IST · every minute. Last check: <b>{e(monitor.get('minute') or 'Not run')}</b> · {e(monitor.get('status') or 'NOT RUN')}</p>
{table(active)}<p>State is last recorded, not a fresh broker reconciliation. Actual fills and P&amp;L are available in <a href="/trade/execution">TRADE → EXECUTION</a>; unavailable values are not shown as zero.</p>
<details><summary>Independent PAPER monitor controls</summary><p>Use these to monitor existing positions without starting Smart Entry research.</p><div class="control-actions"><form method="post" action="/agentic-dhan/monitor/start"><label><input type="checkbox" name="acknowledged" value="yes" required> Authorise simulated short-first exits under the saved target/loss policy.</label><button>Start PAPER monitor</button></form><form method="post" action="/agentic-dhan/monitor/stop"><button class="danger">Stop monitor</button></form></div></details>
</section><section id="exit-execution" class="workflow-stage"><h2><span class="step">4</span> Close the complete pair</h2>
<p>{'Action required: reconcile the unresolved execution.' if recovery else 'Closing progresses only from confirmed fills; an order ID is not a completed exit.'}</p>
<ol class="sequence"><li>Check the pair’s net target or loss/time exit trigger.</li><li>BUY back the short CE/PE first.</li><li>Confirm short fills, then SELL only the released hedge quantity.</li><li>Reconcile residual positions and realised P&amp;L; mark CLOSED only when verified.</li></ol>
<details><summary>Existing PAPER position policy &amp; diagnostics</summary><p>This existing-position policy is separate from the proposed Smart Entry capital target.</p><div class="grid"><div><b>{e(config.get('day_one_target_pct',1))}% / {e(config.get('later_target_pct',2))}%</b><small>Day 1 / later total net capital target</small></div><div><b>{e(config.get('loss_limit_pct',5))}%</b><small>Intraday loss limit</small></div><div><b>Day {e(config.get('max_holding_days',5))} · 15:00 IST</b><small>Mandatory final-day exit</small></div></div><p>Fresh executable quotes determine LIMIT orders; CMP is not a guaranteed fill.</p><pre>{e(monitor.get('detail') or 'No monitoring diagnostics recorded.')}</pre></details>
<details><summary>Closed history · {len(closed)} recorded</summary>{table(closed)}</details></section>'''


STYLE='''
.workflow-title{display:flex;justify-content:space-between;align-items:center;gap:16px;margin:18px 0}.workflow-title p{margin:6px 0;color:#526777}
.control-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px}.control-actions{display:flex;flex-wrap:wrap;gap:12px;align-items:end;margin:16px 0}.control-actions form{display:flex;flex-wrap:wrap;gap:10px;align-items:center}.control-actions label{max-width:450px;font-size:13px}.danger{background:#a83232}.warning{padding:12px;background:#fff8e9;border-left:3px solid #d29824;border-radius:6px}.notice{padding:12px;background:#e0f5ed}.workflow-steps{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}.workflow-steps a{display:flex;gap:10px;align-items:center;padding:14px;background:white;border:1px solid #bddbdc;border-radius:10px;text-decoration:none;min-width:0}.workflow-steps span,.step{display:inline-grid;place-items:center;min-width:28px;height:28px;background:#e4f5f3;color:#096b65;border-radius:50%;font-size:14px}.workflow-stage{scroll-margin-top:12px}.workflow-stage h2{margin:0 0 12px}.workflow-stage h2 small{display:inline;font-size:13px;font-weight:400}.schedule{display:flex;flex-wrap:wrap;gap:8px}.schedule span{background:#eff5f9;padding:8px;border-radius:6px;font-size:12px}.sequence{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:22px;padding-left:22px;line-height:1.5}details{margin-top:16px}summary{cursor:pointer;font-weight:650;padding:10px 0;color:#166c72}.table-scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:11px;border-bottom:1px solid #e2eded;overflow-wrap:anywhere}th{background:#f3f8fa}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}.empty{padding:14px;background:#f6f9fa;border-radius:6px}a:focus-visible,button:focus-visible,summary:focus-visible{outline:3px solid #3189bd;outline-offset:3px}
@media(max-width:850px){.workflow-steps,.control-summary,.sequence{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:550px){.workflow-title{align-items:start;flex-direction:column}.workflow-steps,.sequence{grid-template-columns:1fr}.control-actions,.control-actions form{align-items:stretch;flex-direction:column;width:100%}.control-actions button{width:100%}section{padding:14px}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}.grid>div{min-width:0;overflow-wrap:anywhere}}
'''
