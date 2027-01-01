"""NIFTY high-credit selection. Only the protected PAPER journal can execute."""
import json
from datetime import datetime
from pathlib import Path
from math import exp,isfinite
from statistics import median
from nifty_options_engine.market_session import IST
from .index_spec import NHC, PLUS
from .nifty_plus import contracts
from .market import RATE,require
from .condor import sessions
from .engine import evaluate
from .hcredit import basket_metrics, curves, wing_keys, safe_condor_keys
from .summary import distribution
from .strategy_action_recommendation_service import gaps, stress
from .journal import start

DEFAULT=dict(method='AUTO',kind='Monthly',expiry='',basis='Calendar',horizon=21,offset=200,
             width=300,lots=1,target=25,stop=30,days=10,credit=7000,loss=10000,pe=15000,ce=15000,
             ratio=.75,stage=15000,put=0,call=0)
CHOICES=dict(method=('AUTO','Fly','Safe','Spot','Custom'),kind=('Monthly','Weekly','Manual'),
             basis=('Calendar','Sessions'),horizon=(21,25,30,35,40,45),offset=range(0,601,100),
             width=range(200,601,100),lots=(1,2,3,4,6,8,10),target=(15,25,35,50,65),
             stop=(20,25,30,40,50),days=(5,7,10,15))


def render(navigation,account,desk,**kwargs):
    from desk_theme import render_hcredit_page
    page=Path(__file__).with_suffix('.html').read_text(encoding='utf-8-sig')
    return render_hcredit_page(page, account, navigation, NHC.route)


def approval_report(path,account,kite,settings,config,now,environment,scheduler):
    """Read-only prerequisite checks. Order review always checks the basket again."""
    from .live import activation_report
    from .setup import policy
    settings=dict(settings,BANKNIFTY_LIVE_ENABLED=settings.get('NIFTY_PLUS_LIVE_ENABLED') is True)
    report=activation_report(path,account,kite,settings,config,now,environment,scheduler)
    checks=[r for r in report['checks'] if r['scope']!='optional']
    for r in checks:
        if r['label']=='Profile LIVE switch':
            r.update(label='NIFTY+ LIVE entries',
                     fix='Kite Setup → Enable NIFTY+ entries for this profile → Save Kite Setup.')
    for label,ok,fix in (
        ('NIFTY+ SETUP TEST',settings.get('NIFTY_CONDOR_TEST') is not True,
         'Kite Setup → Uncheck “Enable NIFTY+ SETUP TEST for this profile” → Save Kite Setup.'),
        ('Scheduler',scheduler is True,'Resume the master scheduler and recheck approvals.'),
        ('Background recovery',policy(account,settings).get('worker') is True,
         'Kite Setup → BANKNIFTY → Server overrides → Enable background recovery and save.')):
        checks.append(dict(label=label,ok=ok,fix=fix,scope='entry'))
    return dict(account=account,asof=report['asof'],checks=checks,ready=all(r['ok'] for r in checks))


def validate_request(action,body,internal=False):
    require((action in ('risk-settings','activation','scan','review','enter','test','replay','history','monitor','close','chart-history',
                        'countdown','cancel-countdown','modify','cancel-entry') or internal and action=='preview')
            and body.get('mode') in ('PAPER','LIVE'),'Invalid NIFTY-HCredit request')
    if action in ('test','replay'):
        require(body['mode']=='PAPER','TEST does not use live execution.')
    if body['mode']=='LIVE' and action in ('close','enter','countdown','modify','cancel-entry'):
        require(body.get('ack') is True,'Confirm LIVE action.')
        if action=='close':
            require(isinstance(body.get('limits'),dict) and body['limits'],'Review closing LIMITs.')
    if 'hc_authorize' in body:
        require(action=='monitor' and isinstance(body['hc_authorize'],dict),'Invalid exit request')


RISK_KEYS=('credit','loss','pe','ce','stage','ratio')


def risk_settings(repo,body=None):
    """Persist only this profile's NHC risk inputs. No credentials or order permissions."""
    require(repo.desk==NHC,'Wrong risk profile')
    with repo.connect() as db:
        if body is not None:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS nhc_risk(owner TEXT PRIMARY KEY,revision INTEGER,settings TEXT)')
        row=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='nhc_risk' AND type='table'").fetchone():
            row=db.execute('SELECT revision,settings FROM nhc_risk WHERE owner=?',(repo.owner,)).fetchone()
        revision,values=(row[0],json.loads(row[1])) if row else (0,{})
        portfolio=values.pop('portfolio',60000)
        # Both profiles share this database. Read and update the two revisions
        # in one transaction so a concurrent NIFTY+ edit cannot be overwritten.
        owner=PLUS.paper+repo.owner[len(NHC.paper):]
        shared=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='banknifty_preferences'").fetchone():
            shared=db.execute('SELECT revision,settings FROM banknifty_preferences WHERE owner=?',(owner,)).fetchone()
        plus_revision,plus=(shared[0],json.loads(shared[1])) if shared else (0,{})
        limits=plus.get('risk',{})
        if body is not None:
            require(type(body.get('revision')) is int and body['revision']==revision,'Risk settings changed. Reload before saving.')
            raw=body.get('values')
            require(isinstance(raw,dict) and set(raw)==set(RISK_KEYS),'Supply all risk settings.')
            checked=settings(raw)
            values={k:checked[k] for k in RISK_KEYS}
            portfolio=body.get('portfolio',portfolio)
            require(type(portfolio) in (int,float) and 0<portfolio<=60000,'Portfolio cap must be positive and at most ₹60,000.')
            if 'plus_revision' in body:
                require(body['plus_revision']==plus_revision,'NIFTY+ limits changed. Reload saved values.')
            if 'shared_limits' in body:
                changes=body['shared_limits']
                require(limits and body.get('plus_revision')==plus_revision and body.get('confirm_shared') is True,
                        'Confirm shared NIFTY+ changes and reload current limits.')
                require(isinstance(changes,dict) and set(changes)=={'per_lot','basket'},'Invalid NIFTY+ fields.')
                for k,v in changes.items():
                    require(type(v) in (float,int) and (0<v<=25000 or v==limits[k]),'Changed account limits must be positive and at most ₹25,000.')
                limits.update(changes)
                plus_revision+=1
                db.execute('UPDATE banknifty_preferences SET revision=?,settings=? WHERE owner=?',
                           (plus_revision,json.dumps(plus,allow_nan=False),owner))
            revision+=1
            db.execute('INSERT OR REPLACE INTO nhc_risk VALUES(?,?,?)',(repo.owner,revision,json.dumps(dict(values,portfolio=portfolio))))
    return dict(revision=revision,values=values,portfolio=portfolio,plus_revision=plus_revision,
                account_limits={k:limits[k] for k in ('per_lot','basket')} if limits else None)


def settings(raw):
    require(isinstance(raw,dict) and raw.keys()<=DEFAULT.keys(),'Invalid settings')
    p={**DEFAULT,**raw}
    for k,v in p.items():
        require(type(v)==str if isinstance(DEFAULT[k],str) else type(v) in (int,float) and isfinite(v)
                and 0<=v<=1000000,'Check '+k)
        if k in CHOICES:
            require(type(v)==type(DEFAULT[k]) and v in CHOICES[k],'Check '+k)
    require(min(p[k] for k in ('credit','loss','pe','ce','stage'))>0 and p['ratio']>=.75,'Check risk settings')
    return p


def expiries(master,today,p):
    dates,_,_,futures=contracts(master,today)
    monthly={r['expiry'] for r in futures}
    rows=[dict(expiry=e,days=d,sessions=sessions(today,e),monthly=e in monthly)
          for e,d in dates.items() if d>20]
    eligible=[r for r in rows if (p['kind']=='Manual' or r['monthly']==(p['kind']=='Monthly'))
              and (p['basis']=='Calendar' or (r['sessions'] or 0)>20)]
    require(eligible,'No eligible listed expiry. Try Manual or verify the calendar.')
    key='days' if p['basis']=='Calendar' else 'sessions'
    eligible.sort(key=lambda r:(abs(r[key]-p['horizon']),r['days']))
    expiry=p['expiry'] or eligible[0]['expiry']
    require(any(r['expiry']==expiry for r in eligible),'Clear the expiry and refresh.')
    return rows,expiry


def safe_keys(spot):
    """Round away from CMP. A missing exact contract blocks the basket."""
    return safe_condor_keys(spot,step=50)


def strikes(m,p,*,legacy_owned=False):
    index={(l['strike'],l['instrument_type']):l for l in m['chain'].values()
           if l.get('underlying')=='NIFTY' and l['expiry']==m['expiry']}
    spot=m['spot']
    pairs=[]
    anchor=(m.get('forward') or {}).get('price') or spot
    for k,kind in index:
        if kind!='PE' or (k,'CE') not in index:
            continue
        pair=[index[k,t] for t in ('PE','CE')]
        if m.get('research'):
            pe,ce=[l.get('mark') for l in pair]
        elif all(l.get('age') is not None and -1<=l['age']<=15 and (l.get('ask') or 0)>=(l.get('bid') or 0)>0
                 and 100*(l['ask']/l['bid']-1)<=m.get('spread_limit',8)
                 and min(l['bid_qty'],l['ask_qty'])>=l['lot_size']*p['lots'] for l in pair) and abs(
                     pair[0]['age']-pair[1]['age'])<=5:
            pe,ce=[(l['bid']+l['ask'])/2 for l in pair]
        else:
            continue
        if pe and ce:
            implied=k+exp(RATE*m.get('dte',0)/365)*(ce-pe)
            pairs.append((200*abs(pe-ce)/(pe+ce),abs(k-anchor),k,pe,ce,implied))
    eq=None
    if pairs:
        near=sorted(pairs,key=lambda x:x[1])[:9]
        centre=median(x[-1] for x in near)
        imbalance,_,k,pe,ce,implied=min(sorted(near,key=lambda x:abs(x[2]-centre))[:5])
        eq=dict(strike=k,pe=pe,ce=ce,difference=abs(pe-ce),imbalance=imbalance,balance=max(0,100-imbalance),
                implied=implied,midpoint=not m.get('research'),asof=index[k,'PE'].get('asof'))
    w,o=p['width'],p['offset']
    low=max((s for s,t in index if t=='PE' and s<spot and s<=spot-o),default=None)
    high=min((s for s,t in index if t=='CE' and s>spot and s>=spot+o),default=None)
    safe=safe_keys(spot)
    plans={'Fly':(k,k) if eq else (), 'Safe':(safe[1][0],safe[3][0]),
           'Wide':(k-300,k+300) if eq else (), 'Spot':(low,high)}
    if legacy_owned and eq and o:
        plans['Condor']=(k-o,k+o)
    if p['method']=='Custom':
        plans['Custom']=(p['put'],p['call'])
    result=[]
    for name,legs in plans.items():
        row=dict(name=name,eligible=False,blocks=[])
        result.append(row)
        if not legs or not all(legs) or legs[0]>legs[1]:
            row['blocks'].append('Check equilibrium, offset and short strikes')
            continue
        a,b=legs
        row.update(put=a,call=b,spot_distance=[spot-a,b-spot],eq_distance=[k-a,b-k] if eq else None)
        try:
            keys=safe if name=='Safe' else wing_keys(a,b,w)
            row['symbols']=[index[x,t]['tradingsymbol'] for x,t in keys]
        except KeyError:
            row['blocks'].append('Exact listed short or protective strike missing')
    return eq,result


def process(repo,action,body,m,choices,policy,price,research_margin,clock,info,owned,coord):
    p=policy['nhc']
    now=clock()
    m.update(hcredit=True,nhc_widths=NHC.gaps,nhc_limits=p)
    expiry=next(r for r in choices if r['expiry']==m['expiry'])
    bars=m['frames'].get('day',{}).get('bars',[])
    study=gaps([dict(b,date=datetime.fromtimestamp(b['time'],IST)) for b in bars],now.date(),1)
    p90=study.get('levels',{}).get(90)
    eq,rows=strikes(m,p,legacy_owned=bool(owned and owned['preview']['strategy_type']=='Condor'))
    selection=body.get('selection')
    require(selection is None or isinstance(selection,dict),'Invalid basket selection')
    if owned or action=='enter':
        old=owned['preview'] if owned else repo.get(repo.owner,body['id'])['preview']
        selection=dict(name=old['strategy_type'],symbols=old['symbols'],expiry=old['expiry'])
    if action=='scan' and isinstance(selection,dict) and selection.get('expiry')==m['expiry']:
        # Keep marking the selected contracts after a centre shift. Only a newly
        # generated candidate may be approved for entry.
        symbols=selection.get('symbols')
        name=selection.get('name')
        if (isinstance(symbols,list) and len(symbols)==4 and all(isinstance(s,str) and s in m['chain'] for s in symbols)
                and any(r['name']==name and r.get('symbols')!=symbols for r in rows)):
            legs=[m['chain'][s] for s in symbols]
            a,b=legs[1]['strike'],legs[3]['strike']
            keys=[(l['strike'],l['instrument_type']) for l in legs]
            safe_pin=(name=='Safe' and [t for _,t in keys]==['PE','PE','CE','CE']
                      and keys[0][0]<a<b<keys[2][0])
            if safe_pin or (name!='Safe' and keys==wing_keys(a,b,p['width']) and a<=b):
                rows.append(dict(name=name,put=a,call=b,symbols=symbols,pinned=True,eligible=False,
                    spot_distance=[m['spot']-a,b-m['spot']],blocks=['Strikes changed. Select a fresh candidate before entry.']))
    if action!='scan':
        rows=[r for r in rows if r.get('symbols') and selection==dict(name=r['name'],symbols=r['symbols'],expiry=m['expiry'])]
        require(len(rows)==1,'Selection changed. Scan and select the basket again.')
    for r in rows:
        if 'symbols' not in r:
            continue
        try:
            if p['lots']>4:
                m['research_size']=True
            c=evaluate(m,r['symbols'],policy)
            c['blocks'].extend(r['blocks'])
            widths=[abs(c['legs'][i]['strike']-c['legs'][i+1]['strike']) for i in (0,2)]
            actual=dict(p,width=max(widths)) if r['name']=='Safe' else p
            c.update(hcredit=actual,strategy_type=r['name'],equilibrium=eq)
            if coord and not m['session'].get('new_entries_allowed'):
                c['blocks'].append('Exchange session closed to new entries')
            a=basket_metrics(c['legs'],[(-1 if i%2==0 else 1)*l['quantity']*l['price']
                             for i,l in enumerate(c['legs'])],c['costs'],dict(actual,method=0),distribution(m))
            c.update(conservative=a,stop=a['stop'])
            c['curves']=curves(c,m)
            c['gap']=stress(c,m,p90*m['spot']/100,2) if p90 else {}
            if not m.get('research') and max(l['age'] or 0 for l in c['legs'])-min(l['age'] or 0 for l in c['legs'])>5:
                c['blocks'].append('Quotes are not synchronized')
            price(c)
            if m.get('research'):
                research_margin(c)
            # Use the engine's actual account inputs, not budget.per_lot (final loss).
            cfg=c['budget']['requested']
            caps={'Stage setting':p['stage']*p['lots'],
                  policy['nhc_source']+' per lot × lots':cfg['per_lot']*p['lots'],
                  'Account basket':cfg['basket'],'Total ceiling':25000}
            c['stage_limits']=caps
            binding=', '.join(k for k,v in caps.items() if v==c['configured_stage_cap'])
            c['stage_source']=binding
            c['depth_issues']=[]
            for leg in c['legs']:
                bid,ask=leg.get('bid'),leg.get('ask')
                side='ask' if leg['transaction_type']=='BUY' else 'bid'
                available=leg.get(side+'_qty') or 0
                if available<leg['quantity']:
                    c['depth_issues'].append(f"{leg['tradingsymbol']} · {side} quantity {available} / {leg['quantity']}")
                if bid and ask and (ask/bid-1)*100>m['spread_limit']:
                    c['depth_issues'].append(f"{leg['tradingsymbol']} · spread {(ask/bid-1)*100:.2f}% exceeds {m['spread_limit']}%")
            checks=[(p['lots']>4,'Research size only · execution limited to four lots'),
                    (not expiry['sessions'],'Unverified calendar'),
                    (not p['expiry'] and (expiry['days']>45 or p['kind']=='Manual'),'Select expiry explicitly'),
                    (a['net']<p['credit']*p['lots'],'Minimum net profit'),
                    (a['risk']>p['loss']*p['lots'],'Maximum basket loss'),
                    (a['target']<a['stop']*p['ratio'],'Target / stop ratio'),
                    (c['stage_loss']>c['configured_stage_cap'],f"Stage ₹{c['stage_loss']:,.2f} exceeds configured ₹{c['configured_stage_cap']:,.2f} · {binding}"),
                    (c['gap'].get('worst') is None,'P90 stress unavailable')]
            for side in ('PE','CE'):
                checks.append((c['budget']['sides'][side]['loss']>p[side.lower()]*p['lots'],side+' standalone loss'))
            c['blocks'].extend(msg for fail,msg in checks if fail)
            if not m.get('research'):
                from nifty_options_engine.directional_trend import timestamp
                at=clock()
                stale=[]
                for label,stamp in [('NIFTY spot',m.get('spot_time'))]+[
                        (l['tradingsymbol'],l.get('last_trade')) for l in c['legs']]:
                    try:
                        age=(at-timestamp(stamp)).total_seconds()
                        if not -1<=age<=15:
                            reason='over 15s' if age>15 else 'future timestamp'
                            stale.append(f'{label} ({age:.2f}s · {reason})')
                    except (AttributeError,ValueError,TypeError,KeyError):
                        stale.append(label+' (no timestamp)')
                if stale:
                    c['blocks'].append('Quote freshness · '+', '.join(stale))
            c['funding']=dict(funds=m.get('funds'),cash=m.get('cash'),equity=m.get('margin'),
                              capacity=m.get('nhc_capacity'),remaining=m.get('remaining'),premium=(c.get('quick') or {}).get('premium'))
            c['blocks']=list(dict.fromkeys(c['blocks']))
            c['eligible']=bool(c['eligible'] and not c['blocks'])
            # A scan is indicative. A stale scan can request fresh review, never authorization.
            if action=='scan' and not m.get('research'):
                age_blocks={'Stale spot or option LTP. Refresh prices.', 'Stale leg quotes',
                            'Refresh expired quotes','Market snapshot expired','Quotes are not synchronized'}
                c['refresh_review']=bool(c['blocks']) and all(
                    b in age_blocks or b.startswith('Quote freshness · ') for b in c['blocks'])
            r.update(c)
        except ValueError as exc:
            r['blocks'].append(str(exc))
    if action=='scan':
        calls=sum(l.get('oi') or 0 for l in m['chain'].values() if l['instrument_type']=='CE')
        puts=sum(l.get('oi') or 0 for l in m['chain'].values() if l['instrument_type']=='PE')
        m['pcr']=puts/calls if calls and puts else None
        valid=[r for r in rows if r['eligible'] and not r['gap']['breach']
               and r['gap']['worst']>-r['stop']]
        opening=info.get('range',{})
        iv=info.get('iv',{})
        if ('breakout' in opening.get('status','').lower() or (iv.get('m15') or 0)>=.75
                or (info.get('rank') or 0)>=90 and (info.get('absorbed') or 0)<70):
            valid=[]
        if p['method']!='AUTO':
            valid=[r for r in valid if r['name']==p['method']]
        if m['regime']!='SIDEWAYS':
            valid=[r for r in valid if r['name']!='Fly']
        preferred=max(valid,key=lambda r:(r['gap']['worst']/r['loss'],r['ratio']),default=None)
        action_label=('INSUFFICIENT DATA' if not p90 or (not eq and p['method']=='Fly') or m['quality']!='LIVE' else
                      'NO TRADE' if not any(r['eligible'] for r in rows) else
                      'WAIT FOR CONFIRMATION' if not preferred else
                      'CHANGE STRIKE' if selection and selection.get('symbols')!=preferred['symbols'] else 'TRADE')
        return dict(action=action_label,opening=dict(**opening,gap=info.get('percent'),previous=info.get('previous'),
                                 absorbed=info.get('absorbed'),rank=info.get('rank')),iv=iv,
                    rows=rows,expiries=choices,expiry=expiry,equilibrium=eq,p90=p90,gap_count=study.get('count'),
                    recommendation=preferred['name'] if preferred else 'NO TRADE',
                    market={k:m.get(k) for k in ('spot','asof','quality','regime','iv','future','frames','futures_metrics','weights','funds','vix','atm','move','pcr','expiry_future')})
    c=rows[0]
    if owned:
        require(c.get('legs'), 'Entry contracts unavailable')
        return dict(selected=c)
    if action=='preview':
        return simulation(c)
    require(c['eligible'],' · '.join(c['blocks']) or 'Not eligible')
    if action=='review':
        return dict(selected=c,id=(coord or repo).review(c))
    require(c['margin']<=old['margin'] and c['stage_loss']<=old['stage_loss'],'Margin or stage risk increased')
    row=start(repo,body['id'],c,clock())
    return dict(id=row['id'],state=row['state'])


def simulation(c):
    """Read-only rehearsal. No adapter, repository or order identifier is accepted."""
    from .hcredit_monitor import auto_close_reason, cutoff, time_policy
    orders=c.get('order_payloads',[])
    report=dict(test=True,orders=orders,blocks=c['blocks'],margin=c.get('margin'),broker_writes=0)
    if len(orders)!=4:
        return report
    from .hcredit import rehearse
    dry=rehearse(c)
    report.update(logs=dry['logs'],simulated=dry['simulated'],closed=dry['closed'])
    buys,sells=orders[:2],orders[2:]
    require(all(l['transaction_type']=='BUY' for l in buys) and
            all(l['transaction_type']=='SELL' for l in sells),'Unexpected execution sequence')
    h=c['hcredit']
    row=dict(preview=c,legs=orders,state='OPEN',id='SIMULATED')
    auth=dict(id=row['id'],ack=True,mode='PAPER',expiry=c['expiry'],target=h['target'],stop=h['stop'],
              profit=True,loss=True,time=True)
    value=dict(covered=True,incomplete=False,asof=True,hc_limits=orders,prices=orders,target_inr=c['target'],
               loss_trigger=c['stop'],held=time_policy(row)['hold_sessions'])
    scenarios=[auto_close_reason(row,dict(value,net=net),auth,'PAPER') for net in (c['target'],-c['stop'])]
    row['hc_auth']=dict(timing=time_policy(row))
    if cutoff(row,value,datetime.now(IST),{}):
        scenarios.append('TIME_EXIT')
    return dict(report,simulated_triggers=scenarios,simulated_entry=[l['tradingsymbol'] for l in orders],
                simulated_close=[dict(l,transaction_type='BUY' if l in sells else 'SELL',price='refresh at exit')
                                 for l in sells+buys])


def research(raw,params,now):
    """Replay observed NIFTY chains with dated fees. No interpolated fills or strategy promotion."""
    from datetime import date
    from collections import defaultdict
    from nifty_options_engine.directional_trend import timestamp
    from .hcredit_backtest import charge,exit_path
    from .hcredit_history import split,stats
    p=settings(params)
    require(isinstance(raw,dict) and isinstance(raw.get('samples'),list) and 0<len(raw['samples'])<=2000,
            'Supply 1–2000 historical option samples.')
    days=[date.fromisoformat(d) for d in raw['sessions']]
    require(days and days==sorted(set(days)) and days[-1]<=now.date(),'Check historical session calendar.')
    calendar={d:i for i,d in enumerate(days)}
    groups=defaultdict(list)
    seen=set()
    schedules=raw['schedules']
    for s in raw['samples']:
        start=timestamp(s['decision']).astimezone(IST)
        day=start.date()
        expiry=date.fromisoformat(s['expiry'])
        dte=(expiry-day).days
        require(day in calendar and start<now and 21<=dte<=35 and s['chain_complete'] is True
                and s['calendar_verified'] is True and timestamp(s['regime_asof'])<=start
                and 0<=(start-timestamp(s['spot_asof'])).total_seconds()<=5 and s['spot']>0
                and timestamp(s['margin_asof'])<=start and s['lots']==p['lots']
                and 0<s['margin']<=s['funds']*.5,'Invalid historical inputs')
        cfg=settings(dict(p,width=p['width'] if s['strategy']=='Safe' else s['width'],method='AUTO'))
        if s['strategy']=='Safe':
            keys=safe_keys(s['spot'])
            cfg['width']=max(abs(keys[i][0]-keys[i+1][0]) for i in (0,2))
        identity=(day,s['strategy'],cfg['width'],s['expiry'])
        require(identity not in seen,'Duplicate strategy observation')
        seen.add(identity)
        chain={}
        for symbol,l in s['chain'].items():
            require(l['tradingsymbol']==symbol and symbol.startswith('NIFTY') and l['underlying']=='NIFTY'
                    and l['expiry']==s['expiry'] and l['instrument_type'] in ('PE','CE')
                    and 0<l['bid']<=l['ask'] and type(l['lot_size']) is int and l['lot_size']>0,
                    'Invalid archived listing')
            age=(start-timestamp(l['asof'])).total_seconds()
            require(0<=age<=5,'Stale or future entry depth')
            chain[symbol]=dict(l,age=age)
        require(len({(l['strike'],l['instrument_type']) for l in chain.values()})==len(chain),'Duplicate strike')
        _,rows=strikes(dict(spot=s['spot'],expiry=s['expiry'],chain=chain),cfg)
        require(any(r['name']==s['strategy'] and r.get('symbols')==s['symbols'] for r in rows),
                'Archive does not reproduce selected contracts')
        legs=[chain[x] for x in s['symbols']]
        qty=legs[0]['lot_size']*p['lots']
        require(all(l['lot_size']*p['lots']==qty and min(l['bid_qty'],l['ask_qty'])>=qty for l in legs),
                'Incomplete depth')
        buy=sum(l['ask']*qty for l in legs[::2])
        sell=sum(l['bid']*qty for l in legs[1::2])
        fee=charge(schedules,day,buy,sell,4)
        costs=fee+charge(schedules,day,sell,buy,4)
        credit=sell-buy
        profit=credit-costs
        loss=cfg['width']*qty-profit
        widths=[abs(a['strike']-b['strike']) for a,b in zip(legs[::2],legs[1::2])]
        require(all(w in NHC.gaps for w in widths),'Unsupported historical hedge width')
        stage=max([loss,buy+costs]+[buy+costs+(w-l['bid'])*qty for w,l in zip(widths,legs[1::2])])
        cap=min(25000,10000*p['lots'])
        wings=[(w+a['ask']-b['bid'])*qty+costs/2 for w,a,b in zip(widths,legs[::2],legs[1::2])]
        if (profit<p['credit']*p['lots'] or not 0<loss<=min(cap,p['loss']*p['lots']) or stage>cap or
                any(not 0<v<=min(cap,p[side]*p['lots']) for side,v in zip(('pe','ce'),wings))):
            continue
        for hold in CHOICES['days']:
            for capture in CHOICES['target']:
                target,stop=profit*capture/100,loss*p['stop']/100
                if target<stop*p['ratio']:
                    continue
                row=exit_path(s,dict(p,days=hold),schedules,calendar,now,start,expiry,s['strategy'],
                              s['symbols'],qty,s['margin'],credit,loss,fee,0,target,stop,False)
                group=(s['strategy'],cfg['width'],21+5*((dte-21)//5),hold,capture,s['regime'])
                groups[group].append(row)
    result=[]
    for key,rows in groups.items():
        rows.sort(key=lambda r:r['end'])
        result.append(dict(key=key,overall=stats(rows),evaluation=split(rows),
                           fees=sum(r['fees'] for r in rows),
                           hit=100*sum(r['exit_reason']=='PROFIT_TARGET' for r in rows)/len(rows)))
    return dict(groups=result)

