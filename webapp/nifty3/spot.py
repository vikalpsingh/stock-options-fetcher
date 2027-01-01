"""NIFTY3 spot fetch validates against response time, not request start."""
from datetime import timedelta
from time import monotonic
from app_time import get_quote_age_seconds

# NIFTY3 index snapshot only: tolerate <=1s broker/server clock skew.
# Never rewrite timestamps or relax the 15s stale limit / option execution checks.
MAX_FUTURE_SKEW_SECONDS = 1.0


def fetch_spot(kite,now,session):
    started=monotonic()
    for _ in range(2):
        quote=kite.quote(['NSE:NIFTY 50']).get('NSE:NIFTY 50') or {}
        received=now+timedelta(seconds=monotonic()-started)
        age=get_quote_age_seconds(quote,received)
        if session.get('status')=='MARKET_CLOSED' or (age is not None and -MAX_FUTURE_SKEW_SECONDS <= age <= 15):
            return quote,received
    age=get_quote_age_seconds(quote,received)
    detail='missing or invalid broker timestamp' if age is None else f'quote age {age:.1f}s'
    raise ValueError('NIFTY spot requires a timestamp within 15 seconds after fresh Kite retry: '+detail+'. Check Kite market data and server IST clock; no order sent.')


def receipt_time(quotes, keys, clock):
    # Wait out subsecond exchange clock skew without rewriting broker timestamps.
    from time import sleep
    now = clock()
    ages = [get_quote_age_seconds(quotes.get(key) or {}, now) for key in keys]
    delay = max((-age for age in ages if age is not None and -MAX_FUTURE_SKEW_SECONDS <= age < 0), default=0)
    if delay:
        sleep(delay + .005)
        now = clock()
    return now
