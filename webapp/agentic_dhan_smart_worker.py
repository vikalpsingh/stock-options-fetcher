"""Five-minute research evaluation. No execution adapter is constructed here."""
import json
from agentic_dhan_smart_entry import settings, phase, decide, select
from agentic_dhan_smart_market import collect


def smart_tick(agents, account, adapter_factory, now, clock):
    cfg=settings(agents.config(account))
    if not cfg['smart_entry_enabled']:return {'status':'SMART ENTRY DISABLED'}
    stage=phase(now,cfg)
    bucket=now.replace(minute=now.minute//5*5,second=0,microsecond=0).isoformat()
    if not agents.claim_scan(account,bucket):return {'status':'ALREADY_EVALUATED'}
    try:
        if stage in ('OBSERVE','CALCULATE','NO TRADE'):
            result=dict(decision='NO TRADE' if stage=='NO TRADE' else 'WAIT',phase=stage,
                        reasons=['No automatic entry in this phase'],asof=now.isoformat(),dry_run=True)
        else:
            cooldown=agents.entry_cooldown(account,'PAPER',clock())
            if not cooldown['allowed']:
                result=dict(decision='WAIT',phase=stage,reasons=cooldown['reasons'],
                            asof=clock().isoformat(),dry_run=True,entry_cooldown=cooldown)
                agents.finish_scan(account,bucket,'WAIT',json.dumps(result,allow_nan=False))
                return {'status':'WAIT','dry_run':True}
            adapter=adapter_factory(account)
            results=[]
            for row in adapter.candidates():
                try:
                    evidence=collect(adapter,row,clock(),cfg)
                    results.append(decide(row,evidence,clock(),cfg))
                except Exception as exc:
                    results.append(dict(decision='WAIT',score=0,symbol=row.get('symbol'),contract=row.get('contract'),
                                        reasons=['Market evidence unavailable: '+type(exc).__name__],dry_run=True))
                # Stop takes effect between expensive read-only candidate evaluations.
                latest=agents.config(account)
                if not latest.get('enabled') or not latest.get('smart_entry_enabled'):
                    return {'status':'STOPPED'}
                if phase(clock(),cfg)=='NO TRADE':break
            result=select(results) or dict(decision='WAIT',reasons=['No eligible TRADE candidates'],dry_run=True)
            if phase(clock(),cfg)=='NO TRADE':
                result.update(decision='NO TRADE',reasons=['Entry window elapsed; no forced entry'])
            result['candidate_count']=len(results)
            result['asof']=clock().isoformat()
        agents.finish_scan(account,bucket,result['decision'],json.dumps(result,allow_nan=False,default=str))
        return {'status':result['decision'],'dry_run':True}
    except Exception as exc:
        agents.finish_scan(account,bucket,'WAIT',json.dumps(dict(decision='WAIT',reasons=['Smart evaluation failed: '+type(exc).__name__],dry_run=True)))
        return {'status':'WAIT','dry_run':True}
