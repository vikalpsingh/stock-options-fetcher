"""Read-only, signed Black-76 weekend changes. Never used for order prices."""
from datetime import date, datetime, time, timedelta
from math import isfinite
from nifty_options_engine.market_session import IST, get_nse_market_session
from nifty_options_engine.directional_trend import timestamp
from nifty3.options_analytics import price, solve
from .market import RATE

SHOCKS = (-2, -1, 0, 1, 2)
YEAR = 365 * 86400


def window(now):
    now = now.astimezone(IST)
    friday = now.date() + timedelta(days=4-now.weekday())
    def boundary(day, key, step):
        for _ in range(8):
            session = get_nse_market_session(datetime.combine(day, time(12), IST))
            if session['status'] == 'SESSION_UNKNOWN':
                raise ValueError('Exchange calendar unavailable')
            if session[key]:
                return datetime.combine(day, time.fromisoformat(session[key]), IST)
            day += timedelta(days=step)
        raise ValueError('Session unavailable')
    start = boundary(friday, 'close_time', -1)
    end = boundary(friday+timedelta(days=3), 'open_time', 1)
    # Include Monday pre-open or a holiday extension of the preceding weekend.
    if now.weekday() < 4:
        previous = friday-timedelta(days=7)
        opening = boundary(previous+timedelta(days=3), 'open_time', 1)
        if now < opening:
            return boundary(previous, 'close_time', -1), opening
    return start, end


def unit_changes(spot, forward, strike, kind, premium, at, expiry, start, end):
    if expiry <= end:
        raise ValueError('Expires before reopening')
    years = (expiry-at).total_seconds()/YEAR
    iv = solve(forward, strike, years, RATE, premium, kind)
    def mark(when, shock):
        t = (expiry-when).total_seconds()/YEAR
        f = spot*(1+shock/100)*(forward/spot)**(t/years)
        return price(f, strike, t, RATE, iv, kind)
    base = mark(start, 0)
    return [mark(end, shock)-base for shock in SHOCKS]


def snapshot(m, master, book, now, symbols):
    """Use quoted forwards where available. Label flat basis / last-price proxies."""
    try:
        start, end = window(now)
        at = timestamp(m['spot_time'])
        live = m['quality']=='LIVE'
        if live:
            if not -1 <= (now-at).total_seconds() <= 15:
                raise ValueError('Stale spot')
        elif m['quality']!='HISTORICAL' or at.date().isoformat()!=m['session']['last_trading_date']:
            raise ValueError('Invalid spot date')
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    result = dict(start=start.isoformat(), end=end.isoformat(), asof=at.isoformat(),
                  spot=m['spot'], shocks=SHOCKS, units={})
    rows = {r['tradingsymbol']: r for r in master if r.get('name')==m['underlying'] and r.get('exchange')=='NFO'}
    futures = {str(r['expiry'])[:10]:s for s,r in rows.items() if r.get('instrument_type')=='FUT'}
    def quote(symbol):
        q = book.get('NFO:'+symbol,{})
        row = m['chain'].get(symbol,{})
        if q:
            from nifty3.market_analytics import midpoint
            try:
                b,a,when,_ = midpoint(q,now,live)
                return (a+b)/2,when,False
            except (KeyError,ValueError,TypeError,IndexError):
                if not live and q.get('last_price'):
                    return float(q['last_price']),timestamp(q.get('last_trade_time') or q['timestamp']),True
        if not live and row.get('mark'):
            return row['mark'],timestamp(row['asof']),row['source']=='LTP'
        raise ValueError('Quote missing')
    for symbol in symbols:
        try:
            row = rows.get(symbol) or m['chain'][symbol]
            day = str(row['expiry'])[:10]
            expiry = datetime.combine(date.fromisoformat(day), time(15,30), IST)
            premium,when,last = quote(symbol)
            def valid(t):
                return t.date()==at.date() and (not live or abs((t-at).total_seconds())<=15)
            if not valid(when):
                continue
            forward = None
            ref = m.get('forward')
            if day==m['expiry'] and ref and valid(timestamp(ref['asof'])):
                forward = ref['price']
            elif day in futures:
                try:
                    f,ft,ltp = quote(futures[day])
                    if valid(ft) and not ltp:
                        forward = f
                except (ValueError,TypeError,KeyError):
                    pass
            values = unit_changes(m['spot'],forward or m['spot'],float(row['strike']),
                                  row['instrument_type'],premium,at,expiry,start,end)
            if all(isfinite(v) for v in values):
                result['units'][symbol] = dict(values=values,proxy=not forward,last=last)
        except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError):
            continue
    return result
