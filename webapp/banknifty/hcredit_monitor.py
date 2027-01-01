"""Owned basket alerts, bounded closing limits and realized summaries."""
from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING
from collections import defaultdict
from statistics import mean
from .market import require


def fast_price(leg,quote,ticks):
    # Desk-specific maximum of four ticks past top of book, never a market order.
    require(type(ticks) is int and 0<=ticks<=4,'Choose zero to four ticks.')
    buy=leg['transaction_type']=='SELL'
    tick=Decimal(str(leg['tick_size']))
    bid=Decimal(str(quote['depth']['buy'][0]['price']))
    ask=Decimal(str(quote['depth']['sell'][0]['price']))
    require(0<bid<=ask and tick>0,'Invalid exit depth.')
    edge=(ask if buy else bid)/tick
    value=(edge.to_integral_value(rounding=ROUND_FLOOR if buy else ROUND_CEILING)+(ticks if buy else -ticks))*tick
    require(value>0 and (not quote.get('upper_circuit_limit') or value<=Decimal(str(quote['upper_circuit_limit'])))
            and (not quote.get('lower_circuit_limit') or value>=Decimal(str(quote['lower_circuit_limit']))),
            'Exit price outside available price band.')
    return float(value)


def observed(row,book,now,prices,net,profit):
    from trade_protected_execution import basket_remaining
    from nifty_options_engine.directional_trend import timestamp
    c=row['preview']
    legs={l['tradingsymbol']:l for l in c['legs']}
    bounds={str(t):{} for t in range(5)}
    levels={}
    times=[]
    amounts={}
    for l in row['legs']:
        s=l['payload']['tradingsymbol']
        qty=basket_remaining(row,l)
        if not qty or s not in prices:
            continue
        q=book['NFO:'+s]
        try:
            at=timestamp(str(q['timestamp']))
            if not -1<=(now-at).total_seconds()<=15:
                continue
            times.append(at)
            levels[s]=[q['depth'][side][0]['price'] for side in ('buy','sell')]
            amounts[s]=qty*(1 if legs[s]['transaction_type']=='BUY' else -1)
            for t in range(5):
                bounds[str(t)][s]=fast_price(legs[s],q,t)
        except (KeyError,IndexError,TypeError,ValueError,ArithmeticError):
            continue
    fresh=bool(times) and len(amounts)==sum(basket_remaining(row,l)>0 for l in row['legs'])
    trigger=profit*c['hcredit']['target']/100 if profit and profit>0 else None
    return dict(levels=levels,fast=bounds,asof=min(times).isoformat() if fresh else None,
                target_inr=trigger,
                remaining_target=max(0,trigger-net) if fresh and trigger and net is not None else None,
                target_progress=100*net/trigger if fresh and trigger and net is not None else None,
                reached=bool(fresh and row['state']=='OPEN' and not row.get('exit_reason')
                    and trigger and net is not None and net>=trigger),
                exiting=bool(row.get('exit_reason')),execution_stop=row.get('entry_stop'),
                equilibrium=c.get('equilibrium'))


def performance(rows):
    groups=defaultdict(list)
    for r in rows:
        if not r.get('hcredit') or not r.get('closed') or r.get('net') is None:
            continue
        p=r['hcredit']
        for k in (r['closed'][:7],r['closed'][:4],f"{p['width']} pts / {p['target']}%"):
            groups[k].append(r)
    result=[]
    for k,group in sorted(groups.items()):
        group.sort(key=lambda r:r['closed'])
        values=[r['net'] for r in group]
        wins=[v for v in values if v>0]
        losses=[v for v in values if v<0]
        total=peak=dd=0
        for v in values:
            total+=v
            peak=max(total,peak)
            dd=max(dd,peak-total)
        def average(key):
            seq=[r[key] for r in group if r.get(key) is not None]
            return mean(seq) if seq else None
        result.append(dict(period=k,count=len(group),net=total,win=100*len(wins)/len(group),
            winner=mean(wins) if wins else None,loser=mean(losses) if losses else None,
            factor=sum(wins)/-sum(losses) if losses else None,drawdown=dd,minutes=average('holding_minutes'),
            slippage=average('execution_slippage'),rom=average('margin_return_pct'),
            target=100*mean(r['net']>=r['target_inr'] for r in group) if all(r.get('target_inr') for r in group) else None))
    return result



def auto_close_reason(row, value, consent, mode):
    # Called only with consent retrieved from the protected execution journal.
    config = row['preview'].get('hcredit')
    if (not config or not isinstance(consent, dict) or consent.get('ack') is not True
            or consent.get('mode') != mode or consent.get('id') != row['id']
            or consent.get('expiry') != row['preview']['expiry']
            or consent.get('target') != config['target'] or consent.get('stop') != config['stop']
            or row['state'] != 'OPEN' or row.get('exit_reason') or row.get('exit_legs')
            or row.get('closing_wing') or row.get('amendment') or value['incomplete']
            or not value['covered'] or not value['asof'] or value['net'] is None
            or len(row['legs']) not in (2,4) or len(value['hc_limits']) != len(row['legs'])
            or len(value['prices']) != len(row['legs'])):
        return None
    if consent.get('loss') is True and value['loss_trigger'] and value['net'] <= -value['loss_trigger']:
        return 'STOP_LOSS'
    if consent.get('profit') is True and value['target_inr'] and value['net'] >= value['target_inr']:
        return 'PROFIT_TARGET'
    return None

AUTO_REASONS=('PROFIT_TARGET','STOP_LOSS','TIME_EXIT')
HEARTBEAT_SECONDS=95  # existing scheduler sleeps 30 seconds between cycles


def recovery_exit(row):
    return bool(row.get('background_exit') and (row.get('closing_wing') or row.get('exit_reason')=='MANUAL'
                or row.get('exit_reason') in AUTO_REASONS and
                (row.get('auto_exit_consent') or row['preview'].get('hcredit'))))


def time_policy(row):
    from .strategy import exit_limits
    c=row['preview']
    minutes,days=exit_limits(c)
    timing=dict(holding=c['policy']['holding'],minutes=minutes,days=days,hold_sessions=c['hcredit']['days'])
    if c['policy'].get('nhc'):
        # Never chase exit prices beyond visible depth without a fresh operator review.
        timing.update(extra_ticks=0,retries=0,timeout=60)
    return timing


def authorized(row):
    a=row.get('hc_auth') or {}
    c=row['preview']
    h=c.get('hcredit')
    return bool(h and a.get('enabled') is True and a.get('ack') is True and
                a.get('owner')==row['account_id'] and a.get('id')==row['id'] and a.get('mode')==row['mode']
                and a.get('binding')==row.get('binding') and a.get('expiry')==c['expiry']
                and a.get('target')==h['target'] and a.get('stop')==h['stop']
                and a.get('timing')==time_policy(row))


def authorize(repo,request,now,mode,coord=None):
    """Compare both consent revision and execution version. Never trust browser thresholds."""
    require(isinstance(request,dict) and request.get('ack') is True and request.get('mode')==mode
            and type(request.get('enabled')) is bool,'Confirm the selected basket and mode.')
    row=repo.owned(request.get('id')) if mode=='LIVE' and hasattr(repo,'owned') else repo.get(repo.owner,request.get('id'))
    require(row and row['mode']==mode and row['preview'].get('hcredit')
            and row['preview']['expiry']==request.get('expiry') and row['state'] not in ('REVIEW','CLOSED')
            and not row.get('exit_reason') and not row.get('exit_legs'),'Basket changed or exit already requested.')
    old=row.get('hc_auth') or {}
    require(type(request.get('version')) is int and request['version']==old.get('version',0),
            'Authorization changed. Refresh before confirming again.')
    enable=request['enabled']
    h=row['preview']['hcredit']
    flags={k:request.get(k) is True for k in ('profit','loss','time')}
    if enable:
        require(not old.get('enabled') and any(flags.values()) and row['state']=='OPEN'
                and not row.get('closing_wing') and not row.get('amendment')
                and len(row['legs']) in (2,4) and all(l['status']=='COMPLETE' and l['filled']==l['payload']['quantity']
                and l['average']>0 for l in row['legs']),'Choose a complete basket and at least one trigger.')
        require(request.get('target')==h['target'] and request.get('stop')==h['stop']
                and request.get('timing')==time_policy(row),'Exit settings changed. Review again.')
        if mode=='LIVE':
            require(coord and coord.identity==row.get('binding'),'Kite identity changed.')
            coord.permit.background()
            coord.check(row,'EXIT')
    else:
        require(old.get('enabled') is True,'Already disarmed.')
    consent=dict(owner=repo.owner,binding=row.get('binding'),mode=mode,id=row['id'],expiry=row['preview']['expiry'],
                 ack=True,target=h['target'],stop=h['stop'],timing=time_policy(row),enabled=enable,
                 version=old.get('version',0)+1,updated_at=now.isoformat(),
                 authorized_at=now.isoformat() if enable else old.get('authorized_at'),**flags)
    saved=repo.save(dict(row,hc_auth=consent,hc_tick=None,hc_fault=None))
    repo.audit('HC_ARM' if enable else 'HC_DISARM',dict(version=consent['version'],**flags),row['id'])
    return protection(saved,now)


def cutoff(row,value,now,session):
    from datetime import date,datetime,timedelta
    timing=row['hc_auth']['timing']
    if timing['holding']=='INTRADAY':
        if now.date()>datetime.fromisoformat(row.get('basket_consent') or row['reviewed_at']).date():
            return True
        if not session.get('close_time'):
            return False
        hour,minute=map(int,session['close_time'].split(':')[:2])
        return now>=now.replace(hour=hour,minute=minute,second=0,microsecond=0)-timedelta(minutes=timing['minutes'])
    return ((date.fromisoformat(row['preview']['expiry'])-now.date()).days<=timing['days']
            or value.get('held') is not None and value['held']>=timing['hold_sessions'])


def evaluate_exit(repo,row,value,now,session,server_tick):
    """Latch once against the observed version, before any broker write."""
    if not authorized(row) or row['state']!='OPEN' or row.get('exit_reason') or row.get('exit_legs'):
        return row
    a=row['hc_auth']
    updates={}
    if server_tick:
        updates['hc_tick']=now.isoformat()
    if session['regular_session_open']:
        fresh=bool(value.get('asof') and value.get('net') is not None and
                   len(value['hc_limits'])==len(value['prices'])==len(row['legs']))
        if not fresh:
            updates['hc_fault']='Executable quotes unavailable'
        elif row.get('hc_fault'):
            updates['hc_fault']=None
        reason=auto_close_reason(row,value,a,row['mode'])
        if a['time'] and (fresh or not row['preview']['policy'].get('nhc')) and cutoff(row,value,now,session):
            reason=reason or 'TIME_EXIT'
        if reason:
            updates.update(exit_reason=reason,background_exit=True,hc_auto_cmp=not bool(row['preview']['policy'].get('nhc')),hc_depth=False,
                           hc_approved=None,trigger_net=value['net'],trigger_at=now.isoformat(),
                           hc_trigger_version=a['version'])
    if not updates:
        return row
    saved=repo.save(dict(row,**updates))
    if updates.get('exit_reason'):
        repo.audit('HC_EXIT_TRIGGER',dict(reason=reason,version=a['version']),row['id'])
    return saved


def protection(row,now):
    from datetime import datetime
    a=row.get('hc_auth') or {}
    tick=row.get('hc_tick')
    enabled=authorized(row) and row['state']!='CLOSED'
    recent=tick and 0<=(now-datetime.fromisoformat(tick)).total_seconds()<=HEARTBEAT_SECONDS
    fault=row.get('hc_fault')
    if row['state']=='RECONCILIATION_REQUIRED' or any(l['status'] in
            ('REJECTED','CANCELLED','SUBMISSION_UNKNOWN','UNKNOWN') for l in row.get('exit_legs',[])):
        status='RECONCILIATION REQUIRED'
    elif row.get('exit_reason') and row['state']!='CLOSED':
        status='EXIT IN PROGRESS' if row.get('exit_legs') else 'EXIT TRIGGERED'
    elif not enabled:
        status='DISARMED' if not a.get('enabled') or row['state']=='CLOSED' else 'RECONCILIATION REQUIRED'
    else:
        status='SERVER MONITOR ACTIVE' if recent and not fault else 'DEGRADED'
    return dict(status=status,enabled=enabled,version=a.get('version',0),heartbeat=tick,
                degraded=bool(enabled and (not recent or fault)),warning=fault,trigger=row.get('exit_reason'),
                timing=time_policy(row),authorized_at=a.get('authorized_at'),
                **{k:bool(a.get(k)) for k in ('profit','loss','time')})
