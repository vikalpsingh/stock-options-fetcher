"""BANKNIFTY PAPER workflow. Only the simulator is reachable from this module."""
import json
import threading
from contextlib import closing, contextmanager
import logging
from datetime import datetime, date, timedelta
from math import ceil
from kite_broker_adapter import KiteBrokerAdapter
from nifty_options_engine.market_session import get_nse_market_session
from nifty3.performance import summary
from trade_protected_execution import (ProtectedExecutionRepository, submit_basket_hedges,
    confirm_basket_shorts, reconcile_basket, submit_basket_exit, basket_remaining, _basket_order)
from .engine import liquidation,require,expiry_payoff
from .market import quotes

from .index_spec import BANK, PLUS
from .sequence import serial, check_plan, send_next
PREFIX='BANKNIFTY/PAPER/'
LOG=logging.getLogger(__name__)


class Journal(ProtectedExecutionRepository):
    def __init__(self,path,account,desk=BANK):
        super().__init__(path)
        self.desk=desk
        self.owner=desk.paper+account
        with self.connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS banknifty_audit(
                seq INTEGER PRIMARY KEY, owner TEXT, basket TEXT, event TEXT,
                at TEXT DEFAULT CURRENT_TIMESTAMP, data TEXT)""")
            c.execute('CREATE INDEX IF NOT EXISTS bn_owner ON banknifty_audit(owner,basket,seq)')

    @contextmanager
    def connect(self):
        with closing(super().connect()) as db, db:
            yield db

    def claim_basket(self, record):
        # One simulated position per account, even across disjoint symbols.
        fresh=self.prepared
        require(record['id']==fresh['id'] and record['version']==fresh['version'],'Review changed.')
        updated=dict(fresh,version=fresh['version']+1,state='VALIDATED')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for item in db.execute('SELECT data FROM trade_protected_execution WHERE account_id=?',(self.owner,)):
                require(json.loads(item[0])['state'] in ('REVIEW','CLOSED'),'A PAPER basket is already in progress.')
            changed=db.execute('UPDATE trade_protected_execution SET data=?, version=? WHERE id=? AND account_id=? AND version=?',
                (json.dumps(updated,allow_nan=False),updated['version'],record['id'],self.owner,record['version']))
            require(changed.rowcount==1,'Review changed.')
        return updated

    def audit(self,event,data,basket=''):
        with self.connect() as c:
            c.execute('INSERT INTO banknifty_audit(owner,basket,event,data) VALUES (?,?,?,?)',
                      (self.owner,basket,event,json.dumps(data,allow_nan=False)))

    def save(self,row):
        saved=super().save(row)
        self.audit(saved['state'],dict(version=saved['version'],orders=orders(saved)),saved['id'])
        return saved

    def records(self):
        return [r for r in self.recent_baskets(self.owner) if r['mode']=='PAPER']

    def active(self):
        return [r for r in self.records() if r['state'] not in ('REVIEW','CLOSED')]

    def review(self,c):
        require(c['eligible'],'Resolve blocking checks first.')
        c=dict(c,legs=sorted(c['legs'],key=lambda l:l['transaction_type']),model='BN-1' if self.desk==BANK else 'NP-1')
        r=self.create_basket_review(self.owner,c,'PAPER')
        self.audit('REVIEW',c,r['id'])
        return r['id']


def orders(row):
    return [dict(side=l['payload']['transaction_type'],symbol=l['payload']['tradingsymbol'],
                 status=l['status'],quantity=l['payload']['quantity'],price=l['payload']['price'],filled=l['filled'],
                 average=l['average'],order=l['order_id']) for l in row['legs']+row.get('exit_legs',[])]


def mark(row,book,now):
    c=row['preview']
    closed=row['state']=='CLOSED'
    realized=0
    unrealized=0
    prices={}
    remaining=[]
    contracts={l['tradingsymbol']:l for l in c['legs']}
    for leg in row['legs']:
        p=leg['payload']
        symbol=p['tradingsymbol']
        sign=1 if p['transaction_type']=='BUY' else -1
        for exit_leg in row.get('exit_legs',[]):
            if exit_leg['payload']['tradingsymbol']==symbol:
                realized+=sign*(exit_leg['average']-leg['average'])*exit_leg['filled']
        left=basket_remaining(row,leg)
        if not left:
            continue
        remaining.append(dict(contracts[symbol],quantity=left,price=leg['average']))
        cash=liquidation(book.get('NFO:'+symbol,{}),sign*left,now)
        if cash is None:
            unrealized=None
        else:
            # Use worst consumed level for a bounded, fully marketable simulated LIMIT.
            side='buy' if sign>0 else 'sell'
            n=left
            for level in book['NFO:'+symbol]['depth'][side]:
                if level['price']>0 and level['quantity']>0:
                    n-=level['quantity']
                    if n<=0:
                        prices[symbol]=level['price']
                        break
            if unrealized is not None:
                unrealized+=cash-sign*left*leg['average']
    gross=realized+unrealized if unrealized is not None else None
    net=gross-c['costs'] if gross is not None else None
    wings=sorted({l['payload']['tradingsymbol'][-2:] for l in row['legs'] if basket_remaining(row,l)})
    profile=None
    if remaining:
        curve=expiry_payoff(remaining,c['costs']-realized,c['spot'])
        if curve.get('points') and not curve['uncovered'] and curve['peak']!=float('inf'):
            profile={k:curve[k] for k in ('peak','loss','roots','points')}
    from .market import SPOT, get_quote_age_seconds, finite
    quote=book.get(c.get('spot_key',SPOT),{})
    age=get_quote_age_seconds(quote,now) if quote else None
    spot=finite(quote.get('last_price')) if age is not None and -1<=age<=15 else None
    entry=sum(l['average']*l['filled']*(1 if l['payload']['transaction_type']=='SELL' else -1) for l in row['legs'])
    covered=all(sum(h['quantity'] for h in remaining if h['transaction_type']=='BUY' and
                 h['option_type']==s['option_type'] and h['expiry']==s['expiry'] and
                 (h['strike']-s['strike'])*(1 if s['option_type']=='CE' else -1)>0)>=s['quantity']
                 for s in remaining if s['transaction_type']=='SELL')
    complete=all(l['filled']==l['payload']['quantity'] for l in row['legs'])
    started=row.get('basket_consent') or row['reviewed_at']
    minutes=(datetime.fromisoformat(row['closed_at'])-datetime.fromisoformat(started)).total_seconds()/60 if row.get('closed_at') else None
    approved=row.get('approval_v6') or c.get('quick') or {}
    hc={}
    if c.get('hcredit'):
        from .hcredit import position
        hc=position(row,book,now,entry,complete,net,spot,prices)
    return dict(**hc,income=c.get('income'),touches=row.get('observed_touches',[]),incomplete=not complete,
                holding_minutes=minutes if minutes is not None and minutes>=0 else None,
                execution_slippage=approved['initial_net']+c['costs']-entry if complete and 'initial_net' in approved else None,
                execution_metrics=row.get('execution_metrics'),entry_spot=c.get('spot'),exit_days=(c['policy'].get('risk') or {}).get('exit_days',7),lots=c.get('lots'),profile=profile,wings=wings,holding=c['policy'].get('holding'),entry_credit=entry if any(l['filled'] for l in row['legs']) else None,
                spot=spot,closing_wing=row.get('closing_wing'),covered=covered,dte=(datetime.fromisoformat(c['expiry']).date()-now.date()).days,
                strikes=[dict(side=l['transaction_type'],strike=l['strike'],kind=l['option_type'],symbol=l['tradingsymbol'],qty=l['quantity']*(1 if l['transaction_type']=='BUY' else -1)) for l in remaining],slippage=c['slippage'],id=row['id'],state=row['state'],strategy=c['strategy_type'],expiry=c['expiry'],
                target=c['target'],stop=c['stop'],orders=orders(row),realized=realized,unrealized=unrealized,
                net=net,gross=gross,fees=c['costs'],prices=prices,margin=c['margin'],risk=c['loss'],
                reason=row.get('exit_reason',''),opened=row['reviewed_at'],closed=row.get('closed_at'),
                margin_return_pct=100*net/c['margin'] if net is not None and c['margin'] else None,
                risk_return_pct=100*net/c['loss'] if net is not None and c['loss'] else None,
                mae=row.get('mae'),mfe=row.get('mfe'),regime=c.get('regime'))


def start(repo,key,fresh,now,serial_ack=False):
    row=repo.get(repo.owner,key)
    original=row['preview']
    require(row['mode']=='PAPER' and row['state']=='REVIEW','Already submitted. Refresh orders.')
    require(10<=(now-datetime.fromisoformat(row['reviewed_at'])).total_seconds()<=90,'Review for ten seconds or renew the expired review.')
    require(fresh['eligible'] and fresh['id']==original['id'] and fresh['expiry']==original['expiry']
            and fresh['policy']==original['policy'] and fresh['loss']<=original['loss']
            and fresh['credit']>=original['credit'],'Market or risk changed. Review again.')
    if original.get('quick'):
        from .quick import verify_clock
        verify_clock(row,now)
        require(fresh.get('quick') and fresh['target']==original['target'] and fresh['margin']<=original['margin']
                and fresh['order_payloads']==original['order_payloads'],'Prices or funding changed. Review again.')
    current=sorted(fresh['legs'],key=lambda l:l['transaction_type'])
    for old,new in zip(original['legs'],current):
        require(all(old[k]==new[k] for k in ('instrument_token','tradingsymbol','quantity','transaction_type','strike','tick_size')),
                'Instrument changed. Review again.')
    row.update(authorized=True,preview=dict(fresh,legs=current,model='BN-1' if repo.desk==BANK else 'NP-1'))
    for leg,payload in zip(row['legs'],fresh['order_payloads']):
        leg['payload']=payload
    repo.prepared=row
    broker=KiteBrokerAdapter(paper_trading=True)
    def validate(record,stage):
        require((record.get('authorized') or stage=='ENTRY' and record['id']==key) and record['mode']=='PAPER' and fresh['eligible'],'PAPER approval missing.')
    if serial(original):
        require(serial_ack is True and repo.desk==BANK and check_plan(original)==check_plan(row['preview'])
                and fresh['stage_loss']<=original['stage_loss'],'Confirm the current optimized sequence.')
        row['serial_consent']=True
        row=repo.claim_basket(row)
        from time import monotonic
        hc=original.get('hcredit') or {}
        for _ in range(4):
            started=monotonic()
            send_next(repo,row,broker,validate)
            row=reconcile_basket(repo,repo.owner,key,broker)
            if row['state'] in ('RECONCILIATION_REQUIRED','RECOVERY_READY','CLOSED','OPEN'):
                break
            if hc.get('smart') and monotonic()-started>=hc['timeout']:
                return repo.save(dict(row,state='RECOVERY_READY',serial_consent=False,
                                      entry_stop='PAPER fill timeout · review remaining positions'))
        return row
    submit_basket_hedges(repo,repo.owner,key,broker,validate,True,now)
    return advance_entry(repo,key,broker,validate)


def advance_entry(repo,key,broker,validate):
    row=reconcile_basket(repo,repo.owner,key,broker)
    if row['state']=='HEDGE_FILLED':
        confirm_basket_shorts(repo,repo.owner,key,broker,validate,True)
        row=reconcile_basket(repo,repo.owner,key,broker)
    return row


def close(repo,key,book,now,reason):
    broker=KiteBrokerAdapter(paper_trading=True)
    row=repo.get(repo.owner,key)
    require(row['mode']=='PAPER' and row.get('authorized') and row['state'] not in ('REVIEW','CLOSED'),
            'Select an active PAPER basket.')
    if not row.get('exit_reason'):
        row.update(exit_reason=reason)
        row=repo.save(row)
        repo.audit('EXIT_REQUESTED',dict(reason=reason),key)
    def validate(record,stage):
        require(record['mode']=='PAPER' and record.get('exit_reason') and get_nse_market_session(now)['regular_session_open'],
                'Waiting for regular trading session.')
        if stage=='EXIT_HEDGES':
            require(all(basket_remaining(record,l)==0 for l in record['legs'] if l['payload']['transaction_type']=='SELL'),
                    'Short fills not verified.')
    for _ in range(2):
        row=reconcile_basket(repo,repo.owner,key,broker)
        if row['state'] not in ('OPEN','SHORT_CLOSED_HEDGE_OPEN','HEDGE_FILLED','RECOVERY_READY','EXIT_RECOVERY_READY'):
            return row
        snapshot=mark(row,book,now)
        prices=snapshot['hc_limits'] if row.get('hc_auto_cmp') else snapshot['prices']
        hedges=row['state']=='SHORT_CLOSED_HEDGE_OPEN'
        submit_basket_exit(repo,repo.owner,key,broker,validate,prices,True,hedges)
    return reconcile_basket(repo,repo.owner,key,broker)


def close_wing(repo,row,book,now,wing):
    # User-selected PAPER wing only. Preserve fills in the original basket.
    require(row['mode']=='PAPER' and row.get('authorized') and not row.get('exit_reason')
            and row['state'] in ('OPEN','EXIT_RECOVERY_READY','SHORT_CLOSED_HEDGE_OPEN'),
            'Reconcile the active basket first.')
    require(wing in ('PE','CE') and get_nse_market_session(now)['regular_session_open'],
            'Select a wing during the regular session.')
    symbols=[l['payload']['tradingsymbol'] for l in row['legs']
             if l['payload']['tradingsymbol'].endswith(wing)]
    require(len(symbols)==2 and len(row['legs'])==4,'Select an iron condor wing.')
    prices=mark(row,book,now)['prices']
    require(all(s in prices for s in symbols),'Both wing quotes must be fresh with sufficient depth.')
    broker=KiteBrokerAdapter(paper_trading=True)
    for i,side in enumerate(('BUY','SELL')):
        pair=[l for l in row['legs'] if l['payload']['tradingsymbol'] in symbols]
        short=next(l for l in pair if l['payload']['transaction_type']=='SELL')
        long=next(l for l in pair if l['payload']['transaction_type']=='BUY')
        if i:
            require(basket_remaining(row,short)==0,'Short buyback unconfirmed.')
        entry=long if i else short
        payload=entry['payload']
        qty=basket_remaining(row,entry)
        require(qty>0 and qty<=basket_remaining(row,long),'Review remaining wing allocation.')
        row.setdefault('exit_legs',[]).append(dict(
            payload=dict(payload,transaction_type=side,quantity=qty,price=prices[payload['tradingsymbol']]),
            tag='BW'+row['id'][:14]+wing+str(i),order_id='',status='SUBMITTING',filled=0,average=0))
        row['state']='EXIT_PENDING'
        row=repo.save(row)
        _basket_order(row,row['exit_legs'][-1],broker)
        repo.save(row)
        row=reconcile_basket(repo,repo.owner,row['id'],broker)
        if row['exit_legs'][-1]['status']!='COMPLETE':
            return row
    if row['state']=='EXIT_RECOVERY_READY':
        row['state']='OPEN'
    row['last_wing_close']=wing
    return repo.save(row)


def monitor(repo,kite,clock,manual=None,wing=None,hc_auto=None):
    active=repo.active()
    if manual:
        require(any(r['id']==manual for r in active),'PAPER basket unavailable.')
    if not active:
        return []
    try:
        book=quotes(kite,[repo.desk.spot]+['NFO:'+p['tradingsymbol'] for r in active for p in r['preview']['order_payloads']])
    except Exception as exc:
        LOG.warning('BANKNIFTY_DEPTH_UNAVAILABLE type=%s',type(exc).__name__)
        book={}
    now=clock()
    session=get_nse_market_session(now)
    output=[]
    for row in active:
        key=row['id']
        if row['state'] in ('HEDGE_PENDING','SHORT_PENDING','EXIT_PENDING','VALIDATED','PARTIALLY_CLOSED'):
            row=reconcile_basket(repo,repo.owner,key,KiteBrokerAdapter(paper_trading=True))
        c=row['preview']
        value=mark(row,book,now)
        if c.get('income'):
            from .income import observe
            if observe(row,value['spot']):
                row=repo.save(row)
        net=value['net']
        reason=row.get('exit_reason')
        if key==manual and wing:
            row=close_wing(repo,row,book,now,wing)
            output.append(mark(row,book,now))
            continue
        if key==manual:
            reason='MANUAL'
        if row['state']=='OPEN' and session['regular_session_open']:
            if hc_auto and not reason and c.get('hcredit'):
                from .hcredit_monitor import auto_close_reason
                reason=auto_close_reason(row,value,hc_auto,'PAPER')
                if reason:
                    row['hc_auto_cmp']=True
            auto=c['policy'].get('auto') is True
            if net is not None:
                row['mae']=min(net,row.get('mae',net))
                row['mfe']=max(net,row.get('mfe',net))
                row=repo.save(row)
                trigger='PROFIT_TARGET' if net>=c['target'] else 'STOP_LOSS' if net<=-c['stop'] else None
                if trigger and not reason:
                    if auto:
                        reason=trigger
                    else:
                        value['reason']=trigger+' reached. Manual close required.'
            # Dynamic PAPER consent includes the desk's time exit only.
            # Target and stop automation still require separate authorisation.
            timed=bool(row['mode']=='PAPER' and c['policy'].get('hc_dynamic'))
            if (auto or timed) and not reason:
                from .strategy import exit_limits
                minutes,days=exit_limits(c)
                if c['policy'].get('holding')=='INTRADAY':
                    if session['close_time']:
                        hour,minute=map(int,session['close_time'].split(':'))
                        due=now.replace(hour=hour,minute=minute,second=0)-timedelta(minutes=minutes)
                        if now>=due or now.date()>datetime.fromisoformat(row['reviewed_at']).astimezone(now.tzinfo).date():
                            reason='TIME_EXIT'
                elif (date.fromisoformat(c['expiry'])-now.date()).days<=days:
                    reason='TIME_EXIT'
        if reason and row['state']!='CLOSED':
            try:
                row=close(repo,key,book,now,reason)
                value=mark(row,book,now)
            except (PermissionError,ValueError):
                value['reason']='Exit requested. Waiting for verified market depth or recovery.'
                repo.audit('RECOVERY_REQUIRED',dict(reason=reason),key)
        if net is None and not value['reason']:
            value['reason']='MTM unavailable. Verify fresh market depth.'
        output.append(value)
    return output


def history(repo,now):
    rows=[mark(r,{},now) for r in reversed(repo.records()) if r['state']=='CLOSED' and any(l['filled'] for l in r['legs'])]
    stats=summary(rows)
    if rows:
        stats['worst_5pct']=sum(sorted(r['net'] for r in rows)[:ceil(.05*len(rows))])/ceil(.05*len(rows))
    segments={}
    for row in rows:
        if row['net'] is None:
            continue
        group=(row['strategy'],row['holding'],row['regime'])
        segments.setdefault(group,[]).append(row['net'])
    def segment(group,values):
        wins=[v for v in values if v>0]
        losses=[v for v in values if v<0]
        avg=lambda seq:sum(seq)/len(seq) if seq else None
        return dict(strategy=group[0],holding=group[1],regime=group[2],count=len(values),
                    average_win=avg(wins),average_loss=avg(losses),expectancy=avg(values))
    from .income import performance
    from nifty_options_engine.market_session import IST
    monthly=sum(r['net'] for r in rows if r['closed'] and datetime.fromisoformat(r['closed']).astimezone(IST).strftime('%Y-%m')==now.astimezone(IST).strftime('%Y-%m'))
    from .hcredit_monitor import performance as hc_performance
    return dict(hc_stats=hc_performance(rows) if repo.desk==BANK else [],income_modes=performance(rows) if repo.desk==BANK else {},monthly_net=monthly,
                trades=rows[-100:],performance=stats,segments=[segment(k,v) for k,v in segments.items()])


_running=threading.Lock()


def tick(path,client_factory,clock,live_worker=None):
    if not _running.acquire(blocking=False):
        return
    def worker():
        try:
            if live_worker:
                try:
                    live_worker()
                except Exception as exc:
                    LOG.warning('BANKNIFTY_LIVE_WORKER type=%s',type(exc).__name__)
            run_once(path,client_factory,clock)
        except Exception as exc:
            LOG.warning('BANKNIFTY_PAPER_TICK_FAILED type=%s',type(exc).__name__)
        finally:
            _running.release()
    try:
        threading.Thread(target=worker,daemon=True,name='banknifty-paper').start()
    except Exception:
        _running.release()
        raise


def run_once(path,client_factory,clock):
    import sqlite3
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='banknifty_audit'").fetchone():
            return
        accounts=set()
        for desk in (BANK,PLUS):
            owners=db.execute("SELECT account_id,data FROM trade_protected_execution WHERE account_id LIKE ?",(desk.paper+'%',))
            accounts.update((desk,owner[len(desk.paper):]) for owner,data in owners
                            if owner.startswith(desk.paper) and json.loads(data)['state'] not in ('REVIEW','CLOSED'))
    for desk,account in accounts:
        try:
            monitor(Journal(path,account,desk),client_factory(account),clock)
        except Exception as exc:
            LOG.warning('BANKNIFTY_PAPER_MONITOR_FAILED type=%s',type(exc).__name__)

