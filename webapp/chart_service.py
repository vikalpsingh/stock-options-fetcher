"""Authenticated handler's read-only Chart service; injected data dependencies."""
import json
from chart_registry import ChartRepository
from chart_data import instrument, search, load_chart, resolve


def dispatch(repo,account,action,params,now,master_loader,client_factory,cache):
    repo.initialize(account)
    get=lambda key,default='':str((params.get(key) or [default])[0])
    def lookup(key):
        owned=repo.item(account,key)
        if owned:return owned
        if key.startswith('KITE:'):
            return next((item for r in master_loader() if (item:=instrument(r)) and item['id']==key),None)
        return None
    if action=='state':return repo.state(account)
    if action=='search':
        query=get('q').strip()
        seeded=[r for r in repo.state(account)['instruments'] if query and query.upper() in (r['display_symbol']+' '+r['company_name']).upper()]
        try:
            matches=search(master_loader(),query,now)
            return dict(results=list({r['id']:r for r in matches+seeded}.values())[:80])
        except Exception:
            return dict(results=seeded,reason='Kite instrument master unavailable. Connect Kite Setup; international symbols require an authorised provider.')
    if action=='direction':
        from banknifty.chart import snapshot
        masters=master_loader()
        row=lookup(get('id'))
        result=resolve(row,masters,now) if row else {}
        resolved=result.get('instrument',{})
        if result.get('status')!='RESOLVED' or resolved.get('provider_symbol')!='NIFTY BANK' or resolved.get('segment')!='INDICES':
            raise ValueError('Verified BANKNIFTY required')
        return snapshot(client_factory(),masters,resolved['instrument_token'],now,cache,
                        float(get('weak','18')),float(get('strong','25')))
    if action=='data':
        row=lookup(get('id'))
        if not row:raise ValueError('Instrument not found; search the current master')
        # Unsupported providers do not even instantiate a Kite client.
        preliminary=resolve(row,[],now)
        if preliminary['status'] in {'DATA PROVIDER REQUIRED','DATED CONTRACT REQUIRED'}:return preliminary
        result=load_chart(row,client_factory(),master_loader(),now,get('frame','30minute'),cache,repo.state(account)['settings'].get('scripts',{}),
                          months=int(get('months','0')),interval=get('interval','day'))
        verified=result.get('instrument') or {}
        if verified.get('provider')=='KITE' and row['id'].startswith('SEED:'):
            repo.bind(account,row['id'],verified)
        return result
    if action=='update':
        value=json.loads(get('value','{}'));operation=get('action')
        if not isinstance(value,dict):raise ValueError('Invalid chart setting')
        if operation=='add':
            key=value.get('id')
            value=next((item for r in master_loader() if (item:=instrument(r)) and item['id']==key),None)
            if not value or value['expiry'] and value['expiry']<now.date().isoformat():
                raise ValueError('A current provider-verified instrument is required')
        repo.update(account,operation,value)
        return {'ok':True}
    raise ValueError('Unknown chart action')
