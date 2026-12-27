"""Versioned BANKNIFTY rehearsals. Never registered with either trading journal."""
from contextlib import closing
from datetime import datetime, timedelta
import json
import sqlite3
from uuid import uuid4

from trade_protected_execution import (submit_basket_hedges, confirm_basket_shorts,
    reconcile_basket, submit_basket_exit, _validate_basket)
from .dry_broker import DryRunAdapter, KiteReads
from .engine import evaluate, margin_check, order_payloads
from .index_spec import BANK
from .market import require
from .quick import limit
from .journal import mark


class TestLedger:
    """The entire operation commits once via CAS. No external side effects on conflict."""
    def __init__(self,data,clock):
        self.data=data
        self.clock=clock

    def get(self,owner,key):
        require(owner==key==self.data['test_run_id'],'Wrong test basket.')
        return self.data['row']

    def save(self,row):
        row['updated_at']=self.clock().isoformat()
        self.data['row']=row
        return row

    def claim_basket(self,row):
        require(row['state']=='REVIEW','Test already started.')
        return self.save(dict(row,state='VALIDATED'))


class Workflow:
    def __init__(self,data,clock,reads,preview):
        self.d=data
        self.clock=clock
        self.reads=reads
        self.preview=preview
        self.key=data['test_run_id']
        self.broker=DryRunAdapter(data,self.log)
        self.args=TestLedger(data,clock),self.key,self.key,self.broker

    def log(self,step,payload=None,**details):
        self.d['logs'].append(dict(time=self.clock().isoformat(),test_run_id=self.key,basket_id=self.key,
            step=step,payload=payload,details=details,result='SIMULATED — NOT SENT TO KITE' if payload else 'TEST SETUP'))

    def snapshot(self):
        d=self.d
        try:
            profile=self.reads.profile()
            auth=bool(profile.get('user_id') and 'NFO' in profile['exchanges'] and 'NRML' in profile['products'])
        except Exception:
            auth=False
        d['auth']=auth
        self.log('KITE_AUTH_SUCCESS' if auth else 'KITE_AUTH_FAILURE')
        response=self.preview(d['selection'])
        c,m=response['selected'],response['market']
        require(c and c['underlying']=='BANKNIFTY' and c['expiry']==d['selection']['expiry'],'Selection changed.')
        if c.get('income'):
            d['income']=c['income']
            self.log('INCOME_RESEARCH',mode=c['income']['mode'],score=c['income']['score'],
                     joint=c['income']['joint'],pe=c['income']['pe_otm'],ce=c['income']['ce_otm'],
                     floor=c['income']['floor'],loss=c['loss'],margin=c['margin'])
        d['contracts_ok']=True
        d['selection']['policy']=c['policy']
        d['source']='HISTORICAL / MARKET CLOSED' if m.get('research') else 'Kite' if m['quality']=='LIVE' else 'STALE'
        for leg in c['legs']:
            symbol=leg['tradingsymbol']
            limit(leg,leg['transaction_type']=='BUY')
            prior=d['contracts'].get(symbol)
            require(not prior or all(prior[k]==leg[k] for k in ('instrument_token','tick_size','quantity','expiry','strike')),
                    'Contract metadata changed.')
            d['contracts'][symbol]=leg
            self.log('QUOTE_FETCHED',symbol=symbol,ltp=leg['last_price'],bid=leg.get('bid'),ask=leg.get('ask'),
                     asof=leg.get('last_trade'),tick=leg['tick_size'],source=d['source'])
        d['quotes_ok']=True
        d['model']={k:m[k] for k in ('spot','expiry','underlying','quality','fees','spread_limit','iv','regime',
                'remaining','dte','funds','margin','cash','entry_seconds','hedge_seconds','partial_cap','max_drop') if k in m}
        d['model'].update(blocks=[],quick=True,research=bool(m.get('research')))
        if m.get('research'):
            d['model'].update(entry_seconds=75,hedge_seconds=60,partial_cap=25000,max_drop=0)
            c=self.calculate()
        if any('Stale' in b or 'expired' in b for b in c['blocks']):
            d['source']='STALE'
        d.update(spot=m['spot'],funds=m['funds'],margin=c['margin'],checks=c['quick']['checks'],
                 net=c['profit'],loss=c['loss'],costs=c['costs'])
        self.log('MARGIN_PREVIEW_SUCCESS' if c['margin'] else 'MARGIN_PREVIEW_FAILURE',
                 margin=c['margin'],usable=m['funds'],spot=m['spot'])
        for name,status in d['checks'].items():
            self.log(('RISK' if name=='loss' else name.upper())+'_'+status)
        blocks=list(c['blocks'])
        if not auth:
            blocks.append('Kite authentication unavailable')
        if d['source']!='Kite':
            blocks.append(d['source'])
        d['blocks']=list(dict.fromkeys(d['blocks']+blocks))
        for reason in blocks:
            self.log('ENTRY_WOULD_BE_BLOCKED',reason=reason)
        return c

    def calculate(self,changes=()):
        d=self.d
        m=dict(d['model'],chain={k:dict(v) for k,v in d['contracts'].items()})
        prices={s:limit(l,l['transaction_type']=='BUY') for s,l in m['chain'].items()}
        proposed={x['id']:x['price'] for x in changes}
        for o in self.broker.get_orders():
            total=sum(t['quantity']*t['average_price'] for t in o['trades'])
            total+=o['pending_quantity']*proposed.get(o['order_id'],o['price'])
            prices[o['tradingsymbol']]=total/o['quantity']
        if m['research']:
            for s,l in m['chain'].items():
                l.update(mark=prices[s],source='Test LTP')
        selection=d['selection']
        c=evaluate(dict(m,confirmed_prices=prices),selection['symbols'],selection['policy'])
        c['order_payloads']=order_payloads(c['legs'])
        # Weighted fill averages may sit between ticks. Only send valid LIMITs
        # to the non-ordering margin preview, never those synthetic averages.
        for p in c['order_payloads']:
            for order in self.broker.get_orders():
                if order['tradingsymbol']==p['tradingsymbol']:
                    p['price']=proposed.get(order['order_id'],order['price'])
        return margin_check(self.reads,m,c)

    def begin(self):
        d=self.d
        c=self.snapshot()
        c['legs']=sorted(c['legs'],key=lambda l:l['transaction_type'])
        _validate_basket(c)
        d['initial']=c['quick']
        d['state']='BLOCKED' if d['blocks'] else 'READY'
        if d['scenario'] in ('credit-block','risk-block'):
            d['negative']=True

    def validate(self,row,stage):
        require(row['mode']=='TEST' and row['id']==self.key,'Invalid rehearsal.')
        if stage=='SELL':
            require(all(l['status']=='COMPLETE' and l['filled']==l['payload']['quantity'] and l['trades']
                        for l in row['legs'] if l['payload']['transaction_type']=='BUY'),'Unconfirmed test hedge.')
        if stage=='EXIT_HEDGES':
            require(not any(p['quantity']<0 for p in self.broker.get_positions()['net']),'Shorts remain.')

    def check(self,c):
        d=self.d
        d.update(net=c['profit'],loss=c['loss'],margin=c['margin'])
        self.log('PROJECTED_BASKET',net=c['profit'],loss=c['loss'],stage=c['stage_loss'],margin=c['margin'])
        if d.get('override'):
            return True
        if c['profit']+1e-7<d['initial']['floor'] or d['scenario']=='credit-block':
            event='PRICE_QUALITY_BLOCKED'
        elif (not c['eligible'] or c['loss']>d['initial']['loss']+1e-7 or not c['margin']
              or c['margin']>d['initial']['peak'] or d['scenario']=='risk-block' or d['blocks']):
            event='RISK_LIMIT_BLOCKED'
        else:
            return True
        self.log(event,negative_test=d.get('negative',False),reasons=c['blocks'])
        d['blocks'].append(event)
        d['state']='STOPPED'
        return False

    def start_orders(self):
        d=self.d
        self.log('COUNTDOWN_COMPLETED')
        c=self.snapshot()
        approval=d['initial']
        if not d.get('override') and (c['profit']<approval['floor']-1e-7 or c['loss']>approval['loss']+1e-7
                                      or not c['margin'] or c['margin']>approval['peak']):
            d['blocks'].append('Credit, loss or funding moved outside the countdown snapshot.')
            self.log('REVIEW_CHANGED')
        if d['blocks'] and not d.get('override'):
            d['state']='BLOCKED'
            return
        c['legs']=sorted(c['legs'],key=lambda l:l['transaction_type'])
        _validate_basket(c)
        d['initial']=c['quick']
        d['row']=dict(id=self.key,kind='BASKET',mode='TEST',state='REVIEW',reviewed_at=d['started'],
            preview=c,legs=[dict(payload=p,status='NOT_SUBMITTED',order_id='',tag='TS'+self.key[-12:]+str(i),
                                 filled=0,average=0) for i,p in enumerate(c['order_payloads'])])
        self.log('TEST_ORDER_SEQUENCE_STARTED')
        submit_basket_hedges(*self.args,self.validate,True,self.clock())
        self.process('BUY')

    def process(self,side):
        d=self.d
        scenario=d['scenario']
        pending=scenario=='partial' or scenario=='pending' and side=='BUY'
        for o in self.broker.get_orders():
            if o['status']=='OPEN' and (not pending or scenario=='partial'):
                self.broker.fill(o,partial=pending)
        if pending:
            row=reconcile_basket(*self.args)
            require(row['state']!='RECONCILIATION_REQUIRED','Test fills inconsistent.')
            d.update(state='PENDING',due=(self.clock()+timedelta(seconds=10)).isoformat())
        else:
            self.advance()

    def advance(self):
        d=self.d
        row=reconcile_basket(*self.args)
        if row['state']=='HEDGE_FILLED':
            self.snapshot()
            c=self.calculate()
            if not self.check(c):
                return
            prices={p['tradingsymbol']:p['price'] for p in c['order_payloads']}
            for l in row['legs']:
                p=l['payload']
                if p['transaction_type']=='SELL':
                    p['price']=prices[p['tradingsymbol']]
            confirm_basket_shorts(*self.args,self.validate,True)
            return self.process('SELL')
        require(row['state']=='OPEN','Incomplete test basket.')
        d.update(state='ACTIVE',activated=True)
        self.log('BASKET_ACTIVE_SIMULATED')
        self.mtm()

    def proposal(self):
        d=self.d
        require(self.clock()>=datetime.fromisoformat(d['due']),'Wait ten seconds for simulated repricing.')
        changes=[]
        real=d['price_source']=='quotes'
        book={}
        if real:
            from app_time import get_quote_age_seconds
            try:
                book=self.reads.quote(['NFO:'+o['tradingsymbol'] for o in self.broker.get_orders() if o['status']=='OPEN'])
            except Exception:
                book={}
        for o in self.broker.get_orders():
            if o['status']!='OPEN':
                continue
            s=o['tradingsymbol']
            leg=d['contracts'][s]
            buy=o['transaction_type']=='BUY'
            if real:
                quote=book.get('NFO:'+s,{})
                age=get_quote_age_seconds(quote,self.clock()) if quote else None
                if age is None or not -1<=age<=15 or not quote.get('last_price') or d['source']!='Kite':
                    d.update(state='PROPOSAL',proposal=[])
                    self.log('REPRICE_UNAVAILABLE',reason='Stale or unavailable LTP. Keep test prices or close.')
                    return
                ltp=quote['last_price']
            else:
                # Deterministic one-tick improvement. No market quote is overwritten.
                ltp=round(leg['last_price']+(-1 if buy else 1)*leg['tick_size'],8)
            price=limit(dict(leg,last_price=ltp),buy)
            impact=(o['price']-price)*o['pending_quantity']*(1 if buy else -1)
            changes.append(dict(id=o['order_id'],symbol=s,side=o['transaction_type'],remaining=o['pending_quantity'],
                                old=o['price'],ltp=ltp,price=price,credit=impact,risk=-impact))
        require(changes,'No test orders to amend.')
        c=self.calculate(changes)
        if d.get('proposal')!=changes:
            self.log('REPRICE_PROPOSAL',source='Kite LTP' if real else 'Simulated LTP shift',changes=changes,
                     net=c['profit'],loss=c['loss'])
        d.update(state='PROPOSAL',proposal=changes,due=(self.clock()+timedelta(seconds=10)).isoformat())

    def finish_pending(self,confirm):
        d=self.d
        if confirm:
            require(any(c['price']!=c['old'] for c in d['proposal']),'No changed prices to confirm.')
            if d['price_source']=='quotes':
                approved=d['proposal']
                d['due']=self.clock().isoformat()
                self.proposal()
                if approved!=d['proposal']:
                    self.log('PROPOSAL_STALE')
                    return
            if not self.check(self.calculate(d['proposal'])):
                return
            self.log('REPRICE_CONFIRMED')
            for change in d['proposal']:
                if change['old']!=change['price']:
                    self.broker.modify_order(change['id'],change['price'])
            d['repriced']=True
        else:
            self.log('TEST_PRICES_KEPT')
        d.pop('proposal')
        for o in self.broker.get_orders():
            if o['status']=='OPEN':
                self.broker.fill(o)
        self.advance()

    def mtm(self):
        d=self.d
        try:
            book=self.reads.quote([BANK.spot]+['NFO:'+s for s in d['contracts']])
            value=mark(d['row'],book,self.clock())
            if value['net'] is not None and d['source']=='Kite':
                d.update(mtm=value['net'],exit_prices=value['prices'],mark_source='Kite depth')
            else:
                raise ValueError()
        except Exception:
            prices={s:l['last_price'] for s,l in d['contracts'].items()}
            gross=sum((prices[p['tradingsymbol']]-next(l['average'] for l in d['row']['legs']
                       if l['payload']['tradingsymbol']==p['tradingsymbol']))*p['quantity']
                      for p in self.broker.get_positions()['net'])
            d.update(mtm=gross-d['costs'],exit_prices=prices,mark_source='Test snapshot LTP')
        self.log('MTM_REFRESH_SIMULATED',net=d['mtm'],source=d['mark_source'])

    def close(self):
        d=self.d
        self.log('EXIT_REQUESTED')
        self.broker.closing=True
        for o in self.broker.get_orders():
            if o['status']=='OPEN':
                self.broker.cancel_order(o['order_id'])
        row=reconcile_basket(*self.args)
        self.mtm()
        for _ in range(2):
            if row['state']=='CLOSED':
                break
            submit_basket_exit(*self.args,self.validate,d['exit_prices'],True,row['state']=='SHORT_CLOSED_HEDGE_OPEN')
            for o in self.broker.get_orders():
                if o['status']=='OPEN':
                    self.broker.fill(o)
            row=reconcile_basket(*self.args)
        require(row['state']=='CLOSED' and not self.broker.get_positions()['net'],'Test exit incomplete.')
        net=mark(row,{},self.clock())['net'] if any(l['filled'] for l in row['legs']) else 0
        d.update(state='TEST_CLOSED',mtm=net)
        self.log('TEST_COMPLETED',simulated_net=net,costs=d['costs'],source=d['mark_source'])

    def act(self,op):
        d=self.d
        state=d['state']
        if op=='start' and state=='NEW':
            self.log('TEST_STARTED',scenario=d['scenario'])
            self.begin()
        elif (op,state) in (('countdown','READY'),('continue-blocked','BLOCKED')):
            d.update(state='COUNTDOWN',started=self.clock().isoformat(),override=state=='BLOCKED')
            self.log('COUNTDOWN_STARTED',blocked_override=d['override'])
        elif op=='cancel' and state in ('COUNTDOWN','READY','BLOCKED'):
            d['state']='CANCELLED'
            self.log('COUNTDOWN_CANCELLED')
        elif op=='submit' and state=='COUNTDOWN':
            require(10<=(self.clock()-datetime.fromisoformat(d['started'])).total_seconds()<=300,'Countdown incomplete or expired.')
            self.start_orders()
        elif op=='proposal' and state in ('PENDING','PROPOSAL'):
            self.proposal()
        elif op in ('confirm','keep') and state=='PROPOSAL':
            self.finish_pending(op=='confirm')
        elif op=='mtm' and state=='ACTIVE':
            self.mtm()
        elif op=='close' and state in ('ACTIVE','PENDING','STOPPED','PROPOSAL'):
            self.close()
        else:
            raise ValueError('Test action unavailable in this state.')



def report(d):
    result={k:v for k,v in d.items() if k not in ('model','row','contracts','selection','orders','initial')}
    steps={log['step'] for log in d['logs']}
    yes=lambda ok:'PASS' if ok else 'FAIL'
    orders=list(d['orders'].values())
    def status(side,fills):
        if 'TEST_ORDER_SEQUENCE_STARTED' not in steps:
            return 'NOT TESTED'
        selected=[o for o in orders if o['phase']==side+'_ORDER']
        return yes(bool(selected) and len(selected)*2==len(d['contracts']) and
                   (not fills or all(o['status']=='COMPLETE' for o in selected)))
    result['summary']={'Kite auth':yes(d.get('auth')),'Contracts':yes(d.get('contracts_ok')),
        'Quotes':d.get('source') if d.get('quotes_ok') and d.get('source')!='Kite' else yes(d.get('quotes_ok')),
        'Four gates':yes(len(d.get('checks',{}))==4 and all(v=='PASS' for v in d['checks'].values())),
        'Countdown':'CANCELLED' if d['state']=='CANCELLED' else 'PASS' if 'COUNTDOWN_COMPLETED' in steps else 'NOT TESTED',
        'BUY orders':status('BUY',False),'BUY fills':status('BUY',True),
        'SELL orders':status('SELL',False),'SELL fills':status('SELL',True),
        'Repricing':'PASS' if d.get('repriced') else 'NOT TESTED',
        'Activation':yes(d.get('activated')),'Close':'PASS' if d['state']=='TEST_CLOSED' else 'NOT TESTED'}
    result.update(real_writes=0,positions=DryRunAdapter(d,None).get_positions()['net'])
    return result


def execute(path,account,body,kite,master,config,cache,clock):
    from .service import dispatch,policy_from
    reads=KiteReads(kite)
    op=body.get('operation')
    with closing(sqlite3.connect(path,timeout=5)) as db,db:
        db.execute("""CREATE TABLE IF NOT EXISTS banknifty_dry_runs(
            owner TEXT NOT NULL, id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL)""")
        if op=='start':
            scenario=body.get('scenario','immediate')
            require(scenario in ('immediate','pending','partial','credit-block','risk-block'),'Invalid scenario.')
            source=body.get('price_source','quotes')
            require(source in ('quotes','tick'),'Invalid price source.')
            policy=policy_from(body)
            policy.pop('serial',None)
            policy['auto']=False
            key='TEST-'+uuid4().hex
            d=dict(test_run_id=key,price_source=source,version=0,state='NEW',scenario=scenario,orders={},logs=[],contracts={},blocks=[],
                   selection=dict(symbols=body.get('symbols'),expiry=body.get('expiry'),policy=policy))
        else:
            key=body.get('test_run_id')
            row=db.execute('SELECT data FROM banknifty_dry_runs WHERE owner=? AND id=?',(account,key)).fetchone()
            require(row,'Test run not found for this profile.')
            d=json.loads(row[0])
            if op=='status':
                return report(d)
            require(d['version']==body.get('version'),'Test changed. Refresh the run.')
        def preview(selection):
            return dispatch(path,account,'preview',dict(selection,mode='PAPER',quick=True),reads,master,config,cache,clock)
        flow=Workflow(d,clock,reads,preview)
        try:
            flow.act(op)
        except Exception as exc:
            if op not in ('start','submit','confirm','keep','proposal','close') or (
                    isinstance(exc,ValueError) and str(exc).startswith(('Countdown incomplete','Test action unavailable','Wait ten seconds'))):
                raise
            # Never serialize SDK exceptions, tokens, or profile data.
            reason='Basket or market data unavailable. Verify Kite session, expiry and selected contracts.'
            if isinstance(exc,ValueError) and str(exc).startswith(('Select distinct','Selected contract unavailable',
                    'Invalid hedge direction','Short must be OTM','Option LTP unavailable','Non-positive wing',
                    'Stale','Expiry or lot mismatch','Credit after costs','Contract metadata changed')):
                reason=str(exc)
            d['state']='FAILED'
            d['blocks'].append(reason)
            flow.log('TEST_FAILED',reason=reason)
        d['version']+=1
        raw=json.dumps(d,allow_nan=False,default=str)
        if op=='start':
            db.execute('INSERT INTO banknifty_dry_runs VALUES(?,?,?,?)',(account,key,d['version'],raw))
        else:
            saved=db.execute('UPDATE banknifty_dry_runs SET data=?,version=? WHERE owner=? AND id=? AND version=?',
                             (raw,d['version'],account,key,d['version']-1))
            require(saved.rowcount==1,'Another request already updated this test.')
        return report(d)

