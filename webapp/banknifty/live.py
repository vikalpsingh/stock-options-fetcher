"""Profile-bound BANKNIFTY live coordinator. No credentials or client data in audit."""
from trade_protected_execution import ProtectedExecutionRepository
from .setup import policy, digest, IST
import logging
from datetime import datetime
from pathlib import Path
import os

from kite_broker_adapter import KiteBrokerAdapter
from nifty_options_engine.market_session import get_nse_market_session
from nifty3.execution import resume_unsent_hedges
from trade_protected_execution import (basket_remaining, confirm_basket_shorts,
    submit_basket_hedges, reconcile_basket, submit_basket_exit)
from .journal import Journal, mark
from .market import require, quotes

LOG=logging.getLogger(__name__)
from .index_spec import BANK, PLUS, NHC
from .sequence import serial, check_plan, send_next
ORIGIN='BANKNIFTY'
TERMINAL={'COMPLETE','REJECTED','CANCELLED'}


def checks(account,kite,settings,config,now,environment,*,diagnostic=False):
    """Same policy for execution and read-only diagnostics. Never serialize broker data."""
    deployment=policy(account,settings)
    expected=deployment.get('binding')
    bound=deployment.get('account')==account
    today=now.astimezone(IST).date().isoformat()
    rows=[]
    def add(label,passed,fix,scope='entry'):
        rows.append(dict(label=label,ok=bool(passed),fix=fix,scope=scope))
    add('Profile LIVE switch',settings.get('BANKNIFTY_LIVE_ENABLED') is True,
        'Kite Setup → Enable LIVE entries for this profile, then save.')
    add('Kite order permission',settings.get('KITE_CONFIRM_LIVE_ORDER')=='YES',
        'Review KITE_CONFIRM_LIVE_ORDER in Kite Setup.','access')
    add('Trading environment',str(environment).upper()=='NORMAL',
        'Verify the server is in NORMAL mode. TEST cannot trade.','access')
    setup_hint=('Kite Setup → BANKNIFTY → Approve today to verify the saved session and enable server execution.'
                if not deployment and 'banknifty_deployment' not in settings else
                'Kite Setup → BANKNIFTY → Server overrides → Enable server execution and save.')
    add('Deployment profile',bound,setup_hint,'access')
    add('Kite account configured',expected,setup_hint,'access')
    profile={}
    if kite is not None and (diagnostic or all(r['ok'] for r in rows if r['scope']=='access')):
        try:
            profile=kite.profile() or {}
        except Exception:
            pass
    add('Kite session',profile.get('user_id'),'Reconnect the selected account in Kite Setup.','access')
    add('Account identity',expected and digest(profile.get('user_id'))==expected,
        'Reconnect the previously bound Kite account.' if expected else setup_hint,'access')
    for key,value in [('exchanges','NFO'),('products','NRML')]:
        add(value+' access',value in (profile.get(key) or []),'Verify derivatives permissions with Kite.','access')
    add('Deployment switch',deployment.get('enabled') is True,setup_hint)
    add('Shared index LIVE permission',config.get('live_enabled') is True,'Review the shared LIVE setting on NIFTY-Positions.')
    add('Daily operator approval',deployment.get('approval')==today,
        'Kite Setup → BANKNIFTY → Approve today after verifying permissions, IP, events and risk for '+today+' IST.')
    return rows,expected


def authorization(account,kite,settings,config,clock,environment):
    def test_day(desk=BANK):
        current=settings() if callable(settings) else settings
        if desk==PLUS:
            return clock().astimezone(IST).date().isoformat() if current.get('NIFTY_CONDOR_TEST') is True else None
        day=policy(account,current).get('live_test_day')
        return day if day==clock().astimezone(IST).date().isoformat() else None
    def permit(entry):
        current=settings() if callable(settings) else settings
        rows,expected=checks(account,kite,current,config,clock(),environment)
        for item in rows:
            if entry or item['scope']=='access':
                require(item['ok'],item['fix'])
        return expected
    def background():
        current=settings() if callable(settings) else settings
        require(policy(account,current).get('worker') is True,'Enable background recovery in Kite Setup.')
    permit.background=background
    permit.test_day=test_day
    def separate_positions():
        current=settings() if callable(settings) else settings
        saved=policy(account,current)
        today=clock().astimezone(IST).date().isoformat()
        return saved.get('live_test_day')==today and saved.get('approval')==today and saved.get('separate_positions') is True
    permit.separate_positions=separate_positions
    return permit


def test_shape(c):
    return (c['side']=='BOTH' and len(c['legs'])==4 and c['lots']==1
            and not any(c['policy'].get(k) for k in ('serial','auto','manual_trend')))


TEST_LIMIT='LIVE TEST requires one lot, four hedged legs, standard sequence and no trend override.'


def risk_path():
    return Path(os.getenv('TRADING_APP_DB_PATH') or Path(__file__).resolve().parents[1]/'vikalp_income.db').resolve()


def activation_report(path,account,kite,settings,config,now,environment,scheduler):
    import sqlite3
    from contextlib import closing
    from monthly_risk_control import month_key
    rows,_=checks(account,kite,settings,config,now,environment,diagnostic=True)
    def add(label,passed,fix,scope='entry'):
        rows.append(dict(label=label,ok=bool(passed),fix=fix,scope=scope))
    add('Shared risk database',Path(path).resolve()==risk_path(),'Align TRADING_APP_DB_PATH with the Income Desk database.','access')
    add('Index entries',config.get('enabled') is True,'Review the shared index entry setting.')
    monthly=None
    try:
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
            monthly=db.execute('SELECT risk_state,hard_locked,remaining_loss_budget FROM monthly_risk_ledger WHERE account_id=? AND month_key=?',
                               (account,month_key(now.date()))).fetchone()
    except sqlite3.Error:
        pass
    add('Monthly risk snapshot',monthly,'Refresh the current account monthly risk ledger.')
    add('Monthly loss allowance',monthly and monthly[0] in ('GREEN','AMBER') and not monthly[1] and monthly[2]>0,
        'Check the monthly lock and remaining loss budget. Risk limits stay enforced.')
    session=get_nse_market_session(now)
    add('Exchange session',session['new_entries_allowed'],'Wait for an eligible NSE session. Current status is '+session['reason']+'.')
    add('Background recovery',scheduler and policy(account,settings).get('worker') is True,
        'Optional. Keep the LIVE page open unless both the scheduler and recovery worker are enabled.','optional')
    return dict(checks=rows,asof=now.isoformat(),
                bank_test=policy(account,settings).get('live_test_day')==now.astimezone(IST).date().isoformat())


class LiveJournal(Journal):
    def __init__(self,path,account,desk=BANK):
        super().__init__(path,account,desk)
        self.owner=account

    def records(self):
        return [r for r in self.recent_baskets(self.owner)
                if r.get('origin')==self.desk.origin and r['mode']=='LIVE']

    def test_used(self,day):
        with self.connect() as db:
            return bool(db.execute("""SELECT 1 FROM trade_protected_execution WHERE account_id=?
                AND json_extract(data,'$.origin')=? AND json_extract(data,'$.mode')='LIVE'
                AND json_extract(data,'$.state')<>'REVIEW'
                AND json_extract(data,'$.preview.live_test_day')=? LIMIT 1""",(self.owner,self.desk.origin,day)).fetchone())

    def owned(self,key):
        row=self.get(self.owner,key)
        require(row.get('origin')==self.desk.origin and row['mode']=='LIVE','Wrong execution or mode.')
        return row

    def claim_basket(self,row):
        require(row.get('basket_consent') and row['state']=='REVIEW','Missing LIVE consent.')
        return ProtectedExecutionRepository.claim_basket(self,row)

    def save(self,row):
        # A close latch withdraws authorization for never-sent legs. A
        # completed first short with an untouched second short is recoverable.
        if ((row.get('exit_reason') or row.get('serial_stopped')) and not row.get('exit_legs')
                and row['state'] in ('SHORT_PARTIAL','HEDGE_PARTIAL','HEDGE_PENDING')
                and all(l['status'] in TERMINAL|{'NOT_SUBMITTED'} for l in row['legs'])):
            row['state']='RECOVERY_READY' if any(l['filled'] for l in row['legs']) else 'CLOSED'
        if row['state']=='CLOSED':
            try:
                verify_positions(row,self.broker.get_positions()['net'],self.broker.get_orders())
            except Exception:
                row['state']='RECONCILIATION_REQUIRED'
                row.pop('closed_at',None)
        if row.get('approval_v6') and hasattr(self,'observed_at'):
            from .quick import record_progress
            record_progress(row,self.observed_at())
        LOG.info('%s_LIVE basket=%s state=%s',self.desk.origin,row['id'],row['state'])
        return super().save(row)


def verify_positions(row,positions,orders):
    expected={}
    for leg in row['legs']:
        p=leg['payload']
        expected[p['tradingsymbol']]=basket_remaining(row,leg)*(1 if p['transaction_type']=='BUY' else -1)
    actual=dict.fromkeys(expected,0)
    for p in positions:
        s=p['tradingsymbol']
        if s in actual and p['quantity']:
            require(p['product']=='NRML' and p['exchange']=='NFO','Product mismatch.')
            actual[s]+=p['quantity']
    require(actual==expected,'Broker positions differ from confirmed basket fills. Reconcile in Kite.')
    require(not any(o.get('tradingsymbol') in expected and o['status'] not in TERMINAL for o in orders),
            'Open contract order. Waiting for Kite.')


class Coordinator:
    def __init__(self,path,account,kite,clock,permit,reprice,desk=BANK):
        self.repo=LiveJournal(path,account,desk)
        self.clock=clock
        self.broker=KiteBrokerAdapter(kite=kite,paper_trading=False,account_id=account)
        self.repo.broker=self.broker
        self.repo.observed_at=clock
        self.permit=permit
        self.identity=permit(False)
        require(self.identity,'Missing verified account identity.')
        self.reprice=reprice
        require(Path(path).resolve()==risk_path(),'Shared risk database mismatch.')

    def check(self,row,stage):
        entry=stage in ('ENTRY','SELL','MODIFY')
        require(row.get('binding')==self.identity==self.permit(entry),'Kite identity changed.')
        session=get_nse_market_session(self.clock())
        require(session['new_entries_allowed' if entry else 'regular_session_open'],'Outside exchange session.')
        orders=self.broker.get_orders()
        if stage in ('MODIFY','EXIT_MODIFY'):
            from .reprice import other_orders
            orders=other_orders(dict(legs=row['exit_legs']) if stage=='EXIT_MODIFY' else row,orders)
        verify_positions(row,self.broker.get_positions()['net'],orders)
        symbols={leg['payload']['tradingsymbol'] for leg in row['legs']}
        for trigger in self.broker.kite.get_gtts():
            if trigger.get('status')=='active':
                require(not any(o['tradingsymbol'] in symbols for o in trigger['orders']),
                        'Reconcile conflicting GTT in Kite.')
        if entry:
            if self.repo.desk==NHC:
                require(not self.permit.test_day(PLUS),'NIFTY+ LIVE TEST is active.')
            if stage=='ENTRY' and self.repo.desk in (BANK,PLUS):
                day=self.permit.test_day(self.repo.desk)
                require(row['preview'].get('live_test_day')==day,'LIVE TEST setting changed. Review again.')
                if day:
                    require(test_shape(row['preview']),TEST_LIMIT)
                    require(self.repo.desk!=BANK or bool(row['preview'].get('separate_positions'))==self.permit.separate_positions(),
                            'LIVE TEST position setting changed. Refresh and review again.')
            require(not row.get('exit_reason'),'Exit already requested.')
            age=(self.clock()-datetime.fromisoformat(row['reviewed_at'])).total_seconds()
            require(10<=age<=90,'Approval expired. Manage any filled hedges.')
            c=row['preview']
            fresh=self.reprice(dict(row,amending=True) if stage=='MODIFY' else row)
            if self.repo.desk==BANK and c.get('live_test_day'):
                require(fresh.get('separate_positions')==c.get('separate_positions'),
                        'LIVE TEST position setting changed. Refresh and review again.')
                require(fresh.get('separate_reserve',0)<=c.get('separate_reserve',0),
                        'Existing position risk increased. Refresh and review again.')
            approval=row.get('approval_v6')
            cmp_entry=(self.repo.desk==BANK and approval and approval.get('pricing')=='HC_CMP'
                       and (c.get('hcredit') or {}).get('cmp') is True and not serial(c))
            if approval:
                from .quick import expired
                require(not row.get('entry_stop') and not expired(row,self.clock()),'ENTRY INCOMPLETE — ACTION REQUIRED')
                require(fresh.get('quick') and fresh['profit']>=approval['floor']-1e-7,
                        'PRICE QUALITY BLOCKED · MINIMUM CREDIT NOT ACHIEVABLE')
                require(fresh['stage_loss']<=approval['partial_cap'] and fresh['loss']<=approval['loss']+1e-7 and fresh['margin'] and fresh['margin']<=approval['peak'],
                        'Approved maximum loss or peak funding exceeded.')
                if cmp_entry:
                    # Only the LIMIT price may improve. Keep the original approval immutable.
                    require(fresh['quick'].get('pricing')=='HC_CMP' and fresh['costs']==c['costs']
                            and [dict(p,price=None) for p in fresh['order_payloads']]==
                                [dict(p,price=None) for p in row['approved_orders']],
                            'Basket terms changed. Review again.')
                elif stage=='ENTRY':
                    require(fresh['order_payloads']==row['approved_orders'] and fresh['costs']==c['costs']
                            and fresh['target']==c['target'],'LIMIT or target changed. Review again.')
            if serial(c):
                require(stage!='MODIFY','Optimized entry uses fixed reviewed LIMIT prices.')
                require(fresh['sequence']['symbols']==c['sequence']['symbols']
                        and c['stage_loss']<=fresh['stage_cap'],
                        'Optimized sequence or allowance changed. Reconcile before continuing.')
            if stage=='MODIFY':
                require(fresh['eligible'] and fresh['margin']<=c['margin'] and
                        (self.clock()-datetime.fromisoformat(row['reviewed_at'])).total_seconds()<=90,
                        'Repricing blocked by current margin, approval or risk checks.')
                for old,new in zip(c['legs'],sorted(fresh['legs'],key=lambda l:l['transaction_type'])):
                    require(all(old[k]==new[k] for k in ('instrument_token','strike','expiry','quantity','tradingsymbol','transaction_type','tick_size')),
                            'Contract changed.')
                return fresh
            require(fresh['eligible'] and fresh['loss']<=c['loss']+1e-7 and fresh['credit']>=c['credit']-1e-7
                    and fresh['margin']<=c['margin'],'Price, margin or risk changed. Review again.')
            require((self.clock()-datetime.fromisoformat(row['reviewed_at'])).total_seconds()<=90,
                    'Approval expired during refresh.')
            for old,new in zip(c['legs'],sorted(fresh['legs'],key=lambda l:l['transaction_type'])):
                require(all(old[k]==new[k] for k in ('instrument_token','strike','expiry','quantity','tradingsymbol','transaction_type','tick_size')),
                        'Contract changed.')
                # Weighted fills may have a sub-paise floating point residual.
                require(new['price']<=old['price']+1e-8 if old['transaction_type']=='BUY' else new['price']>=old['price']-1e-8,
                        'Reviewed LIMIT no longer executable.')
            if approval and (stage=='SELL' or (cmp_entry and stage=='ENTRY')) and not serial(c):
                limits={p['tradingsymbol']:p['price'] for p in fresh['order_payloads']}
                for leg in row['legs']:
                    p=leg['payload']
                    if leg['status']=='NOT_SUBMITTED' and (stage=='ENTRY' or p['transaction_type']=='SELL'):
                        p['price']=limits[p['tradingsymbol']]
                if cmp_entry:
                    LOG.info('HC_CMP_LIMITS_VERIFIED basket=%s stage=%s delayed_buy_count=%d',row['id'],stage,
                             sum(bool(l.get('deep_checked_at')) for l in fresh['legs'] if l['transaction_type']=='BUY'))
        elif stage=='EXIT_HEDGES':
            require(all(basket_remaining(row,l)==0 for l in row['legs'] if l['payload']['transaction_type']=='SELL'),
                    'Short exposure remains.')

    def review(self,c):
        self.permit(True)
        require(c['eligible'],'Eligible LIVE basket required.')
        if self.repo.desk in (BANK,PLUS):
            day=self.permit.test_day(self.repo.desk)
            require(c.get('live_test_day')==day,'LIVE TEST setting changed. Refresh and review again.')
            if day:
                require(test_shape(c),TEST_LIMIT)
                require(self.repo.desk!=BANK or bool(c.get('separate_positions'))==self.permit.separate_positions(),
                        'LIVE TEST position setting changed. Refresh and review again.')
        if c['policy'].get('auto'):
            require(self.repo.desk.symbol=='NIFTY' and c['policy']['auto'] is True
                    and c['target']>0 and c['stop']>0,'Automatic exits require a NIFTY+ target and stop.')
            self.permit.background()
        row=self.repo.create_basket_review(self.repo.owner,dict(c,legs=sorted(c['legs'],key=lambda l:l['transaction_type'])),'LIVE')
        if c.get('quick'):
            row.update(approval_v6=c['quick'],approved_orders=c['order_payloads'])
        verify_positions(row,self.broker.get_positions()['net'],self.broker.get_orders())
        return self.repo.save(dict(row,origin=self.repo.desk.origin,binding=self.identity))['id']

    def submit(self,key,ack,auto_ack=False,serial_ack=False,test_ack=False):
        row=self.repo.owned(key)
        require(ack is True and row['state']=='REVIEW','Explicit LIVE approval required. Do not resubmit.')
        if row.get('approval_v6'):
            from .quick import verify_clock
            verify_clock(row,self.clock())
        if row['preview'].get('live_test_day'):
            require(test_ack is True,'Confirm the real-money LIVE TEST separately.')
            LOG.info('%s_LIVE_TEST_RECHECK basket=%s separate_positions=%s',
                     self.repo.desk.origin,row['id'],bool(row['preview'].get('separate_positions')))
        automatic=row['preview']['policy'].get('auto') is True
        if automatic:
            require(self.repo.desk.symbol=='NIFTY' and auto_ack is True,'Confirm automatic basket exits.')
            self.permit.background()
        if row['preview'].get('hcredit') and not serial(row['preview']):
            # Run the full live validation ONCE inside the versioned hedge claim.
            # Do not save consent separately or reuse the earlier discovery quotes.
            def authorize(current,stage):
                require(current['version']==row['version'] and stage=='ENTRY','Review changed.')
                verify_clock(current,self.clock())
                self.check(current,stage)
                current.update(basket_consent=self.clock().isoformat(),auto_exit_consent=False)
            submit_basket_hedges(self.repo,self.repo.owner,key,self.broker,authorize,True,self.clock())
            return self.advance(key)
        self.check(row,'ENTRY')
        if serial(row['preview']):
            require(serial_ack is True and self.repo.desk==BANK,'Confirm the optimized sequence.')
            check_plan(row['preview'])
            row=self.repo.save(dict(row,basket_consent=self.clock().isoformat(),serial_consent=True))
            row=self.repo.claim_basket(row)
            send_next(self.repo,row,self.broker,self.check)
            return reconcile_basket(self.repo,self.repo.owner,key,self.broker)
        self.repo.save(dict(row,basket_consent=self.clock().isoformat(),auto_exit_consent=automatic))
        submit_basket_hedges(self.repo,self.repo.owner,key,self.broker,self.check,True,self.clock())
        return self.advance(key)

    def advance(self,key,close=False,wing=None,background=False,serial_id=None,hc_depth=False,hc_close=None,hc_tick=False):
        repo=self.repo
        args=repo,repo.owner,key,self.broker
        row=repo.owned(key)
        require(row.get('binding')==self.identity,'Kite profile changed.')
        require(row['state']!='REVIEW' and row.get('basket_consent'),'No submitted basket.')
        automatic=self.repo.desk.symbol=='NIFTY' and row.get('auto_exit_consent') is True
        require(not (wing and (row.get('hc_auth') or {}).get('enabled')),'Disarm whole-basket monitoring before a wing close.')
        require(not (automatic and wing),'Automatic exits manage the complete basket.')
        if row.get('amendment'):
            from .reprice import resolve
            row=resolve(self,row)
            if row.get('amendment'):
                return reconcile_basket(repo,repo.owner,key,self.broker)
        if row.get('hc_auth') and not close and row['state']=='OPEN' and not row.get('exit_reason'):
            from .hcredit_monitor import authorized,evaluate_exit
            if authorized(row):
                self.permit.background()
                now=self.clock()
                session=get_nse_market_session(now)
                if session['regular_session_open']:
                    try:
                        verify_positions(row,self.broker.get_positions()['net'],self.broker.get_orders())
                    except Exception:
                        return repo.save(dict(row,state='RECONCILIATION_REQUIRED',note='Reconcile HCredit orders and positions.'))
                row=evaluate_exit(repo,row,self.view(row),self.clock(),session,hc_tick)
                if not row.get('exit_reason'):
                    return row
                LOG.info('HCREDIT_AUTO_CLOSE basket=%s reason=%s',key,row['exit_reason'])
        if close:
            require(get_nse_market_session(self.clock())['regular_session_open'],
                    'Submit a fresh close request during the regular session.')
        if close and background:
            row=repo.save(dict(row,background_exit=True))
        if wing or row.get('closing_wing'):
            from .wing import advance_wing
            if close:
                require(wing,'Finish the pending wing first.')
            return advance_wing(self,row,wing or row['closing_wing'],close)
        if close and row['preview'].get('hcredit') and hc_close is not None:
            ticks=hc_close.get('ticks',0)
            require(type(ticks) is int and 0<=ticks<=4,'Invalid fast exit tolerance')
            approved=hc_close.get('limits')
            require(not hc_depth or approved,'Review fast exit limits first.')
            if approved is not None:
                require(isinstance(approved,dict) and all(type(v) in (int,float) and 0<v<1000000
                        for v in approved.values()),'Check approved exit prices.')
            row.update(hc_depth=hc_depth,hc_ticks=ticks,hc_approved=approved)
            if row.get('exit_reason'):
                row=repo.save(row)
        if close and not row.get('exit_reason'):
            row=repo.save(dict(row,exit_reason='MANUAL'))
        if row['state']=='OPEN' and not row.get('exit_reason'):
            try:
                verify_positions(row,self.broker.get_positions()['net'],self.broker.get_orders())
            except Exception:
                return repo.save(dict(row,state='RECONCILIATION_REQUIRED',note='Broker quantity or order mismatch.'))
            if not automatic:
                if row['preview'].get('income'):
                    from .income import observe
                    from app_time import get_quote_age_seconds
                    try:
                        spot=self.broker.kite.quote([repo.desk.spot])[repo.desk.spot]
                        age=get_quote_age_seconds(spot,self.clock())
                        touched=age is not None and -1<=age<=15 and observe(row,spot['last_price'])
                    except Exception:
                        touched=False
                    if touched:
                        return repo.save(row)
                return row
            self.permit.background()
            now=self.clock()
            session=get_nse_market_session(now)
            if not session['regular_session_open']:
                return row
            value=self.view(row)
            net=value['net']
            if net is None or not value['covered'] or len(value['prices'])!=len(row['legs']):
                return row
            from datetime import date, timedelta
            c=row['preview']
            from .strategy import exit_limits
            minutes,days=exit_limits(c)
            hour,minute=map(int,session['close_time'].split(':'))
            due=now.replace(hour=hour,minute=minute,second=0,microsecond=0)-timedelta(minutes=minutes)
            if c['policy'].get('holding')=='INTRADAY':
                timed=now>=due or now.date()>datetime.fromisoformat(row['basket_consent']).date()
            else:
                timed=(date.fromisoformat(c['expiry'])-now.date()).days<=days
            trigger='STOP_LOSS' if net<=-c['stop'] else 'TIME_EXIT' if timed else 'PROFIT_TARGET' if net>=c['target'] else None
            if not trigger:
                return row
            # Versioned whole-basket decision survives restart and concurrent polling.
            row=repo.save(dict(row,exit_reason=trigger,background_exit=True,
                               trigger_net=net,trigger_at=now.isoformat()))
            LOG.info('NIFTY_PLUS_AUTO_EXIT basket=%s reason=%s',key,trigger)
        row=reconcile_basket(*args)
        if row['state'] in ('RECONCILIATION_REQUIRED','CLOSED'):
            return row
        if row.get('exit_reason'):
            if any(l['status']=='OPEN' for l in row['legs']):
                from .wing import cancel_entries
                row=cancel_entries(self,row)
            for _ in range(2):
                if row['state'] not in ('OPEN','HEDGE_FILLED','RECOVERY_READY','SHORT_CLOSED_HEDGE_OPEN','EXIT_RECOVERY_READY'):
                    break
                if any(l['status'] in ('CANCELLED','REJECTED') for l in row.get('exit_legs',[])) and not close:
                    break
                validate=self.check
                if row['preview'].get('hcredit'):
                    # Price after order/position reconciliation and GTT checks, for each exit stage.
                    prices={}
                    def validate(current,stage):
                        if self.repo.desk==NHC:
                            require(current.get('exit_reason') and current['exit_reason']==row.get('exit_reason')
                                    and current.get('hc_trigger_version')==row.get('hc_trigger_version')
                                    and current.get('trigger_at')==row.get('trigger_at'),
                                    'Exit approval changed. Refresh the basket.')
                        self.check(current,stage)
                        view=self.view(current)
                        if current.get('hc_trigger_version'):
                            require(view['asof'] and view['covered'] and len(view['prices'])==len(view['strikes']),
                                    'Reconcile remaining quantities and executable prices.')
                        fast=current.get('hc_depth')
                        if self.repo.desk==NHC and current.get('hc_trigger_version'):
                            fast=True
                            if current['exit_reason']=='PROFIT_TARGET' and not current.get('exit_legs'):
                                # The versioned save races safely against another worker's exit claim.
                                if view.get('net') is None or view['net']<view['target_inr']:
                                    for field in ('exit_reason','trigger_net','trigger_at','hc_trigger_version',
                                                  'background_exit','hc_auto_cmp'):
                                        current.pop(field,None)
                                    repo.save(current)
                                    raise ValueError('Profit target moved. Monitoring resumed.')
                        prices.update(view['fast'][str(current['hc_ticks'])] if fast and 'hc_ticks' in current
                                      else view['prices'] if fast else view['hc_limits'])
                        expected=current.get('hc_approved')
                        require(prices,'Refresh exit quotes and reconcile remaining legs.')
                        if expected is not None:
                            for l in view['strikes']:
                                s=l['symbol']
                                require(s in prices and s in expected and (prices[s]>=expected[s] if l['qty']>0
                                        else prices[s]<=expected[s]),'Closing limits moved. Review updated prices.')
                else:
                    prices=self.view(row)['prices']
                submit_basket_exit(*args,validate,prices,True,row['state']=='SHORT_CLOSED_HEDGE_OPEN')
                row=reconcile_basket(*args)
            if hc_tick and row.get('hc_trigger_version') and row['state']!='CLOSED':
                row=repo.save(dict(row,hc_tick=self.clock().isoformat(),hc_fault=None))
            return row
        from .quick import expired, partial_funding
        row=partial_funding(self,row)
        if row['state']!='OPEN' and (row.get('entry_stop') or expired(row,self.clock())):
            if (row['preview'].get('hcredit') or {}).get('smart') and row.get('serial_consent'):
                from .wing import cancel_entries
                row=repo.save(dict(row,serial_consent=False,serial_stopped=True,
                                   entry_stop=row.get('entry_stop') or 'Entry expired · reconcile before closing'))
                LOG.warning('HCREDIT_SERIAL_STOP basket=%s state=%s',key,row['state'])
                if any(l['status']=='OPEN' for l in row['legs']):
                    return cancel_entries(self,row,entry_only=True)
                return row
            return row if row.get('entry_stop') else repo.save(dict(row,entry_stop='ENTRY INCOMPLETE — ACTION REQUIRED'))
        if serial(row['preview']):
            if row.get('serial_stopped'):
                return repo.save(dict(row,state='RECOVERY_READY'))
            # Background recovery may reconcile, but cannot initiate the next leg.
            if serial_id==key and not background and row['state'] not in ('OPEN','RECOVERY_READY'):
                row=send_next(repo,row,self.broker,self.check)
            return row
        if row['state'] in ('VALIDATED','HEDGE_PENDING','HEDGE_PARTIAL'):
            row=resume_unsent_hedges(repo,repo.owner,row,self.broker,self.check)
        if row['state'] in ('SHORT_PENDING','SHORT_PARTIAL') and any(
                l['status'] not in TERMINAL|{'NOT_SUBMITTED'} for l in row['legs']):
            return row
        if row['state'] in ('HEDGE_FILLED','SHORT_PENDING','SHORT_PARTIAL') and any(
                l['status']=='NOT_SUBMITTED' for l in row['legs']):
            try:
                confirm_basket_shorts(*args,self.check,True,one_at_a_time=True)
            except ValueError as exc:
                if not row.get('approval_v6') or 'Broker positions differ' in str(exc):
                    raise
                current=repo.owned(key)
                message='PRICE QUALITY BLOCKED · MINIMUM CREDIT NOT ACHIEVABLE' if 'PRICE QUALITY' in str(exc) else 'ENTRY INCOMPLETE · Recheck margin, quotes and risk'
                return repo.save(dict(current,entry_stop=message))
            row=reconcile_basket(*args)
        return row

    def view(self,row):
        from .market import SPOT
        require(row.get('binding')==self.identity,'Kite profile changed.')
        try:
            book=quotes(self.broker.kite,[self.repo.desk.spot]+['NFO:'+l['payload']['tradingsymbol'] for l in row['legs']])
        except Exception:
            book={}
        result=mark(row,book,self.clock())
        result.update(automatic=row.get('auto_exit_consent') is True,amend_message=row.get('amend_message'),amending=bool(row.get('amendment')))
        if result['automatic'] and row['state']=='OPEN' and not row.get('exit_reason'):
            if result['net'] is None:
                result['reason']='Automatic exit waiting for fresh depth on all legs. Monitor exposure in Kite.'
            elif not get_nse_market_session(self.clock())['regular_session_open']:
                result['reason']='Automatic exit waiting for a verified regular session.'
        result['serial']=serial(row['preview'])
        result['entry_stop']=row.get('entry_stop')
        if self.repo.desk==NHC and row.get('hc_trigger_version') and row['state']!='CLOSED':
            elapsed=(self.clock()-datetime.fromisoformat(row['trigger_at'])).total_seconds()
            if elapsed>=row['hc_auth']['timing']['timeout'] or any(
                    x['status'] in ('REJECTED','CANCELLED','SUBMISSION_UNKNOWN','UNKNOWN')
                    for x in row.get('exit_legs',[])):
                result['protection']['warning']='EXIT REQUIRES INTERVENTION · Reconcile remaining orders in Kite.'
        result['approval']=row.get('approval_v6')
        result['funding_update']=row.get('funding_update')
        if result['automatic'] and row.get('exit_reason') and row['state']!='CLOSED':
            if any(l['status'] in ('REJECTED','CANCELLED','SUBMISSION_UNKNOWN') for l in row.get('exit_legs',[])):
                result['reason']='Exit needs operator review. Reconcile remaining quantities and orders in Kite.'
        if row['state']=='CLOSED' and not any(l['filled'] for l in row['legs']):
            result.update(net=None,fees=None,reason='No fills. Check rejected or cancelled orders in Kite.')
        if row['state']=='RECOVERY_READY':
            result['reason']='Incomplete entry. Verify fills and use Close entire LIVE basket to unwind.'
        if row['state'] in ('SHORT_PENDING','SHORT_PARTIAL'):
            result['reason']='Waiting for Kite to confirm the submitted SELL before continuing.'
        if row['state']=='HEDGE_FILLED':
            result['reason']='Hedge filled. Waiting for valid short approval or manual close.'
        if row['state']=='RECONCILIATION_REQUIRED':
            result['reason']='Reconcile pending Kite orders, trade IDs and positions. Do not resubmit.'
        if row['state'] in ('OPEN','CLOSED'):
            verify_positions(row,self.broker.get_positions()['net'],self.broker.get_orders())
        return result

