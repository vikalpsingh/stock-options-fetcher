"""Smart Entry dry-run scheduler; existing positions retain recovery and exits."""
from datetime import datetime
from app_time import to_ist
from agentic_dhan_execution import continue_paper_entry


def entry_tick(agents, executions, account, adapter_factory, broker_factory, now, session_open, clock=None):
    now=to_ist(now);clock=clock or (lambda:now)
    cfg=agents.config(account)
    if not cfg.get('enabled') or not cfg.get('profile_enabled'):return {'status':'STOPPED'}
    if not session_open or not (9,15)<=(now.hour,now.minute)<(15,40):return {'status':'OUTSIDE_SESSION'}
    active=[p for p in agents.positions(account,'PAPER') if p['state']!='CLOSED']
    if active:
        for p in active:
            record=executions.get(account,p['execution_id'])
            if record.get('kind')=='TRADE_PAIR' or record['state'] in {'OPEN','SPREAD_ACTIVE'}:continue
            adapter=adapter_factory(account);broker=broker_factory(account)
            def renew(current):
                if not agents.config(account).get('enabled'):raise PermissionError('Scheduler stopped before SELL.')
                return adapter.renew_short(current)
            try:
                record=continue_paper_entry(agents,executions,account,'agentic:PAPER:'+to_ist(datetime.fromisoformat(p['opened_at'])).date().isoformat(),broker,renew,True)
                agents.sync_position(account,record)
            except Exception as exc:
                agents.audit(account,'PAPER','ENTRY_RECOVERY_REQUIRED',{'execution_id':record['id'],'error':type(exc).__name__})
                return {'status':'REVIEW_REQUIRED'}
        return {'status':'TRACKING_EXISTING'}
    from agentic_dhan_smart_worker import smart_tick
    return smart_tick(agents, account, adapter_factory, now, clock)
