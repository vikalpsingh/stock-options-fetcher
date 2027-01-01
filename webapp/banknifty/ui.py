"""Compact workspace on the existing authenticated Income Desk server."""
from html import escape
from pathlib import Path


from .index_spec import BANK, PLUS

from desk_theme import STYLE as DESK_STYLE, masthead, navigation_links


def candle_script():
    return Path(__file__).with_name('candle_range.js').read_text(encoding='utf8')


def refresh_script(now=None):
    from datetime import datetime, timedelta
    import json
    from nifty_options_engine.market_session import IST, get_nse_market_session
    today = now or datetime.now(IST)
    windows = []
    for offset in range(8):
        session = get_nse_market_session(today + timedelta(days=offset))
        if session['open_time'] and session['close_time']:
            windows.append([int(datetime.fromisoformat(session['session_date']+'T'+session[key])
                                .replace(tzinfo=IST).timestamp()*1000)
                            for key in ('open_time', 'close_time')])
    script = Path(__file__).with_name('session_refresh.js').read_text(encoding='utf8')
    return script.replace('/* session windows */[]', json.dumps(windows))


def render(navigation,account,desk=BANK,*,setup_test=False):
    from chart_ui import trading_panel
    nav = navigation_links(navigation, desk.route)
    gaps=''.join(f'<option value="{gap}"{" selected" if gap==desk.gap else ""}>{gap} points</option>' for gap in desk.gaps)
    page=PAGE.replace('@GAPS@',gaps).replace('BANKNIFTY',desk.title)
    if desk in (BANK,PLUS):
        page=page.replace('2 years</option>','2 years</option><option value="3">3 years</option><option value="5">5 years</option>',1)
        page=page.replace('4 weeks · 20 sessions</option>','4 weeks · 20 sessions</option><option value="5">5 sessions</option><option value="15">15 sessions</option><option value="0">To expiry</option>',1)
        page=page.replace('<option>80</option>','<option>80</option><option>85</option>',1)
        page=page.replace('</style>',Path(__file__).with_name('workspace.css').read_text(encoding='utf8')+'</style>',1)
        page=page.replace('@APP@','@APP@\n'+Path(__file__).with_name('workspace.js').read_text(encoding='utf8'))
        advanced=''.join(f'<label>{side} {label}<select id="{side.lower()}_{key}"><option value="0">Use shared</option>'+
            ''.join(f'<option>{v}</option>' for v in values)+'</select></label>'
            for side in ('PE','CE') for key,label,values in [('otm','OTM %',range(3,9)),('gap','gap',desk.gaps)])
        page=page.replace('<option value="3">3</option></select></label></div>',
                          '<option value="3">3</option><option value="4">4</option></select></label></div>',1)
        page=page.replace(f'<h3>{desk.title} strategy &amp; risk configuration</h3>',"""
          <h3>Iron Condor · Strategy &amp; risk</h3>
          <div class="row"><label>Optimizer<select id="optimizer"><option>BALANCED</option><option>CONSERVATIVE</option><option value="HIGHER_CREDIT">HIGHER CREDIT</option></select></label>
          <button id="generateCondor">Generate Iron Condor</button><button class="light" id="resetCondor">Reset defaults</button>
          <small>More than 20 trading sessions · 45 calendar days maximum for entry · ₹10,000 per lot and ₹25,000 total hard ceilings</small></div>
          <details><summary>Independent wings and delta balance</summary><div class="grid">"""+advanced+"""
          <label>Preferred |Δ| difference<input id="imbalance" type="number" min="0" max="1" step="0.01" value="0.05"></label></div></details>""")
    if desk==BANK:
        from execution_presentation import render_discipline_cards
        page=page.replace('BANKNIFTY Trading','BANKNIFTY')
        page=page.replace('</style>',Path(__file__).with_name('income.css').read_text(encoding='utf8')+'</style>',1)
        start=page.index('<section><div class="row"><h2>BANKNIFTY Open Positions')
        end=page.index('</section>',start)+len('</section>')
        page=page[:start]+page[end:]
        dashboard=Path(__file__).with_name('status.html').read_text(encoding='utf8')
        def risk_asset(ext):
            return Path(__file__).with_name('market_risk.'+ext).read_text(encoding='utf-8-sig')
        page=page.replace('</style>',risk_asset('css')+'</style>',1)
        page=page.replace('</style>',Path(__file__).with_name('positions.css').read_text(encoding='utf8')+'</style>',1)
        tabs='''<div class="row" id="bankTabs" role="group" aria-label="BANKNIFTY views">
          <button id="bankTradeTab" aria-controls="bankTrading" aria-pressed="true">TRADE</button>
          <button id="bankMarketTab" aria-controls="bankMarket" aria-pressed="false">MARKET RISK</button>
          <button id="bankPnlTab" aria-controls="bankPnl" aria-pressed="false">POSITIONS</button>
          <button id="bankHistoryTab" aria-controls="bankHistory" aria-pressed="false">HISTORY</button>
          <button id="bankSettingsTab" aria-expanded="false" aria-controls="bankSettings">Settings</button></div>
          <div id="bankSettings" hidden>
          <button id="bankLogsTab" aria-controls="bankLogs" aria-pressed="false">Kite-logs</button></div>
          <div id="bankLogs" hidden><section>
          <div class="row"><h3>BANKNIFTY · Kite requests &amp; responses</h3>
          <button id="refreshLogs">Refresh logs</button>
          <label><input type="checkbox" id="ordersOnly"> Orders and app decisions only</label></div>
          <p>Latest 300 events for this profile in this server process. Restart clears history.
          Request summaries exclude credentials and account identifiers. An acknowledgement does not confirm a fill.</p>
          <p id="logStatus" role="status"></p><div id="logRows"></div>
          </section></div>'''+risk_asset('html')
        page=page.replace('<section aria-label="Scheduled basket checks">',
            tabs+'<div id="bankPnl" hidden>'+dashboard+'</div><div id="bankTrading"><section aria-label="Scheduled basket checks">')
        page=page.replace('<dialog id="ticket">','</div><dialog id="ticket">')
        page=page.replace('</aside>','<details><summary>My codes · trading discipline</summary>'+render_discipline_cards()+'</details></aside>',1)
        page=page.replace('@APP@','@APP@\n'+Path(__file__).with_name('status.js').read_text(encoding='utf8')+'\n'+risk_asset('js'))
        page=page.replace('<section aria-label="Scheduled basket checks">','''<section aria-label="BANKNIFTY entry controls">
          <div class="row"><strong>Four-leg entry</strong>
          <label><input id="pauseManual" type="checkbox" disabled autocomplete="off"> Pause new manual entries</label>
          <label><input id="autoEntry" type="checkbox" disabled autocomplete="off"> Automatic entry · disabled</label>
          <label>Auto baskets per trading day <select id="dailyAutoLimit" disabled autocomplete="off">
          <option value="0">0</option><option value="1" selected>1</option></select></label></div>
          <small id="entryStatus" role="status">Checking entry settings…</small>
          <small>One basket includes all four legs. Saving a limit never starts trading. Exits and existing orders are unaffected.</small>
          </section><section aria-label="Scheduled basket checks">''')
        page=page.replace('<div id="bestBasket"', '''<label><input type="checkbox" id="serialEntry" autocomplete="off">
          Optimize four-leg order sequence</label>
          <p class="note">One LIMIT at a time. The first protected spread may fill before the second hedge.
          Keep the page open. A partial entry may need manual closure. Optimized orders use fixed prices.</p><div id="bestBasket"''')
        page=page.replace('<div id="bestBasket"', '<div id="premiumChoices" hidden></div><div id="bestBasket"')
        page=page.replace('</style>', """
          #bankTabs{margin:10px 0}
          #bankTabs button[aria-pressed=false]{background:white;color:#145668;border:1px solid #b3d4d9}
          #bankPnl:not([hidden]){display:flex;flex-direction:column}
          #bankManagement{order:-1}
          #bankManagement :is(label,select){min-width:0;max-width:100%}
          #bankManagement{overflow-wrap:anywhere}
          #bnLoading:not([hidden]){position:fixed;bottom:calc(18px + env(safe-area-inset-bottom,0px));left:50%;
            transform:translateX(-50%);z-index:1000;display:flex;align-items:center;gap:10px;
            width:max-content;max-width:90vw;box-sizing:border-box;border-radius:24px;padding:10px 17px;
            background:#103549;color:#fff;border:1px solid #42737b;box-shadow:0 4px 18px #08263533;
            font-size:14px;font-weight:600;pointer-events:none}
          #bnLoading::before{content:'';flex:none;width:15px;height:15px;border-radius:50%;
            border:2px solid #ffffff55;border-top-color:#65f0cd;animation:bnSpin .8s linear infinite}
          @keyframes bnSpin{to{transform:rotate(360deg)}}
          @media(prefers-reduced-motion:reduce){#bnLoading::before{animation:none}}
        </style>""").replace('<nav>@NAV@</nav>',
            '<div id="bnLoading" role="status" aria-live="polite" aria-atomic="true">Loading BANKNIFTY…</div><nav>@NAV@</nav>')
        page=page.replace('<button id="generateCondor">','''<label>Balanced hedge widths<select id="width_mode">
          <option value="AUTO">Auto · 100–900 points</option><option value="FIXED">Fixed · use selected gap</option></select></label>
          <small>Auto compares PE and CE widths independently for maximum net premium. Separate wing settings lock that side.</small>
          <button id="generateCondor">''')
    if desk==PLUS:
        from nifty_options_engine.payoff_chart import STYLE
        anchor='<h3 id="modeHeading">'
        page=page.replace('</head>',STYLE+'</head>').replace(anchor,"""
        <div class="row"><h3>All Kite NIFTY options · Expiry payoff</h3>
        <label>Position expiry<select id="kiteExpiry" disabled></select></label></div>
        <small>Real account positions including manual trades, even in PAPER mode · Options only · Before fees · Refreshes every 30 seconds</small>
        <div id="kiteAsOf" role="status"></div><div id="kiteCurve"></div>
        """+anchor)
        page=page.replace('@APP@','@APP@\n'+Path(__file__).with_name('plus_positions.js').read_text(encoding='utf8'))
        page=page.replace('<option value="5">5 sessions', '<option value="3">3 sessions</option><option value="5">5 sessions')
        page=page.replace('<option value="5" selected>5%</option>','<option value="5">5%</option>').replace('<option value="4">4%</option>','<option value="4" selected>4%</option>')
        page=page.replace('id="target" type="number" value="35"','id="target" type="number" value="55"')
        page=page.replace('Iron Condor · Strategy &amp; risk','Balanced Iron Condor · Configuration')
        page=page.replace('Generate Iron Condor','Generate Balanced Iron Condor').replace('Reset defaults','Reset configuration')
        page=page.replace('More than 20 trading sessions · 45 calendar days maximum for entry','Prefer 21–35 calendar days · entry requires 20–45 days')
        page=page.replace('<select id="strategy">','<select id="strategy"><option value="BALANCED_IRON_CONDOR">Balanced Iron Condor</option>')
        page=page.replace('<select id="basis">','<select id="basis"><option value="PCT_MAX_NET">Max net profit captured %</option><option value="EARLY_EXIT_REALIZED_NET_PROFIT">Early exit · net ₹</option><option value="MAX_NET_EXPIRY_PROFIT_TARGET">Maximum net expiry profit · ₹</option><option value="PERCENT_GROSS_CREDIT_CAPTURED">Gross credit captured %</option>')
        page=page.replace('<label>Preferred |Δ| difference',"""
          <label>Positional exit · DTE<select id="exit_days"><option>7</option><option>10</option><option>14</option></select></label>
          <label>Intraday exit · minutes before close<select id="exit_minutes"><option>20</option><option>30</option><option>45</option><option>60</option></select></label>
          <label>Hedge widths<select id="width_mode"><option>FIXED</option><option>AUTO</option></select></label>
          <label>Minimum net credit ₹<input type="number" min="0" value="0" id="min_credit"></label>
          <label>Preferred capture %<input id="capture" type="number" min="1" max="100" value="60"></label>
          <label>Conservative min |Δ|<input type="number" step=".01" value=".08" id="cons_min"></label>
          <label>Conservative max |Δ|<input type="number" step=".01" value=".14" id="cons_max"></label>
          <label>Higher credit min |Δ|<input type="number" step=".01" value=".18" id="high_min"></label>
          <label>Higher credit max |Δ|<input type="number" step=".01" value=".25" id="high_max"></label>
          <label>Preferred |Δ| difference""")
        page=page.replace('</style>' ,Path(__file__).with_name('plus.css').read_text(encoding='utf8')+'</style>')
        page=page.replace('<div class="grid" id="steps">','<div id="plusTabs" role="tablist" aria-label="NIFTY+ workspace"></div><div class="grid" id="steps">')
        page=page.replace('<div class="metrics" id="overview">','<div id="premiumChoices" aria-live="polite" hidden></div><div id="sources" aria-live="polite"></div><div class="metrics" id="overview">')
        for marker in ('<div id="movement">','<p class="note">NO TRADE','<div id="matchNote"', '<div class="grid" id="controls"'):
            page=page.replace(marker,'</section><section>'+marker)
        page=page.replace('@APP@','@APP@\n'+Path(__file__).with_name('plus.js').read_text(encoding='utf8'))
        page=page.replace('<small id="stamp">','<div id="marketMatch" role="status"></div><div id="marketBasket" hidden></div><div id="marketDrivers"></div><small id="stamp">')
        page=page.replace('<div id="ranking">','<div id="compareDrivers"></div><button id="weightedScan">Rescan all three</button><div id="ranking">')
        page=page.replace('Authorize PAPER target, stop and time exits while the server scheduler runs',
            'Authorize automatic whole-basket exits in the selected mode. Net target or stop, the reviewed time rule. LIVE requires background recovery. Monitor fills.')
        page=page.replace('Time exit 20 min before the session closes for intraday, or ≤7 DTE for positional.', 'Default time exits when authorized · 20 minutes before close or 7 DTE. Earlier exits can be chosen for balanced condors.')
        page=page.replace('server approval and manual exit management','server approval. Manage exits manually unless explicitly armed')
        page=page.replace('bank breadth','NIFTY 50 breadth').replace('bank event','index event')
        page=page.replace('<label>Spot shock %','<label>Spot shock in points<select id="pointShock">'
            '<option value="">Use percentage</option>'+''.join(f'<option value="{x}">{x:+}</option>' for x in (-1000,-800,-500,-400,-300,-200,0,200,300,400,500,800,1000))+
            '</select></label><label>Spot shock %')
        page=page.replace('<label>BUY hedge gap','<label>Short selection<select id="selection"><option>OTM</option><option>DELTA</option><option>PERCENTILE</option></select></label>'
            '<label>Min |Δ|<input id="delta_min" type="number" step=".01" value=".10"></label>'
            '<label>Max |Δ|<input id="delta_max" type="number" step=".01" value=".18"></label><label>BUY hedge gap')
    if desk==BANK or (desk==PLUS and setup_test):
        editor=Path(__file__).with_name('setup_test.html').read_text(encoding='utf8')
        script=Path(__file__).with_name('setup_test.js').read_text(encoding='utf8')
        page=page.replace('<dialog id="ticket">',editor.replace('BANKNIFTY',desk.title)+'<dialog id="ticket">')
        page=page.replace('@APP@','@APP@\n'+script)
        if desk==PLUS:
            page=page.replace('<div id="active">','<div id="testPortfolio" hidden></div><div id="active">')
            page=page.replace('</style>','#testBasket,#testPortfolio{border:2px solid #b97812;background:#fffaf0;padding:12px} #testBasket [hidden],#testPortfolio[hidden]{display:none}</style>',1)
    panel=trading_panel().replace('BANKNIFTY',desk.title)
    if desk == BANK:
        panel = panel.replace('/* candle range */', candle_script())
        page = page.replace('@APP@', '@APP@\n'+candle_script())
        page = page.replace('<button id="refresh">', '<label>Auto refresh<select id="pageRefresh"></select></label><button id="refresh">', 1)
        page = page.replace('@APP@', '@APP@\n'+refresh_script()+'\n'+Path(__file__).with_name('bank_refresh.js').read_text(encoding='utf8'))
    page = page.replace('</head><body><main ', DESK_STYLE + '</head><body>' + masthead(account) + '<main id="desk-content" ')
    page = page.replace('<nav>@NAV@', '<nav id="desk-navigation" aria-label="Income Desk tabs">@NAV@')
    return (page.replace('@NAV@',nav).replace('@PANEL@',escape(panel,quote=True)).replace('@PROFILE@',escape(account))
            .replace('@APP@',Path(__file__).with_name('desk.js').read_text(encoding='utf-8-sig')
                     .replace('/banknifty/', '/'+desk.route+'/').replace('BANKNIFTY',desk.title)
                     .replace('NIFTY BANK',desk.spot[4:])
                     .replace('MANUAL EXIT REQUIRED · LIVE', 'LIVE' if desk==PLUS else 'MANUAL EXIT REQUIRED · LIVE')
                     .replace('Profit and stop levels are advisory.', 'Check basket exit authorization.' if desk==PLUS else 'Profit and stop levels are advisory.')
                     .replace('/* quick */','\n'.join(Path(__file__).with_name(name).read_text(encoding='utf-8') for name in ('quick.js','dry_run.js','income.js')) if desk==BANK else '')
                     .replace('/* checks */',Path(__file__).with_name('checks.js').read_text(encoding='utf-8'))
                     .replace('/* strategy */',Path(__file__).with_name('strategy.js').read_text(encoding='utf-8-sig'))
                     .replace('/* guide */',Path(__file__).with_name('guide.js').read_text(encoding='utf-8-sig')))).encode()


PAGE="""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>BANKNIFTY Trading · Income Desk</title><style>
*{box-sizing:border-box}body{background:#eff5f6;color:#173847;font:14px/1.45 system-ui;margin:0;font-variant-numeric:tabular-nums}
main{margin:auto;max-width:1450px;padding:14px}section,nav,dialog{background:white;border:1px solid #d1e2e3;padding:14px 16px;border-radius:14px;margin:10px 0;box-shadow:0 4px 12px #17384706}
nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(113px,1fr));gap:5px;padding:7px}nav a,button,select,input{font:inherit;border:1px solid #bfd6da;border-radius:7px;padding:7px 10px;min-width:0}
nav a,button{font-weight:650;cursor:pointer;font-size:13px}nav a{text-align:center;text-decoration:none;color:#174760;background:#edf9fd;padding:7px 3px}
button,[aria-current]{color:white;background:#096f6a}button:hover{background:#075451}button:disabled{opacity:.55;cursor:default}
button.light{color:#105e64;background:#edf7f7}button.exit{background:#a63831}input,select{background:white;color:inherit;max-width:100%}
h1,h2,h3,p{margin:4px 0 7px}h1{font-size:23px}h2{font-size:17px;color:#10494e}h3{font-size:14px}
summary{cursor:pointer;font-weight:650;margin:7px 0}.row,.metrics{display:flex;flex-wrap:wrap;align-items:center;gap:7px}.row h1,.row h2{margin-right:auto}
.grid,.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(144px,1fr));gap:7px;margin:8px 0}
.metrics div{background:#f2f7f8;border-radius:8px;padding:7px 9px;min-height:64px;overflow-wrap:anywhere}.metrics b, label select, label input:not([type=checkbox]){display:block;width:100%;font-size:14px;margin-top:2px}
small,label,.metrics div{color:#53707c;font-size:12px}.metrics b{color:#123b50;font-size:16px}.pill{font-weight:700;background:#dcf5ed;color:#12634f;padding:5px 10px;border-radius:20px}
.note{color:#834213;background:#fff4df;padding:8px 10px;border-radius:6px}.good{color:#077256}.bad{color:#ac3027}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px;white-space:nowrap}td,th{padding:6px 8px;text-align:left;border-bottom:1px solid #e2eaef}th{background:#f2f7f8}td:last-child{white-space:normal;min-width:108px}
#ticket:has(.quickGates),#ticket[data-resume-orders]{width:min(1100px,96vw)}
#ticket .quickGates{grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr))}
#ticket:has(.quickGates) .metrics{grid-template-columns:repeat(auto-fit,minmax(135px,1fr))}
.quickGates{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;font-size:12px}.quickGates>div{padding:9px;background:#eef7f8;border-radius:6px}.quickGates strong{font-size:15px}
tr.chosen{background:#e1f8f1}svg{width:100%;min-width:660px;display:block;max-height:375px;touch-action:pan-y}output{display:block;font-weight:600;padding:5px;background:#eaf4ff;color:#17476a}
dialog{margin:auto;width:min(720px,96vw);max-height:92vh;color:inherit}dialog::backdrop{background:#10334485}pre{white-space:pre-wrap;overflow-wrap:anywhere}
#message{position:sticky;top:0;z-index:2;background:#174455;color:white;padding:7px 10px;border-radius:6px}
@media(max-width:650px){main{padding:6px}section{padding:10px}.grid,.metrics{grid-template-columns:1fr 1fr}nav{grid-template-columns:repeat(3,1fr)}nav a{font-size:11px}h1{font-size:19px}#message{position:static}}
#steps small{display:block;font-size:10px}#steps [data-state="COMPLETE"]{background:#d4f7e4}#steps [data-state="BLOCKED"]{background:#ffe3db}.choices{display:grid;gap:8px;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr))}.choices article{border:1px solid #cbdde2;padding:10px;border-radius:9px}#steps button{font-size:12px}#steps button:hover{color:#164654}#movement{border-top:1px solid #dce6ea;padding-top:10px}#configuration{padding:12px;background:#f4f9fa;border:1px solid #cadfe1;border-radius:10px;margin:10px 0}#configuration .grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,165px),1fr))}#budgets article{background:white}#configNote{color:#805012}
#bankPanel{display:block;width:100%;height:525px;border:0;border-radius:12px;background:#101923}
#matchNote:not(:empty){padding:10px 14px;margin-top:10px;border-radius:8px;background:#edf3f8;color:#334b60;font-weight:600}
#matchNote.matched{background:#ddf7ee;color:#07584c}
.spreadPair article.matched{border-color:#09856b;background:#f2fff9;box-shadow:0 0 0 2px #09856b}
.spreadPair article.matched:before{content:"Best directional match";font-weight:700;color:#056449}
.spreadPair{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:10px 0}
.spreadPair article{display:flex;flex-direction:column;gap:9px;padding:14px;border:1px solid #c7dddd;border-top:3px solid #077870;border-radius:12px;background:white}
.spreadPair article:nth-child(2){border-top-color:#4367aa}
.spreadPair article:last-child{border-top-color:#7654ad;background:#faf9ff}
@media(max-width:1200px){.spreadPair article .metrics{grid-template-columns:1fr 1fr}}
.spreadPair .metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:0}
.spreadPair .metrics div{min-width:0;overflow-wrap:anywhere}
.spreadPair .row{justify-content:space-between;margin:0}
.spreadPair footer{margin-top:auto}
@media(max-width:800px){.spreadPair{grid-template-columns:1fr}}
@media(max-width:480px){.spreadPair .metrics{grid-template-columns:1fr 1fr}}
.weekendRisk{border:1px solid #c9e1e6;background:#f5fafc;padding:10px;margin:10px 0;border-radius:9px;font-size:13px}
.weekendRisk .metrics{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin:7px 0}
.weekendRisk .metrics div{background:white;min-width:0;padding:7px}
.weekendRisk .metrics .thetaBase{background:#dcf5ef;box-shadow:inset 0 0 0 1px #46ad98}
.weekendRisk .metrics b{display:block;font-size:15px;overflow-wrap:anywhere}
@media(max-width:700px){.weekendRisk .metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.weekendRisk .thetaBase{grid-column:1/-1;grid-row:1}}
#tradeFocus{margin:10px 0 12px;color:#173449}
#tradeFocus .weekPlan,#tradeFocus .mindset{display:grid;gap:6px;grid-template-columns:repeat(2,minmax(0,1fr))}
#tradeFocus .weekPlan{background:#113c50;color:white;border-radius:10px;padding:5px}
#tradeFocus .weekPlan div{display:flex;align-items:center;gap:10px;padding:6px 10px;font-size:13px;border-radius:7px}
#tradeFocus .weekPlan b{background:#bbf7ec;color:#07564d;padding:4px 8px;border-radius:5px;white-space:nowrap}
#tradeFocus .weekPlan div+div b{background:#ffe6af;color:#764109}
#tradeFocus [aria-current=day]{background:#245870;box-shadow:inset 0 0 0 1px #9adcd9}
#tradeFocus [aria-current=day] b:before{content:'Today · '}
#tradeFocus .mindset{grid-template-columns:repeat(4,minmax(0,1fr));margin-top:6px}
#tradeFocus .mindset div{background:white;border:1px solid #d5e5e9;border-left:3px solid var(--tone);border-radius:7px;padding:6px 10px;font-size:13px;line-height:1.35;font-weight:600}
#tradeFocus .mindset b{display:block;color:var(--tone);font-size:11px;letter-spacing:.03em;margin-bottom:2px}
@media(max-width:980px){#tradeFocus .mindset{grid-template-columns:repeat(2,minmax(0,1fr))}#tradeFocus .weekPlan div{align-items:flex-start;flex-direction:column;gap:4px}}
@media(max-width:580px){#tradeFocus .weekPlan{grid-template-columns:1fr;gap:2px}#tradeFocus .weekPlan div{display:grid;grid-template-columns:94px 1fr;align-items:center;padding:4px;font-size:12px}#tradeFocus .weekPlan b{white-space:normal;text-align:center}#tradeFocus .mindset div{padding:5px 7px;font-size:12px}}
</style></head><body><main data-profile="@PROFILE@"><nav>@NAV@</nav>
<div class="row"><h1>BANKNIFTY Trading</h1><b>@PROFILE@</b><label>Execution<select id="mode" autocomplete="off"><option>PAPER</option><option>LIVE</option></select></label>
<button id="refresh">Refresh market</button><button id="gpt" class="light">Analyze with GPT</button></div>
<section aria-label="Scheduled basket checks">
<div class="row"><strong>20-minute checks</strong><span id="checkStatus" role="status">Checking schedule…</span>
<button id="startChecks" disabled>Start</button><button class="light" id="stopChecks" disabled>Stop</button>
<label id="mailChoice" hidden><input type="checkbox" id="checkMail" autocomplete="off">Email to Kite Setup alert address</label></div>
<small>Uses saved settings during NSE entry hours. Runs across sessions until stopped. No automatic orders.
Select PAPER or LIVE above before rechecking. Recheck replaces unsaved inputs.</small>
<div id="opportunity"></div><details><summary>Recent checks · last 30</summary><div id="checkHistory"></div></details>
</section>
<aside id="tradeFocus" aria-label="Weekly trading plan and mindset">
<div class="weekPlan">
<div id="entryDay"><b>Thursday</b><span>Review new entries. Check direction, hedge coverage and maximum loss.</span></div>
<div id="thetaDay"><b>Friday close</b><span>Review weekend theta, volatility and gap risk before carrying a position.</span></div>
</div>
<div class="mindset">
<div style="--tone:#974710"><b>Emotional Discipline</b>Trade Without Fear or Overconfidence</div>
<div style="--tone:#3154ab"><b>Market Perspective</b>The Market Has Its Own Perspective</div>
<div style="--tone:#087469"><b>Opportunity Mindset</b>Always Focus on the Next Opportunity</div>
<div style="--tone:#7043a8"><b>Enter the Zone</b>The Market Is Always Uncertain — Anything Is Possible</div>
</div></aside>
<div class="grid" id="steps"></div><p id="liveNotice" class="note" hidden></p><div id="message" role="status">Loading market evidence…</div>
<section><div class="row"><h2>LIVE activation · @PROFILE@</h2><strong id="activationStatus" role="status">Checking…</strong>
<a href="/kite-setup">Kite Setup</a><button class="light" id="checkLive">Recheck</button></div>
<details id="activationDetails" open><summary>Pending LIVE checks and setup instructions</summary>
<p>In Kite Setup, save the profile with LIVE entries enabled. First approval verifies the saved Kite account and enables server execution. Existing server overrides still apply. Approve on the trading day after checking permissions, IP, events and risk. Background recovery is optional.</p>
<div id="pending"></div></details><details><summary>Passed checks</summary><div id="passed"></div></details>
<small id="checkedAt"></small> <small>Operator approval is an attestation. Basket review separately checks instruments, prices, GTTs, positions, funds and risk. Recheck sends no orders.</small></section>
<p id="researchNote" class="note" hidden></p>
<section><div class="row"><h2>Market intelligence</h2><strong id="decision"></strong></div>
<div class="metrics" id="overview"></div><small id="stamp"></small>
<details><summary>Strike and hedge overview</summary><div class="row">
<select id="frame" aria-label="Chart interval"><option value="5minute">5 min</option><option value="15minute" selected>15 min</option><option value="60minute">1 hour</option><option value="day">Daily</option></select>
<select id="range" aria-label="Chart history"><option value="">Custom bars</option><option value="week">1 week</option><option value="1">1 month</option><option value="3">3 months</option><option value="12">1 year</option></select>
<label>Bars <input id="zoom" type="range" min="20" max="180" value="72"></label></div>
<div class="scroll" id="chart"></div></details>
<details><summary>Trend, volatility and bank breadth</summary><div id="details"></div></details>
<div id="movement"><h3>Historical movement &amp; PE/CE watch levels</h3>
<div class="row">
<label>History<select id="years"><option value="1" selected>1 year</option><option value="2">2 years</option></select></label>
<label>Horizon<select id="sessions"><option value="10" selected>2 weeks · 10 sessions</option><option value="20">4 weeks · 20 sessions</option></select></label>
<label>Percentile<select id="percentile"><option selected>70</option><option>80</option><option>90</option><option>95</option></select></label>
<button id="recalc">Recalculate historical movement</button><button id="direction">Analyze direction</button><button id="candidates">Review candidates</button></div>
<div class="row"><strong id="watchDirection">Checking market direction…</strong>
<button id="applyPE" data-watch="PE" disabled>Apply PE only</button>
<button id="applyCE" data-watch="CE" disabled>Apply CE only</button>
<button id="applyWatch" data-watch="BOTH" disabled>Apply both</button></div>
<small id="watchStatus" role="status">Recalculate to preview historical strikes with automatic protective hedges. No orders are sent.</small><div id="results" role="status"></div></div><div id="advice"></div></section>
<section><div class="row"><strong id="basketHeading" style="font-size:17px">Selected basket</strong>
</div>
<div id="bestBasket" aria-live="polite">Finding the best basket for @PROFILE@…</div></section>

<section><h2>Strategy &amp; strike selector</h2>
<div id="configuration"><h3>BANKNIFTY strategy &amp; risk configuration</h3>
<div class="grid"><label>Strategy<select id="strategy"><option value="PE">Bull put spread</option><option value="CE">Bear call spread</option><option value="BOTH">Iron condor</option></select></label><label>Listed expiry<select id="expiry"></select></label><label style="display:flex;align-items:center;gap:7px">Lots<select id="lots" style="width:auto;margin:0"><option value="1">1</option><option value="2">2</option><option value="3">3</option></select></label></div>
<div class="grid"><label>SELL distance from spot<select id="otm"><option value="3">3%</option><option value="4">4%</option><option value="5" selected>5%</option><option value="6">6%</option><option value="7">7%</option><option value="8">8%</option></select></label>
<label>BUY hedge gap<select id="gap">@GAPS@</select></label>
<label>Max loss / lot ₹<input id="per_lot" type="number" min="1" value="10000"></label>
<label>Profit basis<select id="basis"><option value="PCT_CREDIT_CAPTURED">Net P&amp;L as % of gross credit</option><option value="INR_PER_LOT">Expected profit ₹ / lot</option><option value="INR_NET_PROFIT">Net ₹</option><option value="PCT_MARGIN_RETURN">% margin</option><option value="PCT_ALLOCATED_CAPITAL">% capital</option></select></label>
<label><span id="targetLabel">Target (%)</span><input id="target" type="number" value="35" min="0.01"></label>
<label>PE max loss ₹<input id="pe" type="number" min="1" value="15000"></label>
<label>CE max loss ₹<input id="ce" type="number" min="1" value="15000"></label>
<label>Basket max loss ₹<input id="basket" type="number" min="1" value="25000"></label>
<label>Early exit debit · points<input id="exit_debit" type="number" min="0" step="0.05" placeholder="Optional"></label>
<label>Allocated ₹<input id="capital" type="number" min="1" disabled></label>
<label>Stop ₹<input id="stop" type="number" value="3000" min="1"></label></div>
<div class="row"><button id="derive">Preview strikes</button><button id="riskAgain" class="light">Recalculate risk</button>
<button id="spreads">Find PE, CE &amp; Iron Condor</button><button id="find">Find eligible baskets</button><button class="light" id="saveConfig">Save preferences</button>
<button class="light" id="scan">Classic scanner</button></div>
<p id="configNote" role="status"></p><small>Preview rounds outward. Find may search farther OTM at the exact gap. Classic and historical selection use their own strike rules. All modes enforce the loss limits.</small>
<div id="budgets"></div></div>
<p class="note">NO TRADE remains available. Compare trend, risk and executable credit. Event calendar unverified.</p><div class="row"><h3>Market direction &amp; basket comparison</h3><button id="rescan">Refresh chart &amp; scan all three</button></div>
<iframe id="bankPanel" title="BANKNIFTY chart and directional intelligence" sandbox="allow-scripts" allowfullscreen srcdoc="@PANEL@"></iframe>
<div id="matchNote" role="status"></div><div id="ranking"></div><details><summary>Top five per side · rule alignment, not probability</summary><div id="list"></div></details>
<div class="grid" id="controls">

<label>SELL PE<select id="ps"></select></label><label>BUY PE hedge<select id="ph"></select></label>
<label>SELL CE<select id="cs"></select></label><label>BUY CE hedge<select id="ch"></select></label>

<label><input id="manualTrend" type="checkbox"> Allow manual review against trend when direction is verified</label><label>Holding<select id="holding"><option>POSITIONAL</option><option>INTRADAY</option></select></label>
</div>
<div class="row"><button id="preview">Preview trade</button>
<label><input id="auto" type="checkbox"> Authorize PAPER target, stop and time exits while the server scheduler runs</label></div>
<small>Time exit 20 min before the session closes for intraday, or ≤7 DTE for positional. Stops depend on available depth. Refresh prices before review.</small></section>
<section><div class="row"><h2>Option basket &amp; risk</h2><button id="review" disabled>Review PAPER order</button></div>
<p class="note" id="comparison"></p><div id="risk"></div><small>Net target = required P&amp;L after estimated costs. Percentage of credit uses gross entry premium as the denominator. Fee reserve covers the configured round trip. Entry, exit and settlement charges are unavailable individually. Slippage is reserved separately.</small><p class="note" id="blocks">Select a quoted pair. LIVE trading is locked.</p>
<small>LIVE requires server approval and manual exit management. Switch to LIVE to reconcile real orders. Reprice pending entries in the popup. Check Kite for unresolved orders. No bank event feed.</small></section>
<section><h2>Interactive payoff</h2><div id="model" class="grid">
<label>Spot shock %<input id="shock" type="range" min="-15" max="15" step=".1" value="0"></label>
<label>IV change in points<input id="vol" type="range" min="-10" max="20" value="0"></label>
<label>Days forward<input id="days" type="range" min="0" max="45" value="5"></label></div>
<output id="hover">Select a basket to view payoff</output><div class="scroll" id="payoff"></div>
<small>Expiry uses intrinsic value after estimated costs. Theoretical curves use Black-76, 6% assumed rate, fixed strike IV plus shock, and forward basis decaying to expiry. These are not observed MTM.</small></section>
<section><div class="row"><h2>BANKNIFTY Open Positions</h2><button id="monitor">Refresh MTM</button></div>
<h3 id="modeHeading">PAPER baskets</h3><div id="active"></div>
<h3>Unmatched Kite positions · read only</h3><div id="broker"></div>
<small>Broker rows require independent ownership evidence. No automatic pairing or liquidation of imported positions.</small></section>
<section><h2>Trade history &amp; performance · <span id="recordsMode">PAPER</span></h2><div id="journal"></div>
<details><summary>Research replay · historical options only</summary><p>Upload chronological JSON with timestamped option book snapshots, charges and slippage. See BANKNIFTY module notes for format.</p>
<input type="file" id="samples" accept=".json"><button id="run">Compare samples</button><pre id="report"></pre></details></section>
<dialog id="ticket"><h2 id="title"></h2><div id="terms"></div><div id="orderStatus" role="status"></div>
<div id="amendControls" hidden><button id="reprice">Modify pending at CMP</button>
<div id="proposal"></div><button id="applyPrice" hidden>Confirm price changes</button></div>
<p id="orderFeedback" role="status"></p><label><input type="checkbox" id="ack"> <span id="ackLabel">I approve this simulated action and the displayed risk.</span></label>
<div class="row"><button id="cancel" class="light">Cancel</button><button id="confirm" disabled>Confirm</button></div></dialog>
</main><script>@APP@</script></body></html>"""

