"""Synthetic NFO listings. No account, broker or production database access."""
from datetime import timedelta
import pytest
from banknifty.index_spec import PLUS, BANK
from banknifty.nifty_plus import contracts, weights
from banknifty.journal import Journal
from banknifty.strategy import configured, validate
from test_banknifty import NOW, m


def test_nifty_condor_expiry_loss_is_not_stage_loss(m):
    from banknifty.engine import evaluate
    template=next(iter(m['chain'].values()))
    m.update(underlying='NIFTY',spot=25400,chain={},remaining=None,live_entry=True)
    for i,(k,kind,px) in enumerate([(25100,'PE',179.95),(25300,'PE',236.30),
                                    (25800,'CE',320),(25500,'CE',478.25)]):
        symbol=f'NIFTY27JAN{k}{kind}'
        m['chain'][symbol]=dict(template,underlying='NIFTY',instrument_type=kind,
            instrument_token=i+1,strike=k,lot_size=65,tradingsymbol=symbol,
            ask=px if i%2==0 else px+.05,bid=px if i%2 else px-.05)
    c=evaluate(m,list(m['chain']),dict(lots=1,basis='INR_NET_PROFIT',value=5000))
    assert [c['credit'],c['profit'],c['loss'],c['stage_loss']]==pytest.approx([13949,13423,6077,33022.75])
    assert c['stage_cap']==0 and c['configured_stage_cap']==10000
    assert any('Intermediate' in b for b in c['blocks'])


def test_weekly_master_and_holiday_shift(m):
    today=NOW.date()
    base=next(iter(m['chain'].values()))
    rows=[dict(base,name='NIFTY',exchange='NFO',expiry=today+timedelta(days=d),
               tradingsymbol=f'NIFTY{d}PE',instrument_token=d) for d in (0,7,20,27,29,36,90)]
    rows.append(dict(rows[0],name='BANKNIFTY',expiry=today+timedelta(days=28)))
    dates,selected,options,_=contracts(rows,today)
    assert list(dates.values())==[7,20,27,29,36,90]
    assert dates[selected]==29 and options[0]['instrument_token']==29
    assert contracts(rows,today,list(dates)[0])[2][0]['instrument_token']==7
    with pytest.raises(ValueError):
        contracts(rows,today,(today+timedelta(days=28)).isoformat())
    with pytest.raises(ValueError):
        contracts(rows+rows[4:5],today)


def test_signed_delta_and_gap(m):
    m['underlying']='NIFTY'
    m['chain']={s[4:]:dict(row,underlying='NIFTY',tradingsymbol=s[4:],
                     delta=-.13 if s.endswith('PE') else .13) for s,row in m['chain'].items()}
    policy={'risk':{'selection':'DELTA','gap':200}}
    pairs,_=configured(m,policy,'PE')
    assert [l['strike'] for l in pairs['PE'][0]['legs']]==[49300,49500]
    for row in m['chain'].values():
        row['delta']=None
    assert not configured(m,policy,'PE')[0]['PE']
    with pytest.raises(ValueError):
        validate({'delta_max':.09},PLUS)


def test_profile_namespaces(tmp_path):
    db=tmp_path/'test.db'
    assert Journal(db,'demo',PLUS).owner!=Journal(db,'demo',BANK).owner
    assert validate({},PLUS)['gap']==200
    with pytest.raises(ValueError):
        validate({'gap':600},PLUS)


def test_breadth_requires_dated_weights():
    source=dict(source='test',asof=NOW.date().isoformat(),
                constituents={str(i):dict(weight=2,sector='test') for i in range(50)})
    assert len(weights(source,NOW))==50
    assert not weights(dict(source,asof='2020-01-01'),NOW)
    source['constituents'].pop('1')
    assert not weights(source,NOW)


def test_daily_vix_and_contributions():
    from banknifty.nifty_plus import VIX, evidence
    from nifty_options_engine.market_session import get_nse_market_session
    source=dict(source='fixture',asof=NOW.date().isoformat(),
                constituents={str(i):dict(weight=2,sector='test') for i in range(50)})
    snapshot=dict(spot=25000,quality='LIVE',session=get_nse_market_session(NOW),
                  expiry=(NOW.date()+timedelta(days=7)).isoformat(),
                  breadth={str(i):1 if i<30 else -1 for i in range(50)})
    quote=dict(timestamp=NOW,last_price=16)
    evidence(snapshot,{VIX:quote},NOW,source)
    assert snapshot['daily']==pytest.approx(25000*.16/252**.5)
    assert snapshot['weights']['positive']==60
    assert snapshot['weights']['sectors']['test']==pytest.approx(.2)
    evidence(snapshot,{VIX:quote},NOW+timedelta(minutes=1),source)
    assert snapshot['daily'] is None



def test_nse_reference_matching_and_staleness():
    from banknifty.nse_reference import constituents
    text='Symbol,Industry,Series\n'+''.join(f'S{i},Industry,EQ\n' for i in range(50))
    data=dict(timestamp=NOW.strftime('%d-%b-%Y %H:%M:%S'),
              data=[dict(symbol=f'S{i}',ffmc=i+1) for i in range(50)])
    source=constituents(text,data,NOW)
    assert source['constituents']['S49']['weight']==pytest.approx(5000/1275)
    with pytest.raises(ValueError):
        constituents(text,data,NOW+timedelta(minutes=16))
    data['data'][0]['symbol']='OTHER'
    with pytest.raises(ValueError):
        constituents(text,data,NOW)


def test_calendar_extension_requires_complete_matching_segments(monkeypatch):
    from banknifty import nse_reference as ref
    cal=ref.calendar
    monkeypatch.setattr(cal,'_calendar_2027',None)
    day=NOW.replace(year=2027,month=1,day=26)
    assert cal.get_nse_market_session(day)['status']=='SESSION_UNKNOWN'
    rows=[dict(tradingDate=day.replace(month=i).strftime('%d-%b-%Y'),description='Test') for i in range(1,13)]
    with pytest.raises(ValueError):
        ref.holidays(dict(CM=rows,FO=rows[:-1]))
    dates=ref.holidays(dict(CM=rows,FO=rows))
    cal.install_2027(dates,cal.datetime.now(cal.IST).date(),ref.HOLIDAY_URL)
    assert cal.get_nse_market_session(day)['reason']=='NSE_HOLIDAY'
    assert cal.get_nse_market_session(day+timedelta(days=1))['regular_session_open']
    assert cal.get_nse_market_session(day.replace(year=2028))['status']=='SESSION_UNKNOWN'


def test_reference_refresh_independent_failure_and_retry(monkeypatch):
    from types import SimpleNamespace
    from banknifty import nse_reference as ref
    monkeypatch.setattr(ref,'_source',None)
    monkeypatch.setattr(ref,'_feeds',dict.fromkeys(('weights','holidays'),(None,None)))
    monkeypatch.setattr(ref,'_checked',{})
    monkeypatch.setattr(ref,'_next',{})
    monkeypatch.setattr(ref.calendar,'_calendar_2027',None)
    text='Symbol,Industry,Series\n'+''.join(f'S{i},Sector,EQ\n' for i in range(50))
    payload=dict(timestamp=NOW.strftime('%d-%b-%Y %H:%M:%S'),
                 data=[dict(symbol=f'S{i}',ffmc=5) for i in range(50)])
    yearly={}
    def read(url):
        if url==ref.MEMBERS:
            return SimpleNamespace(content=text.encode())
        data={ref.HOLIDAY_URL:{'FO':[]},ref.YEAR_URL:yearly,ref.INDEX:{'data':payload}}[url]
        return SimpleNamespace(json=lambda:data)
    monkeypatch.setattr(ref,'_read',read)
    ref._update('weights',NOW)
    ref._update('holidays',NOW)
    report=ref.status(NOW)
    assert report['weights']['valid'] and report['weights']['success']
    assert not report['holidays']['valid'] and report['holidays']['checked']
    assert report['holidays']['success'] is None
    rows=[dict(tradingDate=NOW.replace(year=2027,month=i,day=26).strftime('%d-%b-%Y'),description='Fixture') for i in range(1,13)]
    yearly.update(CM=rows,FO=rows)
    ref._update('holidays',ref.datetime.now(ref.calendar.IST))
    assert ref.status(NOW)['holidays']['url']==ref.YEAR_URL
    def primary_timeout(url):
        if url==ref.HOLIDAY_URL:
            raise TimeoutError()
        return read(url)
    monkeypatch.setattr(ref,'_read',primary_timeout)
    monkeypatch.setattr(ref.calendar,'_calendar_2027',None)
    ref._update('holidays',ref.datetime.now(ref.calendar.IST))
    assert ref.status(NOW)['holidays']['valid']
    monkeypatch.setattr(ref.calendar,'_calendar_2027',None)
    yearly['FO']=rows[:-1]
    ref._update('holidays',ref.datetime.now(ref.calendar.IST))
    assert not ref.status(NOW)['holidays']['valid']
    def timeout(url):
        raise TimeoutError()
    monkeypatch.setattr(ref,'_read',timeout)
    ref._update('weights',NOW)
    retry=ref.status(NOW)['weights']
    assert retry['success']==report['weights']['success'] and retry['error']=='TimeoutError'
    assert ref.current(NOW+timedelta(minutes=16)) is None


@pytest.mark.parametrize('regime,up,expected',[
    ('STRONG_BULL',35,'PE'),('STRONG_BEAR',15,'CE'),('SIDEWAYS',25,'BOTH'),
    ('STRONG_BULL',15,None),('STRONG_BEAR',35,None),('SIDEWAYS',35,None)])
def test_weighted_match(regime,up,expected):
    from banknifty.chart import highlight
    from banknifty.nifty_plus import evidence
    from nifty_options_engine.market_session import get_nse_market_session
    source=dict(source='fixture',asof=NOW.date().isoformat(),observed=NOW.isoformat(),
                constituents={str(i):dict(weight=2,sector='test') for i in range(50)})
    market=dict(underlying='NIFTY',quality='LIVE',regime=regime,asof=NOW.isoformat(),
                spot_time=NOW.isoformat(),session=get_nse_market_session(NOW),
                expiry=(NOW.date()+timedelta(days=7)).isoformat(),
                intelligence=dict(direction=regime,freshness='Live'),
                breadth={str(i):1 if i<up else -1 for i in range(50)})
    bias={'STRONG_BULL':'BULL','STRONG_BEAR':'BEAR','SIDEWAYS':'MIXED'}[regime]
    market['long_frames']={'Monthly':dict(asof='2026-11-30',bias=bias),'Weekly':dict(asof='2026-12-11',bias=bias)}
    book={'NSE:'+str(i):dict(timestamp=NOW) for i in range(50)}
    evidence(market,book,NOW,source)
    row=dict(rank=70,aligned=True,eligible=True,blocks=[],legs=[dict(asof=NOW.isoformat())])
    groups={s:[dict(row,id='blocked',rank=90,blocks=['Risk cap']),dict(row,id=s,strategy_type=s)]
            for s in ('PE','CE','BOTH')}
    assert highlight(market,groups,NOW)['id']==expected
    if expected:
        assert 'Monthly' in highlight(market,groups,NOW)['reason']
        assert not highlight(dict(market,long_frames={}),groups,NOW)['id']
        week=market['long_frames']['Weekly']
        week['asof']='2026-12-04'
        assert 'stale' in highlight(market,groups,NOW)['reason']
        week.update(asof='2026-12-11',bias='BEAR' if expected=='PE' else 'BULL')
        assert highlight(market,groups,NOW)['id'] is None
        week['bias']='MIXED'
        assert highlight(market,groups,NOW)['id']==expected
        week['bias']=bias
    assert len(market['weights']['drivers'])==5
    book['NSE:0']['timestamp']=NOW-timedelta(seconds=13)
    evidence(market,book,NOW,source)
    assert highlight(market,groups,NOW+timedelta(seconds=3))['id'] is None
    market['breadth']['0']=None
    evidence(market,book,NOW,source)
    assert highlight(market,groups,NOW)['id'] is None


def test_large_constituents_outweigh_stock_count():
    from banknifty.nifty_plus import evidence
    from nifty_options_engine.market_session import get_nse_market_session
    m=dict(quality='LIVE',session=get_nse_market_session(NOW),
           expiry=(NOW.date()+timedelta(days=7)).isoformat(),
           breadth={str(i):1 if i<10 else -1 for i in range(50)})
    source=dict(asof=NOW.date().isoformat(),observed=NOW.isoformat(),source='fixture',
                constituents={str(i):dict(weight=6 if i<10 else 1,sector='test') for i in range(50)})
    evidence(m,{},NOW,source)
    assert m['weights']['side']=='PE'
    assert m['weights']['net']==pytest.approx(.2)
    assert all(driver['impact']==pytest.approx(.06) for driver in m['weights']['drivers'])


def test_weekly_monthly_frames_ignore_partial_periods():
    from banknifty.nifty_plus import long_frames
    class Daily:
        def historical_data(self,token,start,end,interval):
            assert token==101 and interval=='day'
            rows=[]
            while start<=end:
                if start.weekday()<5:
                    price=30000-(NOW.date()-start.date()).days
                    rows.append(dict(date=start,open=price-1,high=price+2,low=price-2,close=price))
                start+=timedelta(days=1)
            return rows
    result=long_frames(Daily(),101,lambda:NOW,lambda k,f,t:f())
    for item in result.values():
        assert item['bias']=='BULL'
        assert item['values']['EMA200']>0
        assert item['values']['adx14']>0
    assert result['Weekly']['asof'].startswith('2026-12-11')
    assert result['Monthly']['asof'].startswith('2026-11-30')


def test_shared_january_expiry_counter(monkeypatch):
    from banknifty import condor, nse_reference as ref
    from banknifty.nifty_plus import evidence
    cal=ref.calendar
    now=NOW.replace(year=2026,month=12,day=22)
    expiry='2027-01-25'
    monkeypatch.setattr(cal,'_calendar_2027',None)
    def check(expected):
        market=dict(spot=25000,quality='LIVE',breadth={},expiry=expiry,
                    session=cal.get_nse_market_session(now))
        evidence(market,{},now,None)
        assert market['sessions']==condor.sessions(now.date(),expiry)==expected
    assert condor.sessions(now.date(),'2026-12-31')==6
    check(None)
    # Synthetic annual fixtures only. No January weekday assumptions in production.
    today=cal.datetime.now(cal.IST).date()
    rows=[dict(tradingDate=now.replace(year=2027,month=i,day=26).strftime('%d-%b-%Y'),
               description='Fixture') for i in range(1,13)]
    for day,expected in ((None,23),(4,22),(25,None)):
        if day:
            rows.append(dict(tradingDate=f'{day:02d}-Jan-2027',description='Fixture'))
        dates=ref.holidays(dict(CM=rows,FO=rows))
        cal.install_2027(dates,today,'fixture')
        check(expected)
    cal.install_2027(dates,today-timedelta(days=1),'fixture')
    check(None)


@pytest.mark.parametrize('net', [1037,1957,3384])
def test_net_capture_and_fixed_target(net):
    from banknifty.engine import target_amount
    cfg=dict(basis='PCT_MAX_NET',value=55)
    assert target_amount(cfg,net+540,None,540)==pytest.approx(.55*net)
    assert target_amount(dict(basis='INR_NET_PROFIT',value=5000),net+540,None,540)>net
    with pytest.raises(ValueError):
        target_amount(dict(cfg,value=101),net+540,None,540)


def test_plus_half_step_hedges_keep_bank_isolation():
    for width in (150,250):
        assert validate(dict(gap=width),PLUS)['gap']==width
        with pytest.raises(ValueError):
            validate(dict(gap=width),BANK)
