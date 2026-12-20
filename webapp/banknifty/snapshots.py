"""Last-session research fallback. Store market data before account enrichment."""
import json
import logging
import sqlite3
from datetime import date

from nifty_options_engine.directional_trend import timestamp


def store(repo, market, day):
    try:
        if not market['spot_time'] or timestamp(market['spot_time']).date().isoformat()!=day:
            return
        payload=json.dumps(market,allow_nan=False)
        with repo.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS banknifty_market_snapshot(
                owner TEXT, expiry TEXT, session_date TEXT, snapshot TEXT,
                PRIMARY KEY(owner,expiry))""")
            db.execute('DELETE FROM banknifty_market_snapshot WHERE owner=? AND session_date<?',
                       (repo.owner,day))
            db.execute('INSERT OR REPLACE INTO banknifty_market_snapshot VALUES(?,?,?,?)',
                       (repo.owner,market['expiry'],day,payload))
    except (sqlite3.Error,ValueError,TypeError) as exc:
        logging.getLogger(__name__).warning('BANKNIFTY snapshot unavailable %s',type(exc).__name__)


def restore(repo, session, today, expiry):
    if session['status']!='MARKET_CLOSED':
        raise ValueError('Session changed. Refresh BANKNIFTY.')
    day=session['last_trading_date']
    rows={}
    with repo.connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='banknifty_market_snapshot'").fetchone():
            rows=dict(db.execute('SELECT expiry,snapshot FROM banknifty_market_snapshot WHERE owner=? AND session_date=? AND expiry>?',
                                 (repo.owner,day,today.isoformat())))
    dates={key:(date.fromisoformat(key)-today).days for key in rows}
    key=expiry or min(dates,key=lambda k:(abs(dates[k]-28),-dates[k] if repo.desk.symbol=="NIFTY" else 0),default=None)
    if key not in rows:
        raise ValueError(f'No saved BANKNIFTY prices for {day} for this expiry. Reconnect Kite in Kite Setup and refresh.')
    m=json.loads(rows[key])
    m.update(session=session,account_missing=True,cached=True,dates=dates,dte=dates[key])
    return m
