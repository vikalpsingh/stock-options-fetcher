"""Dated official constituent discovery, never watchlist auto-insertion."""
import csv,io
from datetime import date
URL='https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv'
def discover(text,asof,valid_stocks,today):
    stamp=date.fromisoformat(asof)
    if not 0<=(today-stamp).days<=31:raise ValueError('Official constituent date missing/stale')
    rows=list(csv.DictReader(io.StringIO(text)))
    if not rows or 'Symbol' not in rows[0]:raise ValueError('Invalid official constituents CSV')
    return [dict(symbol=r['Symbol'].strip().upper(),sector=r.get('Industry','UNKNOWN'),asof=asof,source=URL,status='WATCH ONLY') for r in rows if r['Symbol'].strip().upper() in valid_stocks]

def fetch(valid_stocks,today):
    from urllib.request import urlopen,Request
    from email.utils import parsedate_to_datetime
    with urlopen(Request(URL,headers={'User-Agent':'IncomeDesk/1.0'}),timeout=15) as response:
        # Retrieval date is not passed off as the constituent publication date.
        modified=response.headers.get('Last-Modified')
        if not modified:raise ValueError('Official constituent publication timestamp unavailable')
        asof=parsedate_to_datetime(modified).date().isoformat()
        content=response.read(1000000).decode('utf-8-sig')
    return discover(content,asof,valid_stocks,today)
