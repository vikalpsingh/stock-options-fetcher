"""Read-only BANKNIFTY market research. No execution commands or settings writes."""
from math import sqrt
from pathlib import Path
from monthly_risk_control import month_key
from nifty_options_engine.market_session import get_nse_market_session
from nifty_options_engine.directional_trend import timestamp
from nifty_options_engine.directional_ui import DTV_STYLE, render_directional_panel
from .bank_evidence import bank_breadth, mood, trends, valid_quote
from .condor import sessions
from .engine import portfolio, stresses
from .journal import Journal
from .market import market, require
from .risk_decision import decide
from .strategy import preferences, validate


def chart_document(history, config):
    # Reuse the NIFTY chart in an isolated document, without its MMI or strategy controls.
    panel = render_directional_panel(dict(history=history), config)
    panel = panel[panel.index('<div class="dtv-charts">'):]
    panel = panel.replace('NIFTY Trend','BANKNIFTY Trend').replace('</select>', '<option value="12">1 year</option></select>')
    panel = panel.replace('<label>History', '<button data-dtv-chart="slope">EMA slope</button><label>History')
    script = Path(__file__).with_name('risk_history.js').read_text(encoding='utf-8-sig')
    return ('<!doctype html><meta charset="utf-8">'+DTV_STYLE+
            '<style>body{margin:0;font:13px system-ui}</style>'+panel+'<script>'+script+'</script>')


def monthly(repo, account, now):
    with repo.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='monthly_risk_ledger'").fetchone():
            return {}
        row = db.execute('SELECT * FROM monthly_risk_ledger WHERE account_id=? AND month_key=?',
                         (account,month_key(now.date()))).fetchone()
        if not row:
            return {}
        result = {k:row[k] for k in ('risk_state','loss_used','remaining_loss_budget','max_monthly_loss',
                                     'hard_locked','data_status','updated_at','booked_pnl') if k in row.keys()}
        if result.get('data_status','').split('|')[0] != 'KITE_PNL_IMPORT':
            result['booked_pnl'] = None
        return result


def account_view(path, account, config, m, positions, orders, book, master, now):
    from .service import RiskLedger
    if m.get('account_missing'):
        return dict(blocks=['Account reconciliation unavailable'],risk=None,remaining=None,
                    cap=min(60000,config['max_total_nifty_defined_loss_inr']))
    ledger = RiskLedger(path)
    ledger.ensure_schema()
    exposure = portfolio(master,positions,orders,book,now,account,ledger.position_allocations(account,'LIVE'),config,0)
    exposure.pop('positions')
    names = {r['tradingsymbol']:r['name'] for r in master}
    exposure['counts'] = {name:sum(names.get(p['tradingsymbol'])==name for p in positions)
                          for name in ('NIFTY','BANKNIFTY')}
    if m['quality']=='LIVE':
        exposure['stress'] = stresses(m,master,positions,book,now)
    return exposure


def candidate_view(c, m, now):
    from .service import check_fresh
    if not c:
        return None
    if m['quality']=='LIVE':
        check_fresh(c,now)
    view = {k:c.get(k) for k in ('id','symbols','side','expiry','credit','costs','profit','loss','ratio','stage_loss','stage_cap',
                                'margin','blocks','budget','lots','target','warnings')}
    view['legs'] = [{k:l.get(k) for k in ('tradingsymbol','transaction_type','price','quantity','bid','ask',
                                          'bid_qty','ask_qty','asof')} for l in c['legs']]
    history = (c.get('condor') or {}).get('history')
    view['history'] = history
    view['passed'] = bool(m['quality']=='LIVE' and c.get('eligible') and c.get('liquid') and
                          c['profit']>0 and c['stage_loss']<=c['stage_cap'] and not c['blocks']
                          and not c['budget']['blocks'] and c.get('margin'))
    return view


def participation(kite,session,clock,cache):
    try:
        return cache('bn:breadth:'+str(session['last_trading_date'])+':'+session['status'],
                     lambda:bank_breadth(kite,session,clock,cache),10)
    except Exception:
        return dict(error='Bank weight file or constituent feed unavailable')


def desk_signal(m,breadth,now,config,candidate):
    # Advisory projection of this scan only. Never used in order authorization.
    if 'observed' in breadth and not valid_quote(dict(timestamp=breadth['observed']),m['session'],now):
        breadth=dict(error='Stale constituent quotes')
    evidence=dict(m)
    if not valid_quote(dict(timestamp=m['spot_time']),m['session'],now):
        evidence.update(quality='STALE',iv=None)
    if not valid_quote(dict(timestamp=m.get('future_time')),m['session'],now):
        evidence.update(future=None,futures_metrics=None)
    t=trends(evidence,now,config)
    c=candidate_view(dict(candidate,blocks=list(candidate['blocks'])),evidence,now) if candidate else None
    ready=bool(c and c['side']=='BOTH' and c['passed'] and c['history'] and c['history']['aligned']
               and (m.get('condor_sessions') or 0)>20 and not m.get('blocks')
               and max(c['loss'],c['stage_loss'])<=(m.get('remaining') or 0)
               and c['margin']<=(m.get('funds') or 0))
    return dict(version=m['asof'],decision=decide(t,breadth,evidence,ready),
                levels=t['levels'],breadth={k:breadth.get(k) for k in ('up','down','error','asof','observed')})


def snapshot(path, account, body, kite, master, config, cache, clock):
    from .service import dispatch
    from .snapshots import restore
    repo = Journal(path,account)
    now = clock()
    session = get_nse_market_session(now)
    breadth = participation(kite,session,clock,cache)
    expiry = body.get('expiry') or None
    study = body.get('study')
    saved = preferences(repo)['settings']
    cfg = validate(saved.get('risk',{}))
    lots = saved.get('lots',1)
    candidate = None
    notes = []
    movement = None
    if study:
        require(study in ('PE','CE','BOTH'),'Select a hedged research strategy')
        policy = dict(body.get('policy',{}),configured=True,manual_trend=False,serial=False,positional=study=='BOTH')
        if study=='BOTH':
            policy.update(holding='POSITIONAL',risk=dict(policy.get('risk',{}),optimizer='BALANCED'))
        request = dict(mode='PAPER',find=True,side=study,expiry=expiry,policy=policy,
                       history_settings=body.get('history_settings',{}))
        require(type(policy.get('lots')) is int and 1<=policy['lots']<=4,'Check research lots')
        scan = dispatch(path,account,'scan',request,kite,master,config,cache,clock)
        m = scan['market']
        notes = m.get('selection_notes',[])
        if m.get('condor_history'):
            movement = {k:v for k,v in m['condor_history'].items() if k!='windows'}
        group = scan.get('ranked',{}).get(study,[])
        candidate = next((c for c in group if c['id']==scan.get('best')),group[0] if group else None)
        exposure = {k:m.get(k) for k in ('cap','risk','remaining','blocks','stress')}
        exposure['scope'] = 'Scanner includes PAPER reservations'
        cfg, lots = validate(policy['risk']), policy['lots']
    else:
        try:
            m,positions,orders,book = market(kite,master,expiry,cache,clock,include_long=True)
        except Exception:
            if session['status']!='MARKET_CLOSED':
                raise
            m = restore(repo,session,now.date(),expiry)
            positions,orders,book = [],[],{}
        exposure = account_view(path,account,config,m,positions,orders,book,master,clock())
    now = clock()
    require(m['underlying']=='BANKNIFTY','Incorrect index')
    session = m['session']
    require(get_nse_market_session(now)['status']==session['status'],'Session changed. Refresh market risk.')
    if not session['regular_session_open']:
        m['quality'] = 'HISTORICAL' if session['status']=='MARKET_CLOSED' else 'UNVERIFIED'
    if not valid_quote(dict(timestamp=m['spot_time']),session,now):
        m.update(quality='STALE',iv=None,daily=None,move=None,straddle=None)
    pair = [r for r in m['chain'].values() if r['strike']==m['atm'] and r.get('iv')]
    if len(pair)!=2 or not all(valid_quote(dict(timestamp=r.get('asof')),session,now) for r in pair):
        m.update(iv=None,daily=None,move=None,straddle=None)
    if not valid_quote(dict(timestamp=m.get('future_time')),session,now):
        m.update(future=None,futures_metrics=None)
    if 'observed' in breadth and not valid_quote(dict(timestamp=breadth['observed']),session,now):
        breadth = dict(error='Stale bank quotes. Refresh market risk.')
    month = monthly(repo,account,now)
    remaining = exposure['remaining']
    if month.get('risk_state') not in ('GREEN','AMBER') or month.get('hard_locked') or month.get('remaining_loss_budget') is None:
        exposure['blocks'].append('Monthly approval missing or locked')
        remaining = None
    elif remaining is not None:
        remaining = max(0,min(remaining,month['remaining_loss_budget']))
    if not config['enabled']:
        exposure['blocks'].append('Index entries disabled')
    hard = min(10000,cfg['per_lot'])
    cap = min(hard*lots,25000,cfg['basket'])
    exposure.update(month=month,fees=max(1,config['estimated_execution_costs_inr']),remaining=remaining,
                    hard=hard,lots=lots,basket=cap,requested={k:cfg[k] for k in ('pe','ce','basket')},
                    effective={k:min(cfg[k],cap) for k in ('pe','ce')},
                    permitted={k:min(cfg[k],cap,remaining) if remaining is not None else None for k in ('pe','ce')})
    try:
        funds = kite.margins()['equity']
        if not funds['enabled']:
            raise ValueError('Account disabled')
        exposure.update(margin_used=funds.get('utilised',{}).get('debits'),balance=funds['available']['live_balance'])
    except Exception:
        exposure['blocks'].append('Kite margin details unavailable')
    t = trends(m,now,config)
    count = sessions(now.date(),m['expiry'],True)
    c = candidate_view(candidate,m,clock())
    ic = bool(c and c['side']=='BOTH' and c['passed'] and c['history'] and c['history']['aligned']
              and count and count>20 and not exposure['blocks'] and remaining is not None
              and max(c['loss'],c['stage_loss'])<=remaining and c['margin']<=(exposure.get('balance') or 0))
    decision = decide(t,breadth,m,ic)
    data = {k:m.get(k) for k in ('spot','spot_time','quality','change','expiry','dates','asof','cached','session',
                                 'future','future_time','iv','atm','straddle','daily','move','vix')}
    data['vwap'] = (m.get('futures_metrics') or {}).get('vwap')
    data['sessions'] = count
    if m['quality']=='LIVE':
        quotes = [m['spot_time']]+[r['asof'] for r in pair if m.get('iv')]
        if c:
            quotes.extend(l['asof'] for l in c['legs'])
        data['fresh_ms'] = max(0,15000-1000*max((clock()-timestamp(at)).total_seconds() for at in quotes))
    data['move'] = m['daily']*sqrt(count) if m.get('daily') and count else None
    data['atm_iv'] = {r['instrument_type']:r.get('iv') for r in m['chain'].values()
                      if r['strike']==m['atm'] and m.get('iv')}
    data['execution'] = ('BLOCKED · '+session['status'] if not session['regular_session_open'] else
                         'BLOCKED · quotes unverified' if m['quality']!='LIVE' else
                         'NOT AUTHORIZED · independent broker review required')
    chart = chart_document(t.pop('history'),config)
    return dict(market=data,account=exposure,trend=t,breadth=breadth,candidate=c,decision=decision,
                notes=notes,movement=movement,
                mood=mood(t,breadth,m,config.get('bank_mood_bands',(40,60))),
                chart=chart)
