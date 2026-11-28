"""Read-only preview integration. No broker mutation methods are reachable."""
from .domain import configuration,expiries,generate,preview
from app_time import is_quote_fresh
from nifty_options_engine.market_session import get_nse_market_session


def dispatch(repo,account,action,body,now,kite_factory,master_loader,context_loader,risk_config):
    repo.initialize(account)
    if action=='state':return repo.state(account)
    if action in {'config','generate','preview','place','close','disable'}:
        repo.authorize(account,body.get('csrf'))
    if action=='config':return dict(config=repo.save_config(account,body['config']))
    if action=='disable':
        return dict(config=repo.save_config(account,{**repo.state(account)['config'],'entries_enabled':False}))
    if action in {'place','close'}:
        raise PermissionError('NIFTY 3.0 execution is not activated. No order was submitted.')
    if action=='expiries':return dict(expiries=expiries(master_loader(),now))
    if action not in {'generate','preview'}:raise ValueError('Unknown NIFTY 3.0 operation')
    config=configuration(body.get('config') or repo.state(account)['config'])
    kite=kite_factory();master=master_loader()
    quote=kite.quote(['NSE:NIFTY 50']).get('NSE:NIFTY 50',{})
    session=get_nse_market_session(now)
    if session['status']!='MARKET_CLOSED' and not is_quote_fresh(quote,15,now):
        raise ValueError('Refresh NIFTY spot: verified timestamp within 15 seconds required during an open or unverified session')
    basket=generate(config,master,quote.get('last_price'),now)
    context=context_loader(basket['selection'],master)
    context={**context,'market_session':session}
    # Re-generate against the context spot: never approve an outdated shorter OTM distance.
    fresh=generate(config,master,context['spot'],context['now'])
    if fresh['selection']!=basket['selection']:raise ValueError('Spot moved enough to change strikes; regenerate basket')
    return repo.save_preview(account,preview(fresh,context,risk_config),now)
