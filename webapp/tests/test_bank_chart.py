import json
import os
from datetime import datetime, timedelta
from math import sin
from pathlib import Path
import shutil
import subprocess

import pytest
from banknifty import chart
from chart_ui import render
from chart_data import instrument, load_chart
from nifty_options_engine.market_session import IST

NOW=datetime(2026,11,27,14,0,tzinfo=IST)
MASTER=[dict(exchange='NSE',segment='INDICES',tradingsymbol='NIFTY BANK',instrument_token=123)]
MASTER.extend(dict(name='BANKNIFTY',exchange='NFO',expiry='2026-12-29',instrument_type=k,
                   strike=p,tradingsymbol=f'BANKNIFTY{p}{k}',instrument_token=p or 777,lot_size=30,tick_size=.05)
              for k,p in [('PE',58000),('PE',57000),('CE',68000),('CE',69000),('FUT',0)])


class Feed:
    def __init__(self):
        self.calls=[]
        self.saved={}

    def cache(self,key,fn,ttl):
        if key not in self.saved:
            self.saved[key]=fn()
        return self.saved[key]

    def historical_data(self,token,start,end,interval):
        self.calls.append((token,start,end,interval))
        bars=[]
        for i in range((end.date()-start.date()).days+1):
            d=start+timedelta(days=i)
            if d.weekday()>4:
                continue
            for minute in ([0] if interval=='day' else range(555,930,int(interval[:-6]))):
                t=d.replace(hour=minute//60,minute=minute%60,second=0,microsecond=0)
                price=63000+500*sin(d.toordinal()/17)+100*sin(minute/50)+minute/10
                bars.append(dict(date=t,open=price-7,high=price+20,low=price-17,close=price,volume=100 if token==777 else 0))
        return bars[::-1]

    def quote(self,keys):
        return {k:dict(timestamp=NOW,last_price=63300,volume=1000,ohlc={'close':63000}) for k in keys}


@pytest.fixture
def feed(monkeypatch):
    monkeypatch.setattr(chart,'historical',lambda k,*args:k.historical_data(*args))
    monkeypatch.setattr('banknifty.market.historical',chart.historical)
    return Feed()


def test_pages(feed):
    data=chart.history(feed,123,NOW,60,'day',feed.cache,{})
    assert len(data['candles'])>1200
    assert len(feed.calls)==6
    assert all(i=='day' and (end-start).days<=365 for _,start,end,i in feed.calls)
    times=[r['time'] for r in data['candles']]
    assert times==sorted(set(times))
    assert len(data['ema50'])==len(times)
    chart.history(feed,123,NOW,24,'day',feed.cache,{})
    assert len(feed.calls)==6
    with pytest.raises(ValueError):
        chart.history(feed,123,NOW,60,'5minute',feed.cache,{})
    with pytest.raises(ValueError):
        chart.history(feed,123,NOW,3,'week',feed.cache,{})
    for key in list(feed.saved)[2:]:
        feed.saved[key]=[]
    assert 'INCOMPLETE' in chart.history(feed,123,NOW,60,'day',feed.cache,{})['status']


def test_week(feed):
    rows=chart.daily_history(feed,123,NOW,6,feed.cache)
    weeks=chart.weekly(rows,NOW)
    last=[b for b in rows if b['date'].isocalendar()[:2]==weeks[-1]['date'].isocalendar()[:2]]
    assert weeks[-1]['open']==last[0]['open'] and weeks[-1]['close']==last[-1]['close']
    assert weeks[-1]['high']==max(b['high'] for b in last)
    assert weeks[-1]['low']==min(b['low'] for b in last)
    assert weeks[-1]['date'].date()<NOW.date()-timedelta(days=4)


def test_direction(feed):
    data=chart.snapshot(feed,MASTER,123,NOW,feed.cache)
    assert all(data['frames'].values())
    for r in data['frames'].values():
        assert all(0<=r[k]<=100 for k in ('adx','plus','minus','rsi'))
        assert r['atr']>0
    assert data['watch']['PE']['strike']==58000
    assert data['vwap']['source']=='CANDLE_VWAP_APPROXIMATE'
    assert 'Prev day' in data['levels'] and 'Prev week' in data['levels']
    assert chart.snapshot(feed,MASTER[:-1],123,NOW,feed.cache)['vwap'] is None
    votes={k:dict(bias='BULL',strength='Strong') for k in data['frames']}
    assert chart.direction(votes,False)=='STRONG_BULL'
    votes['day']['bias']='BEAR'
    assert chart.direction(votes,False)=='UNCERTAIN'


def test_chart_browser(feed,tmp_path):
    node=shutil.which('node')
    lib=Path(os.environ.get('CHART_TEST_LIB',str(tmp_path/'missing')))
    if not node or not lib.is_file():
        pytest.skip('Set CHART_TEST_LIB to the pinned Lightweight Charts 5.0.9 file')
    row=instrument(MASTER[0])
    results={str(m):load_chart(row,feed,MASTER,NOW,'day',feed.cache,months=m)
             for m in (0,1,3,6,12,24,36,60)}
    results['weekly']=load_chart(row,feed,MASTER,NOW,'day',feed.cache,months=60,interval='week')
    fixture=tmp_path/'bank.json'
    fixture.write_text(json.dumps(dict(html=render([]).decode(),results=results,
                         snapshot=chart.snapshot(feed,MASTER,123,NOW,feed.cache))),encoding='utf8')
    modules=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
    env=dict(os.environ)
    if modules.exists():
        env['NODE_PATH']=str(modules)
    subprocess.run([node,str(Path(__file__).with_suffix('.cjs')),str(lib),str(fixture)],
                   env=env,check=True,timeout=80)



def test_dispatch_and_stale_snapshot(feed,tmp_path):
    from chart_registry import ChartRepository
    from chart_service import dispatch
    repo=ChartRepository(tmp_path/'charts.db')
    key=instrument(MASTER[0])['id']
    def request(action,**params):
        return dispatch(repo,'test',action,dict(id=[key],**params),NOW,lambda:MASTER,lambda:feed,feed.cache)
    chart_data=request('data',months=['60'],frame=['day'])
    assert len(chart_data['candles'])>1200
    assert request('direction')['underlying']=='BANKNIFTY'
    with pytest.raises(ValueError):
        request('data',months=['60'],frame=['5minute'])
    with pytest.raises(ValueError):
        request('direction',weak=['28'],strong=['25'])
    for key,values in feed.saved.items():
        if '5minute' in key:
            feed.saved[key]=[row for row in values if row['date']<NOW-timedelta(hours=1)]
    data=chart.snapshot(feed,MASTER,123,NOW,feed.cache)
    assert data['direction']=='UNCERTAIN' and '5minute' in data['stale']


def test_conflicting_prices_and_missing_volume(feed):
    chart.daily_history(feed,123,NOW,6,feed.cache)
    chunk=next(iter(feed.saved.values()))
    chunk.append(dict(chunk[-1],close=100))
    with pytest.raises(ValueError,match='Conflicting'):
        chart.daily_history(feed,123,NOW,6,feed.cache)
    feed.saved.clear()
    data=chart.snapshot(feed,MASTER,123,NOW,feed.cache)
    assert data['vwap']
    for key,values in feed.saved.items():
        if key.startswith('bn:fut:'):
            for row in values:
                row['volume']=0
    assert chart.snapshot(feed,MASTER,123,NOW,feed.cache)['vwap'] is None



@pytest.mark.parametrize('regime,side',[('STRONG_BULL','PE'),('MODERATE_BEAR','CE'),('SIDEWAYS','BOTH')])
def test_trading_highlight(regime,side):
    market=dict(quality='LIVE',regime=regime,asof=NOW.isoformat(),spot_time=NOW.isoformat(),
                intelligence=dict(direction=regime,freshness='Live'))
    row=dict(id='pick',rank=77,aligned=True,eligible=True,blocks=[],strategy_type=side,
             legs=[dict(asof=NOW.isoformat())])
    candidates={side:[dict(row,id='blocked',rank=98,eligible=False),row]}
    assert chart.highlight(market,candidates,NOW)['id']=='pick'
    assert chart.highlight(market,candidates,NOW+timedelta(seconds=16))['id'] is None
    assert chart.highlight(dict(market,research=True),candidates,NOW)['id'] is None
    assert chart.highlight(dict(market,regime='UNCERTAIN'),candidates,NOW)['id'] is None
    row['blocks'].append('Risk')
    assert chart.highlight(market,candidates,NOW)['id'] is None

