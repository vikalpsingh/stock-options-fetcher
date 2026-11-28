from collections import Counter
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import json
import pytest

from chart_registry import ChartRepository,seeds,DEFAULT_ID as INITIAL_ID,CATEGORIES
from chart_data import search,resolve,instrument,technical
from chart_service import dispatch

DEFAULT_ID='SEED:Indian Stocks:NSE/BSE:CAPLIPOINT'

NOW=datetime(2026,11,27,14,tzinfo=ZoneInfo('Asia/Kolkata'))


def master(symbol='CAPLIPOINT',token=123,exchange='NSE'):
    return dict(tradingsymbol=symbol,name='Caplin Point Laboratories' if symbol=='CAPLIPOINT' else symbol,
                instrument_token=token,exchange=exchange,segment=exchange,instrument_type='EQ',expiry='')


def test_exact_seed_identity_counts():
    rows=seeds()
    assert Counter(r['market_category'] for r in rows)=={'Index':3,'Indian Stocks':42}
    assert len({r['id'] for r in rows})==45
    assert len({r['id'] for r in rows if r['display_symbol']=='INFY'})==1
    assert len({r['id'] for r in rows if r['display_symbol']=='NIFTY1!'})==0
    indian=[r['display_symbol'] for r in rows if r['market_category']=='Indian Stocks']
    assert indian==sorted(indian)
    assert all(r['instrument_token'] is None for r in rows)
    assert all(r['exchange']=='NSE' for r in rows if r['market_category']=='Index')


def test_seed_idempotence_removals_preferences_and_account_isolation(tmp_path):
    repo=ChartRepository(tmp_path/'charts.db');repo.initialize('a');repo.initialize('b')
    state=repo.state('a');assert state['settings']['selected']==INITIAL_ID
    assert state['settings']['category']=='Index'
    assert state['settings']['timeframe']=='30minute'
    repo.update('a','favourite',{'id':DEFAULT_ID})
    repo.update('a','settings',dict(category='Indian Stocks',selected=DEFAULT_ID,timeframe='day',indicators=False))
    repo.update('a','remove',{'id':DEFAULT_ID});repo.initialize('a')
    assert len(repo.state('a')['instruments'])==44
    assert len(repo.state('b')['instruments'])==45
    reopened=ChartRepository(repo.path);assert reopened.state('a')['settings']['timeframe']=='day'


def test_search_outside_seed_and_no_guessing():
    rows=[master('FIEMIND'),master('SANSERA',2),master()]
    assert search(rows,'FIEM',NOW)[0]['display_symbol']=='FIEMIND'
    assert search(rows,'SANSERA',NOW)[0]['display_symbol']=='SANSERA'
    assert search(rows,'CAPLIN',NOW)[0]['display_symbol']=='CAPLIPOINT'
    seed=next(r for r in seeds() if r['id']==DEFAULT_ID)
    assert resolve(seed,[],NOW)['status']=='INSTRUMENT UNVERIFIED'
    assert resolve(seed,rows,NOW)['instrument']['id'].startswith('KITE:NSE:NSE:')


def test_foreign_and_futures_not_substituted():
    rows=[master('NIFTY',9)]
    for seed in seeds():
        if seed['market_category']=='US Stocks':
            assert resolve(seed,rows,NOW)['status']=='DATA PROVIDER REQUIRED'
        if seed['display_symbol']=='NIFTY1!':
            assert resolve(seed,rows,NOW)['status']==('DATED CONTRACT REQUIRED' if seed['exchange']=='NFO' else 'DATA PROVIDER REQUIRED')


def test_canonical_binding_preserves_favourite_and_removes_duplicate(tmp_path):
    repo=ChartRepository(tmp_path/'bind.db');repo.initialize('a')
    row=instrument(master());repo.update('a','favourite',{'id':DEFAULT_ID})
    repo.update('a','add',row);repo.bind('a',DEFAULT_ID,row)
    state=repo.state('a');assert len(state['instruments'])==45
    assert state['settings']['selected']==INITIAL_ID
    assert repo.item('a',DEFAULT_ID)['id']==row['id']
    assert next(r for r in state['instruments'] if r['id']==row['id'])['favourite']
    assert repo.item('b',DEFAULT_ID) is None


def test_completed_bars_warmup_and_finite_indicators():
    bars=[dict(date=NOW-timedelta(minutes=30*(301-i)),open=100+i,high=102+i,low=99+i,close=101+i) for i in range(300)]
    bars.append(dict(date=NOW,open=9999,high=10001,low=9998,close=10000))
    result=technical(bars,NOW,'30minute')
    assert result['bars_loaded']==300
    assert result['indicators']['EMA200'] is not None
    assert result['indicators']['regime']=='BULL'
    assert result['indicators']['RSI14']==100
    assert len(result['candles'])==300
    assert technical(bars[:20],NOW,'30minute')['indicators']['EMA200'] is None
    bars[0]['high']=float('nan')
    with pytest.raises(ValueError):technical(bars,NOW,'30minute')


def test_unsupported_provider_never_calls_kite(tmp_path):
    repo=ChartRepository(tmp_path/'provider.db');repo.initialize('a')
    row=dict(id='legacy-us',display_symbol='NVDA',market_category='US Stocks',exchange='US',currency='USD')
    with repo.connect() as db:
        db.execute('INSERT INTO chart_v2_watchlist(account,id,data,sort_order) VALUES (?,?,?,?)',('a',row['id'],json.dumps(row),999))
    def forbidden(*a):pytest.fail('US chart must not call Kite')
    result=dispatch(repo,'a','data',{'id':[row['id']]},NOW,forbidden,forbidden,forbidden)
    assert result['status']=='DATA PROVIDER REQUIRED'
    assert result['instrument']['currency']=='USD'


def test_readonly_chart_service_uses_master_history_and_quote(tmp_path):
    class Broker:
        def historical_data(self,token,start,end,interval):
            assert token==123 and interval=='30minute'
            return [dict(date=start+timedelta(minutes=30*i),open=100,high=102,low=99,close=101) for i in range(240)]
        def quote(self,keys):return {'NSE:CAPLIPOINT':{'last_price':105,'ohlc':{'close':100},'timestamp':NOW.isoformat()}}
        def __getattr__(self,key):pytest.fail('Unexpected broker call '+key)
    repo=ChartRepository(tmp_path/'read.db')
    result=dispatch(repo,'a','data',{'id':[DEFAULT_ID]},NOW,lambda:[master()],Broker,lambda k,f,t:f())
    assert result['last_price']==105
    assert result['day_change_pct']==pytest.approx(5)
    assert result['option_supported'] is False and result['wheel']['decision']=='WAIT'
    assert repo.item('a',DEFAULT_ID)['id'].startswith('KITE:')


def test_tampered_add_cannot_register_unverified_instrument(tmp_path):
    repo=ChartRepository(tmp_path/'add.db')
    with pytest.raises(ValueError):
        dispatch(repo,'a','update',dict(action=['add'],value=[json.dumps({'id':'fake','instrument_token':99})]),NOW,lambda:[master()],None,None)


def test_ui_categories_and_request_cancellation():
    from chart_ui import render
    html=render([('home','Home'),('chart','Chart')]).decode()
    assert 'Search any stock, index or symbol...' in html
    assert 'AbortController' in html and 'request!==sequence' in html
    assert 'DATA PROVIDER' not in html or 'provider' in html
    assert '/chart/update' in html and 'requestFullscreen' in html
    assert 'place_order' not in html
