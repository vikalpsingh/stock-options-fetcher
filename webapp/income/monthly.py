"""Manual and scheduled research. No reference to the order submission path."""
import hashlib
import logging
import threading
import time
from datetime import timedelta
from income_cash_repository import Repository
from income_cash_policy import cash_state, stock_master, fresh, SEEDS
from nifty_options_engine.market_session import get_nse_market_session
from .monthly_store import latest, save, ranking, evidence, connect, performance
from .monthly_score import price_metrics, score, RULES
from .monthly_pe import contracts, evaluate_put, exposures, fund

MASTER=tuple(dict.fromkeys([*SEEDS,'TDPOWERSYS','HBLENGINE']))
ACTIONS=('master','generate','evaluate','refresh')
LOG=logging.getLogger(__name__)


def research(kite,profile,path,nfo,nse,action,clock,greeks,wait=time.sleep):
    if action not in ACTIONS:raise ValueError('Unknown monthly research request')
    now=clock()
    repo=Repository(path)
    config,watch,_=repo.settings(profile)
    names=sorted(set(MASTER)|set(watch))
    today=now.date()
    month=today.isoformat()[:7]
    previous=latest(path,profile,(today.replace(day=1)-timedelta(days=1)).isoformat()[:7])
    saved=latest(path,profile,month)
    facts=evidence(path,profile,now)
    identity=kite.profile().get('user_id')
    if not identity:raise ValueError('Kite account identity unavailable')
    account=hashlib.sha256(str(identity).encode()).hexdigest()
    by_name={m['tradingsymbol']:m for m in nse if m.get('exchange')=='NSE'}
    master=stock_master(nfo,nse)
    report=dict(at=now.isoformat(),action=action,rows=[],top=[],warnings=[],opportunities=[],account=account)
    if action in ('master','generate'):
        spots=kite.quote(['NSE:'+s for s in names]+['NSE:NIFTY 50'])
        def prices(s):
            token=by_name[s]['instrument_token']
            wait(.38)
            raw=kite.historical_data(token,today-timedelta(days=1830),today,'day')
            q=spots.get('NSE:'+s,{})
            session=get_nse_market_session(clock())
            if not fresh(q,clock()):
                stamp=str(q.get('timestamp',''))[:10]
                if session['regular_session_open'] or not stamp or stamp!=session['last_trading_date']:
                    raise ValueError('Stale stock CMP')
            result=price_metrics(raw,now,float(q['last_price']))
            result['quote_at']=str(q.get('timestamp'))
            return result
        try:
            benchmark=prices('NIFTY 50')
        except Exception:
            benchmark=None
            report['warnings'].append('NIFTY benchmark unavailable')
        for s in names:
            row=dict(symbol=s,decision='DATA INSUFFICIENT',thesis='DATA_INSUFFICIENT',**facts.get(s,{}))
            report['rows'].append(row)
            try:
                p=row['price']=prices(s)
            except Exception:
                row['error']='Kite CMP or completed daily history unavailable'
                continue
            try:
                f=row.get('facts',{})
                if s in ('PFC','BAJFINANCE') and f.get('lender')!=1:
                    raise ValueError('Verified lender metrics required')
                row.update(score(f,p))
                if benchmark:
                    p.update(relative_drawdown=p['correction']-benchmark['correction'],
                             relative_5=p['return_5']-benchmark['return_5'],
                             relative_20=p['return_20']-benchmark['return_20'])
                if 'sector_drawdown' in f:p['sector_relative']=p['correction']-f['sector_drawdown']
                row['market_risk']=not benchmark or (benchmark['regime']=='BEAR' and benchmark['return_5']<-RULES.max_market_drop) or f.get('sector_breakdown')!=0
            except (ValueError,ArithmeticError) as exc:
                row['error']=str(exc)
        ranking(report['rows'],previous)
        if action=='generate':
            report['top']=[r['symbol'] for r in report['rows'] if r.get('monthly_rank')]
            report['selected_at']=now.isoformat()
        else:
            # Evaluating research alone never rotates an already generated list.
            report['top']=[s for s in saved.get('top',[]) if s in names] if saved.get('account')==account else []
            report['selected_at']=saved.get('selected_at')
        report['research_at']=now.isoformat()
        report['benchmark_ok']=bool(benchmark)
    else:
        if saved.get('account')!=account or not saved.get('top'):
            raise ValueError('Generate a qualifying Monthly Top 10 for this account first.')
        report.update({k:saved[k] for k in ('rows','top','research_at','selected_at','benchmark_ok')})
        for r in report['rows']:
            for k in ('choice','pe_error','comparisons'):r.pop(k,None)
    try:
        positions=kite.positions()['net']
        orders=kite.orders()
        cash=cash_state(kite.margins(),positions,orders,master,config)
    except Exception:
        cash=cash_state(None,None,None,master,config)
    report['cash']={k:cash.get(k) for k in ('cash','reserve','remaining','error')}
    if cash.get('error'):report['warnings'].append(cash['error'])
    if action in ('evaluate','refresh'):
        # A research request never clears an execution reservation.
        with repo.connect() as db:
            exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='income_cash_pending'").fetchone()
            pending=exists and db.execute("SELECT 1 FROM income_cash_pending WHERE profile=?",(account,)).fetchone()
        if pending:
            report['warnings'].append('Resolve outstanding cash reservations')
        if report['research_at'][:10]!=today.isoformat():
            report['warnings'].append('Evaluate Master Watchlist again today for current technicals')
        if not report['benchmark_ok']:report['warnings'].append('Refresh NIFTY benchmark')
        sectors={s:v['sector'] for s,v in facts.items()}
        try:
            portfolio=exposures(kite.holdings(),sectors,cash)
            report['holding_value']=float(sum(portfolio[0].values()))
        except Exception:
            portfolio=None
            report['warnings'].append('Unverified holdings or cash')
        rows={r['symbol']:r for r in report['rows']}
        selected=[rows[s] for s in report['top']]
        spots=kite.quote(['NSE:'+s for s in report['top']])
        chosen=[]
        for r in selected:
            s=r['symbol']
            if not r.get('strict') or r.get('blocked') or not r.get('monthly_rank'):
                r['pe_error']='STRICT_INVESTMENT_CRITERIA_FAIL'
                continue
            current=facts.get(s,{})
            if not current or any(current[k]!=r[k] for k in ('facts','sector','sources')):
                r['pe_error']='Evidence changed or stale. Evaluate master again.'
                continue
            try:
                cmp=float(spots['NSE:'+s]['last_price'])
                options=contracts(master,s,today,cmp)
            except (KeyError,ValueError,TypeError):options=[]
            if not options:
                r['pe_error']='No verified CMP or listed current/next-month PE ≥25 DTE and ≥8% OTM'
                continue
            r['exposure']=min(1,float(portfolio[1].get(r['sector'],0)/portfolio[2])) if portfolio and portfolio[2]>0 else 1
            chosen.extend(options)
        history=performance(path,profile,now)
        wait(1.05)
        quotes=kite.quote(['NFO:'+m['tradingsymbol'] for m in chosen]) if chosen else {}
        candidates=[]
        for m in chosen:
            s=m['name']
            try:
                q=quotes['NFO:'+m['tradingsymbol']]
                result=evaluate_put(m,q,spots['NSE:'+s],rows[s],watch.get(s,{}),clock(),config,greeks,history)
            except (ValueError,KeyError,IndexError,TypeError,ArithmeticError):
                result=dict(symbol=s,contract=m['tradingsymbol'],eligible=False,reasons=['DATA INSUFFICIENT · depth, IV or evidence'])
            candidates.append(result)
        if not report['warnings'] and portfolio:
            report['opportunities']=fund(kite,candidates,cash,config,portfolio)
        for r in selected:
            options=[x for x in candidates if x['symbol']==r['symbol']]
            if options:
                r['comparisons']=[{k:x.get(k) for k in ('contract','bid','delta','score','reasons')} for x in options]
                r['choice']=next((x for x in report['opportunities'] if x['symbol']==r['symbol']),
                                 max(options,key=lambda x:(-len(x['reasons']),x.get('score',0))))
                if not r['choice']['reasons'] and report['warnings']:r['pe_error']='Funding or research verification required'
        if any(not fresh({'timestamp':x['timestamp']},clock()) or not fresh(spots['NSE:'+x['symbol']],clock())
               for x in report['opportunities']):
            report['warnings'].append('Quotes expired during checks. Refresh live premiums.')
            report['opportunities']=[]
    report['at']=clock().isoformat()
    report['limits']={s:watch.get(s,{}) for s in names}
    report['config']=config
    save(path,profile,report)
    return report


def schedule(path,now,run):
    """Called from the existing scheduler. Never delay its risk-monitor thread."""
    session=get_nse_market_session(now)
    month=now.date().isoformat()[:7]
    prev=session.get('last_trading_date')
    if not session['regular_session_open'] or not prev or prev[:7]==month or now.hour<10:return
    with connect(path) as db:
        owners=[p for p, in db.execute("SELECT profile FROM income_monthly_schedule WHERE enabled=1 AND claimed IS NOT ?",(month,))]
        for owner in owners:
            if not db.execute("UPDATE income_monthly_schedule SET claimed=? WHERE profile=? AND enabled=1 AND claimed IS NOT ?",
                              (month,owner,month)).rowcount:continue
            def job(profile=owner):
                try:run(profile,'generate')
                except Exception as exc:LOG.warning('INCOME monthly research failed %s',type(exc).__name__)
            threading.Thread(target=job,daemon=True,name='income-monthly').start()



def handle(path,profile,action,form,now,run):
    def get(k):return (form.get(k) or [''])[0]
    if get('kite_profile')!=profile:raise PermissionError('Refresh the selected Kite profile')
    if action in ACTIONS:
        run(profile,action)
        return 'Monthly research refreshed. No order submitted.'
    if action=='schedule':
        with connect(path) as db:
            db.execute("""INSERT INTO income_monthly_schedule(profile,enabled) VALUES(?,?)
                          ON CONFLICT(profile) DO UPDATE SET enabled=excluded.enabled""",
                       (profile,int(get('monthly_auto')=='yes')))
        return 'Monthly research schedule saved.'
    if action=='limits':
        repo=Repository(path)
        cfg=repo.settings(profile)[0]
        for key in ('stock_cap_pct','sector_cap_pct'):
            cfg[key]=get('monthly_'+key)
        repo.configure(profile,cfg)
        return 'Exposure settings saved. Regenerate the monthly list.'
    if get('monthly_verified')!='yes':raise ValueError('Verify sources and identity before import')
    if action=='import':
        from investing.fundamentals import import_observations
        from investing.repository import InvestingRepository
        batch=import_observations(get('monthly_input'),'csv')
        store=InvestingRepository(path)
        store.ensure_schema()
        count=store.import_batch(profile,batch)
        return f'Imported {count} observations into Investing. Regenerate the monthly list.'
    if action=='outcomes':
        from .monthly_store import import_results
        import_results(path,profile,get('monthly_input'),now)
        return 'Outcomes imported. Refresh PE opportunities.'
    raise ValueError('Unknown monthly action')

