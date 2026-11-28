"""AgenticDhan setup page. Does not authorize or submit broker orders."""
from html import escape


def render_page(account, config, message='', navigation=None, monitor_status=None, entry_status=None, positions=None):
    from agentic_dhan_smart_ui import monitor
    smart_monitor=monitor(config,entry_status)
    entry_status=entry_status or {}
    monitor_status=monitor_status or {}
    from nifty_options_engine.ui import desk_header
    header=desk_header(account,navigation or [('home','Home'),('trade','TRADE'),('agentic-dhan','AgenticDhan'),('kite-setup','Kite Setup')],active_tab='agentic-dhan')
    from agentic_dhan_workflow_ui import render_workflow, STYLE
    workflow=render_workflow(account,config,message,entry_status,monitor_status,positions,smart_monitor)
    return f'''<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>AgenticDhan</title>
<style>body{{font:15px system-ui;background:#eff7f8;color:#183444;margin:0;padding:24px}}main{{max-width:1000px;margin:auto}}section{{background:white;padding:20px;border:1px solid #cce2e5;border-radius:12px;margin:16px 0}}nav,a{{color:#076c73}}input,button{{font:inherit;padding:10px;border:1px solid #9bbdc3;border-radius:7px}}button{{background:#086e75;color:white}}button:disabled{{background:#70858b}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}}small{{display:block;color:#536b79}}h1{{margin-bottom:4px}}.desk-header{{background:linear-gradient(120deg,#0f2942,#0f766e);color:white;border-radius:16px;padding:20px;margin:0 auto 16px;max-width:1400px}}.desk-header-inner{{display:grid;grid-template-columns:2fr 1fr;gap:10px}}.desk-brand{{display:flex;gap:14px;align-items:center}}.desk-mark{{font-size:24px;font-weight:bold}}.desk-brand h1{{margin:0}}.desk-profile{{font-size:13px}}.desk-blessing,.desk-quote{{text-align:right}}main{{max-width:1400px}}.desk-tabs{{display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:6px;padding:8px;border:1px solid #bde8e3;border-radius:16px;background:#f2fdff}}.desk-tab{{display:flex;align-items:center;justify-content:center;text-align:center;padding:10px 5px;border:1px solid #b8d7e2;border-radius:12px;background:linear-gradient(135deg,#e0f2fe,#ecfeff);color:#0f3b65;font-size:12px;font-weight:800;text-decoration:none;overflow-wrap:anywhere}}.desk-tab.active{{background:linear-gradient(135deg,#0f4c5c,#0f766e);color:white}}@media(max-width:1100px){{.desk-tabs{{grid-template-columns:repeat(5,minmax(0,1fr))}}}}@media(max-width:650px){{body{{padding:10px}}.desk-tabs{{grid-template-columns:repeat(3,minmax(0,1fr))}}.desk-header-inner{{grid-template-columns:1fr}}.desk-blessing,.desk-quote{{display:none}}}}{STYLE}</style></head>
<body>{header}{workflow}</main>{'<script>setTimeout(()=>{if(!document.querySelector("input:checked")&&!document.querySelector("details[open] input:focus"))location.replace("/agentic-dhan");},60000);</script>' if config.get('monitor_enabled') else ''}</body></html>'''.encode('utf-8')


def setup_section(account, configs):
    import json
    e=lambda value:escape(str(value),quote=True)
    from agentic_dhan_config import policy
    current=configs.get(account) or {}
    cfg=policy(current)
    from agentic_dhan_smart_ui import configuration
    smart_fields=configuration(current)
    fields=''.join(f'<label>{e(label)}<input type="number" name="agentic_{key}" id="agentic-{key}" min="{minimum}" max="{maximum}" step="{step}" required value="{e(cfg[key])}"></label>' for key,label,minimum,maximum,step in [('roundtrip_cost_reserve_inr','Estimated round-trip cost reserve (₹)',1,1000000,1),('day_one_target_pct','Day 1 net profit target (%)',.01,100,.01),('later_target_pct','Day 2 onwards net profit target (%)',.01,100,.01),('max_holding_days','Maximum holding period (trading days)',1,60,1)])
    fields+='<label>Intraday loss limit<select name="agentic_loss_limit_pct" id="agentic-loss_limit_pct">'+''.join(f'<option value="{n}" '+('selected' if cfg['loss_limit_pct']==n else '')+f'>{n}%</option>' for n in (5,10))+'</select></label>'
    data=e(json.dumps(configs,allow_nan=False))
    return f'''<section class="panel" id="agentic-profile-settings" data-agent-profiles="{data}"><div class="panel-title">AgenticDhan · Profile configuration</div>
<input type="hidden" name="agentic_settings_present" value="yes">
<label><input type="checkbox" name="agentic_profile_enabled" id="agentic-profile-enabled" value="yes" {'checked' if current.get('profile_enabled') else ''}> Enable AgenticDhan for this Kite profile</label>
<label>Maximum deployed capital (₹)<input type="number" name="agentic_capital_limit" id="agentic-capital-limit" min="1" step="1" value="{e(current.get('capital_limit') or '')}"></label>
{fields}{smart_fields}<p class="status">Existing position exit policy: Loss threshold applies throughout the session; mandatory final-day exit starts at 15:00 IST. Targets are total net return on frozen deployed capital, not daily compounded profit.</p>
<p class="status">Saved with Save Kite Setup for the selected profile. Enabling adds its tab; it does not start the agent or enable LIVE orders.</p></section>
<script>(()=>{{const select=document.getElementById('kite-profile-select'),box=document.getElementById('agentic-profile-enabled'),capital=document.getElementById('agentic-capital-limit'),section=document.getElementById('agentic-profile-settings');const profiles=JSON.parse(section.dataset.agentProfiles);function sync(){{const row=profiles[select.value]||{{}};box.checked=row.profile_enabled===true;document.getElementById('agentic-smart-entry-enabled').checked=row.smart_entry_enabled===true;document.getElementById('agentic-smart-reversal-enabled').checked=row.smart_reversal_enabled===true;capital.value=row.capital_limit||'';capital.required=box.checked;for(const [key,fallback] of Object.entries({{roundtrip_cost_reserve_inr:500,day_one_target_pct:1,later_target_pct:2,loss_limit_pct:5,max_holding_days:5,smart_entry_start:'10:00',smart_entry_end:'11:15',smart_entry_min_score:80,smart_entry_holding_days:5,smart_entry_target_pct:10}})){{document.getElementById('agentic-'+key).value=row[key]??fallback;}}}}select.addEventListener('change',sync);box.addEventListener('change',()=>{{capital.required=box.checked;const tab=document.querySelector('input[name="profile_visible_tabs"][value="agentic-dhan"]');if(box.checked&&tab)tab.checked=true;}});sync();}})();</script>'''
