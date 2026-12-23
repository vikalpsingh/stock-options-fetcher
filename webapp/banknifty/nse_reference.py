"""Public NSE reference data only. Never share a Kite HTTP session."""
import csv
import io
import math
import threading
import time
from datetime import datetime, timedelta
from nifty_options_engine import market_session as calendar

HOLIDAY_URL='https://www.nseindia.in/api/holiday-master?type=trading'
MEMBERS='https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv'
INDEX='https://www.nseindia.in/api/NextApi/apiClient/marketWatchApi?functionName=getIndicesData&symbol=NIFTY%2050'
_lock=threading.Lock()
_next={}
_source=None

# NSE/FAOP/78112 and NSE/CMTR/78111, issued 22 Dec 2026.
# October 29 is the last regular weekday closure. November and December
# holidays fall on weekends, which the trading feed may omit.
WEEKDAY_CLOSURES_2027=frozenset('2027-'+d for d in (
    '01-26','03-10','03-22','03-26','04-14','04-15','04-19','05-17','06-16','10-29'))


def january_reference():
    """BANKNIFTY expiry counting only. Never authorize an exchange session."""
    error=_feeds['holidays'][1]
    unavailable=error in (None,'2027 absent from NSE F&O feed','Timeout','ReadTimeout',
                          'ConnectTimeout','ConnectionError','HTTPError') or str(error).startswith('NSE HTTP ')
    return not calendar.calendar_2027() and unavailable


def holidays(payload):
    def read(segment):
        dates={}
        for row in payload[segment]:
            day=datetime.strptime(row['tradingDate'],'%d-%b-%Y').date()
            if day.year!=2027:
                continue
            name=row['description'].strip()
            if not name or day.isoformat() in dates:
                raise ValueError('Invalid holiday row')
            dates[day.isoformat()]=name
        return dates
    fo,cm=read('FO'),read('CM')
    # Reject partial years, disagreement between cash and derivatives, or wrong reports.
    if (fo.keys()!=cm.keys() or not 10<=len(fo)<=35 or
            '2027-01-26' not in fo or (max(fo)<'2027-11-01' and
                                       not WEEKDAY_CLOSURES_2027.issubset(fo))):
        raise ValueError('Incomplete 2027 exchange calendar')
    return fo


def constituents(csv_text,report,now):
    members={}
    for row in csv.DictReader(io.StringIO(csv_text.lstrip('\ufeff'))):
        symbol=row['Symbol'].strip()
        sector=row['Industry'].strip()
        if not symbol or symbol in members or not sector or row['Series']!='EQ':
            raise ValueError('Invalid constituent')
        members[symbol]=sector
    if len(members)!=50:
        raise ValueError('Incomplete NIFTY 50')
    observed=datetime.strptime(report['timestamp'],'%d-%b-%Y %H:%M:%S').replace(tzinfo=calendar.IST)
    session=calendar.get_nse_market_session(now)
    if session['regular_session_open']:
        if not timedelta(0)<=now-observed<=timedelta(minutes=15):
            raise ValueError('Stale constituent data')
    elif observed.date().isoformat()!=session['last_trading_date']:
        raise ValueError('Wrong session')
    caps={}
    for row in report['data']:
        symbol=row['symbol']
        if symbol=='NIFTY 50':
            continue
        value=float(row['ffmc'])
        if not math.isfinite(value) or value<=0 or symbol in caps:
            raise ValueError('Invalid free float')
        caps[symbol]=value
    if caps.keys()!=members.keys():
        raise ValueError('NSE membership mismatch')
    total=sum(caps.values())
    return dict(asof=observed.date().isoformat(),observed=observed.isoformat(),
                source='NSE free-float market cap Â· Nifty Indices membership',
                constituents={s:dict(sector=members[s],weight=100*v/total) for s,v in caps.items()})


YEAR_URL=HOLIDAY_URL+'&year=2027'
_feeds={'weights':(None,None),'holidays':(None,None)}
_checked={}
_busy=set()


def status(now):
    out={}
    for key,url in [('weights',INDEX),('holidays',HOLIDAY_URL)]:
        success,error=_feeds[key]
        valid=bool(current(now) if key=='weights' else calendar.calendar_2027())
        if key=='holidays':
            active=calendar.calendar_2027()
            if active:
                url=active[2]
            elif error=='2027 absent from NSE F&O feed':
                url=YEAR_URL
        out[key]=dict(url=url,success=success,checked=_checked.get(key),error=error,valid=valid,busy=key in _busy)
    out['members']=MEMBERS
    out['observed']=(_source or {}).get('observed')
    return out


def _read(url):
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    retry=Retry(total=1,allowed_methods={'GET'},status_forcelist=[502,503,504],
                respect_retry_after_header=False)
    with requests.Session() as client:
        client.mount('https://',HTTPAdapter(max_retries=retry))
        response=client.get(url,headers={'Accept':'application/json,text/csv,*/*',
            'User-Agent':'Mozilla/5.0','Referer':'https://www.nseindia.com/'},timeout=(6,18),allow_redirects=False)
        if response.status_code!=200:
            raise ValueError(f'NSE HTTP {response.status_code}')
        return response


def _update(key,now):
    global _source
    try:
        if key=='holidays':
            url=HOLIDAY_URL
            # A transport failure on the default endpoint must not prevent a
            # validated year-specific response. Never ignore conflicting dates.
            import requests
            try:
                response=_read(url)
            except (requests.RequestException, TimeoutError, ValueError):
                report={}
            else:
                report=response.json()
            if not any(str(r.get('tradingDate','')).endswith('-2027') for r in report.get('FO',[])):
                if any(str(r.get('tradingDate','')).endswith('-2027') for r in report.get('CM',[])):
                    raise ValueError('Incomplete 2027 exchange calendar')
                url=YEAR_URL
                report=_read(url).json()
                if not any(str(r.get('tradingDate','')).endswith('-2027') for r in report.get('FO',[])):
                    if any(str(r.get('tradingDate','')).endswith('-2027') for r in report.get('CM',[])):
                        raise ValueError('Incomplete 2027 exchange calendar')
                    raise ValueError('2027 absent from NSE F&O feed')
            dates=holidays(report)
            calendar.install_2027(dates,now.date(),url)
        else:
            csv_text=_read(MEMBERS).content.decode('utf-8-sig')
            report=_read(INDEX).json()['data']
            _source=constituents(csv_text,report,now)
        _feeds[key]=(datetime.now(calendar.IST).isoformat(),None)
    except Exception as exc:
        reason=str(exc) if type(exc) is ValueError else type(exc).__name__
        _feeds[key]=(_feeds[key][0],reason)
    finally:
        _checked[key]=datetime.now(calendar.IST).isoformat()
        with _lock:
            _next[key]=time.monotonic()+(3600 if _feeds[key][1]=='2027 absent from NSE F&O feed' else 60 if _feeds[key][1] else 300)
            _busy.discard(key)


def refresh(now,calendar_only=False):
    """Independent jobs keep a holiday timeout off the weight and order paths."""
    for key in (['holidays'] if calendar_only else ['holidays','weights']):
        with _lock:
            if key in _busy or time.monotonic()<_next.get(key,0):
                continue
            if key=='holidays' and calendar.calendar_2027():
                continue
            _busy.add(key)
        threading.Thread(target=_update,args=(key,now),daemon=True,name='nifty-'+key).start()


def current(now):
    source=_source
    if not source:
        return None
    observed=datetime.fromisoformat(source['observed'])
    session=calendar.get_nse_market_session(now)
    if session['regular_session_open']:
        return source if timedelta(0)<=now-observed<=timedelta(minutes=15) else None
    return source if source['asof']==session['last_trading_date'] else None

