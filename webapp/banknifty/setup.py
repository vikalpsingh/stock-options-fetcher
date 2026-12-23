"""Profile-specific deployment settings. Keep raw account IDs out of stored policy."""
import hashlib
import os
from zoneinfo import ZoneInfo

KEY='banknifty_deployment'
IST=ZoneInfo('Asia/Kolkata')


def digest(user):
    return hashlib.sha256(user.strip().encode()).hexdigest() if user and user.strip() else ''


def policy(account,settings):
    saved=settings.get(KEY)
    if saved is not None:
        return saved if isinstance(saved,dict) and saved.get('account')==account else {}
    # Keep existing deployment bindings available during migration, especially for exits.
    if os.getenv('BANKNIFTY_PROFILE')==account:
        return dict(account=account,binding=digest(os.getenv('BANKNIFTY_KITE_USER_ID')),
                    enabled=os.getenv('BANKNIFTY_LIVE')=='YES',approval=os.getenv('BANKNIFTY_APPROVAL_DATE',''),
                    worker=os.getenv('BANKNIFTY_RECOVERY_WORKER')=='YES')
    return {}


def status(account,settings,now):
    p=policy(account,settings)
    today=now.astimezone(IST).date().isoformat()
    return dict(inherit=KEY not in settings and not p and settings.get('KITE_CONFIRM_LIVE_ORDER')=='YES',
                live_test=p.get('live_test_day')==today and p.get('approval')==today,
                separate_positions=p.get('live_test_day')==today and p.get('separate_positions') is True,
                bank_enabled=settings.get('BANKNIFTY_LIVE_ENABLED') is True,
                plus_enabled=settings.get('NIFTY_PLUS_LIVE_ENABLED') is True,
                plus_test=settings.get('NIFTY_CONDOR_TEST') is True,
                account=account,today=today,revision=p.get('revision',0),
                bound=bool(p.get('binding')),enabled=p.get('enabled') is True,
                worker=p.get('worker') is True,approved=p.get('approval')==today,
                managed=KEY in settings,profile_enabled=settings.get('BANKNIFTY_LIVE_ENABLED') is True)


def change(account,settings,body,now,verify):
    previous=policy(account,settings)
    state=status(account,settings,now)
    if body.get('revision')!=state['revision'] or body.get('account')!=account:
        raise ValueError('Profile settings changed. Reload BANKNIFTY controls.')
    action=body.get('action')
    record=dict(account=account,binding=previous.get('binding',''),enabled=state['enabled'],
                worker=state['worker'],approval=previous.get('approval',''),revision=state['revision']+1)
    if action=='revoke':
        record['approval']=''
    elif action=='save':
        enabled=body.get('enabled') is True
        worker=body.get('worker') is True
        if enabled and not state['profile_enabled']:
            raise ValueError('Enable LIVE entries and save the Kite profile first.')
        if enabled or (worker and not state['worker']) or body.get('user'):
            identity=digest(verify())
            if not identity or (body.get('user') and identity!=digest(body['user'])):
                raise ValueError('Enter the Kite user ID matching the saved session.')
            if record['binding'] and record['binding']!=identity:
                raise ValueError('This profile is bound to another account. Reconcile existing baskets first.')
            record['binding']=identity
        record.update(enabled=enabled,worker=worker,approval='')
    elif action=='approve':
        if state['live_test'] and 'live_test' not in body:
            raise ValueError('Refresh Kite Setup to confirm the BANKNIFTY LIVE TEST setting.')
        if body.get('ack') is not True or body.get('today')!=state['today']:
            raise ValueError('Reload and confirm today’s IST approval.')
        if not state['profile_enabled'] or settings.get('KITE_CONFIRM_LIVE_ORDER')!='YES':
            raise ValueError('Save the Kite profile with LIVE permission first.')
        if state['inherit'] and body.get('inherit') is True:
            # Only explicit daily consent can initialize an unconfigured deployment.
            # Never replace an existing account binding or a server disable.
            identity=digest(verify())
            if not identity:
                raise ValueError('Reconnect the saved Kite account.')
            record.update(binding=identity,enabled=True)
        elif not (state['bound'] and state['enabled']):
            raise ValueError('Save both LIVE switches and the verified account binding first.')
        elif digest(verify())!=record['binding']:
            raise ValueError('Kite identity changed. Reconnect the bound account.')
        record['approval']=state['today']
        if body.get('live_test') is True:
            if not state['bank_enabled'] or body.get('test_ack') is not True:
                raise ValueError('Enable BANKNIFTY LIVE and acknowledge real-money testing first.')
            record['live_test_day']=state['today']
            record['separate_positions']=body.get('separate_positions') is True
    else:
        raise ValueError('Unknown BANKNIFTY setting.')
    return record


def handle(account,body,profiles,load,save,lock,clock,client):
    if account not in profiles:
        raise ValueError('Choose a valid profile.')
    settings=with_policy(account,profiles[account],load())
    # Shared server approval only. Entry switches are checked independently at dispatch.
    bank_enabled=settings.get('BANKNIFTY_LIVE_ENABLED') is True
    if body.get('live_test') is True and not bank_enabled:
        raise ValueError('Save the BANKNIFTY LIVE switch first.')
    if settings.get('NIFTY_PLUS_LIVE_ENABLED') is True:
        settings=dict(settings,BANKNIFTY_LIVE_ENABLED=True)
    if body.get('action')=='read':
        return dict(status(account,settings,clock()),bank_enabled=bank_enabled)
    def verify():
        try:
            profile=client(account)[0].profile()
            if 'NFO' in profile['exchanges'] and 'NRML' in profile['products']:
                return profile['user_id']
        except Exception:
            pass
        raise ValueError('Reconnect the saved Kite profile and verify NFO and NRML access.')
    record=change(account,settings,body,clock(),verify)
    with lock:
        data=load()
        policies=dict(data.get(KEY,{}))
        if policies.get(account)!=settings.get(KEY):
            raise ValueError('Another session updated this profile. Reload the controls.')
        if record.get('binding') and any(other!=account and policy(other,{KEY:policies[other]} if other in policies else {}).get('binding')==record['binding'] for other in profiles):
            raise ValueError('This Kite account already belongs to another profile.')
        policies[account]=record
        save({KEY:policies})
    return dict(status(account,dict(settings,**{KEY:record}),clock()),bank_enabled=bank_enabled)


def with_policy(account,settings,app_settings):
    policies=app_settings.get(KEY,{})
    return dict(settings,**{KEY:policies[account]}) if account in policies else settings

