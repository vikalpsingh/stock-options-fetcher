"""NIFTY3 spot fetch validates against response time, not request start."""
from datetime import timedelta
from time import monotonic
from app_time import is_quote_fresh,get_quote_age_seconds


def fetch_spot(kite,now,session):
    started=monotonic()
    for _ in range(2):
        quote=kite.quote(['NSE:NIFTY 50']).get('NSE:NIFTY 50') or {}
        received=now+timedelta(seconds=monotonic()-started)
        if session.get('status')=='MARKET_CLOSED' or is_quote_fresh(quote,15,received):
            return quote,received
    age=get_quote_age_seconds(quote,received)
    detail='missing or invalid broker timestamp' if age is None else f'quote age {age:.1f}s'
    raise ValueError('NIFTY spot requires a timestamp within 15 seconds after fresh Kite retry: '+detail+'. Check Kite market data and server IST clock; no order sent.')
