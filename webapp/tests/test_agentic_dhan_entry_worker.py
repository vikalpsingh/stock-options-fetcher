from datetime import timedelta
from types import SimpleNamespace
from test_agentic_dhan_execution import setup,NOW
from test_protected_execution import preview
from agentic_dhan_entry_worker import entry_tick


def context(tmp_path,preview,enabled=False):
    a,e,b,review=setup(tmp_path,preview)
    a.save_config('A',100,True,settings={'smart_entry_enabled':enabled})
    a.set_scheduler('A',True,True,now=NOW-timedelta(minutes=10))
    calls=[]
    adapter=SimpleNamespace(candidates=lambda:calls.append('scan') or [],review=review,
                            renew_short=lambda _:dict(quantity=10,price=6))
    return a,e,b,adapter,calls


def tick(a,e,b,adapter,now=NOW,opened=True):
    return entry_tick(a,e,'A',lambda _:adapter,lambda _:b,now,opened)


def test_fixed_submission_removed_default_disabled(tmp_path,preview):
    a,e,b,adapter,calls=context(tmp_path,preview)
    assert tick(a,e,b,adapter)['status']=='SMART ENTRY DISABLED'
    assert not calls and not b.sent


def test_five_minute_dedup_and_restart(tmp_path,preview):
    from agentic_dhan_repository import AgentRepository
    a,e,b,adapter,calls=context(tmp_path,preview,True)
    assert tick(a,e,b,adapter)['status']=='WAIT'
    a=AgentRepository(a.path)
    assert tick(a,e,b,adapter,NOW+timedelta(minutes=1))['status']=='ALREADY_EVALUATED'
    assert tick(a,e,b,adapter,NOW+timedelta(minutes=5))['status']=='WAIT'
    assert calls==['scan','scan'] and not b.sent


def test_observe_closed_and_end(tmp_path,preview):
    a,e,b,adapter,calls=context(tmp_path,preview,True)
    assert tick(a,e,b,adapter,opened=False)['status']=='OUTSIDE_SESSION'
    assert tick(a,e,b,adapter,NOW.replace(hour=9,minute=20))['status']=='WAIT'
    assert tick(a,e,b,adapter,NOW.replace(hour=11,minute=20))['status']=='NO TRADE'
    assert not calls and not b.sent


def test_stop_during_scan_and_late_start(tmp_path,preview):
    a,e,b,adapter,calls=context(tmp_path,preview,True)
    a.set_scheduler('A',True,True,now=NOW)
    assert tick(a,e,b,adapter)['status']=='WAIT'
    a.set_scheduler('A',False)
    assert tick(a,e,b,adapter,NOW+timedelta(minutes=5))['status']=='STOPPED'
    assert not b.sent
