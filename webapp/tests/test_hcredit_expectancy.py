"""Only frozen inputs and the isolated SDK fixture."""
from datetime import timedelta
import json
import pytest
from banknifty import hcredit_expectancy as ex
from banknifty.hcredit_backtest import metrics, replay, summarize, charge
from banknifty.hcredit import settings
from banknifty.journal import Journal
from test_bnf_hcredit import hc, m, NOW
from test_hcredit_dynamic import snapshot, NOW as REG_NOW
from test_hcredit_optimizer import prices

SCHEDULE=dict(brokerage=1,stt=.001,exchange=.001,sebi=.0001,gst=.18,stamp=.0001,additional=1,
              through='2026-12-31',**{'from':'2024-01-01'})


def entries(n):
    rows=[]
    for i in range(n):
        at=NOW-timedelta(days=(n-i)*6)
        rows.append(dict(start=at,end=at+timedelta(hours=1),budget=7000,margin=100000,lots=1,
                         days=1,session=i,entry_session=i,net=-100 if i%4==0 else 200,
                         regime='SIDEWAYS_LOW_VOLATILITY'))
    return rows


def test_stats_flat_trades_and_purge():
    rows=entries(180)
    rows[2]['net']=0
    a=metrics(rows[:3])
    assert a['flat']==1 and a['formula']==pytest.approx(100/3)==a['expectancy']
    assert a['per_lakh']==a['expectancy'] and a['reward_risk']==2
    rows[143]['session']=145
    rows[143]['end']=rows[145]['end']
    h=summarize(rows,179)
    assert h['training']['count']==143 and h['out_of_sample']['count']==36
    assert h['training']['ci'] and len(h['walks'])==2
    assert not ex.history_checks(h,rows[0]['regime'],ex.options({}))[1]
    for row in rows[144:]:
        row['net']=-80
    changed=summarize(rows,179)
    assert changed['training']==h['training']
    assert ex.history_checks(changed,rows[0]['regime'],ex.options({}))[1]
    assert ex.history_checks(h,'MILD_BULLISH',ex.options({}))[0]['regime_expectancy'] is None


def chain(now):
    result={}
    for kind,sign in [('PE',-1),('CE',1)]:
        for offset,delta,bid in [(300,.25,315),(900,.05,15),(400,.15,330),(1000,.03,20),(200,.40,345),(800,.06,30)]:
            strike=50000+sign*offset
            symbol=f'BANKNIFTY27JAN{strike}{kind}'
            result[symbol]=dict(tradingsymbol=symbol,strike=strike,expiry='2027-01-25',
                lot_size=30,instrument_type=kind,delta=sign*delta,asof=now.isoformat(),
                bid=bid,ask=bid+.1,bid_qty=300,ask_qty=300)
    return result


def test_delta_bands_missing_quotes_and_lots():
    data=chain(NOW)
    for sid in ex.BANDS:
        r=ex.select(data,'2027-01-25',50000,NOW,ex.options(dict(lots=10)),sid,5)
        assert len(r['symbols'])==(4 if sid.endswith('_IC') else 2)
        for x,y in zip(r['strikes'][::2],r['strikes'][1::2]):
            assert x['side']=='BUY' and abs(x['strike']-y['strike'])==600
    for field,value in [('bid_qty',1),('asof',(NOW-timedelta(seconds=6)).isoformat()),('expiry','2026-12-01')]:
        data=chain(NOW)
        data['BANKNIFTY27JAN49700PE'][field]=value
        with pytest.raises(ValueError):
            ex.select(data,'2027-01-25',50000,NOW,ex.options({}),ex.BALANCED,5)


def test_signed_greeks_and_scenarios():
    legs=[dict(strike=k,quantity=30,transaction_type=side,option_type='PE',iv=20,delta=d,
               gamma=.02,theta_per_day=d,vega_per_pp=d) for k,side,d in [(49100,'BUY',-.05),(49700,'SELL',-.2)]]
    c=dict(legs=legs,hcredit={'width':600},profit=7000,margin=70000,costs=150,conservative={'net':7000})
    result=ex.diagnostics(c,dict(spot=50000,dte=25,forward={'price':50050}))
    assert result['basket_greeks']['delta']==pytest.approx(4.5)
    assert result['basket_greeks']['gamma']==0
    assert len(result['risk_scenarios'])==47
    assert result['curves'][0][1]==-11000 and result['curves'][-1][1]==7000


def test_replay_fee_schedule_and_intraday_cutoff():
    start=NOW
    end=start.replace(hour=14,minute=40)
    assert charge([SCHEDULE],start.date(),1000,2000,2)==round(5.3*1.18+2+.1+2,2)
    with pytest.raises(ValueError):
        charge([SCHEDULE,SCHEDULE],start.date(),1000,2000,2)
    p=ex.options(dict(entry='11:00',max_dte=45))
    data=chain(start)
    r=ex.select(data,'2027-01-25',50000,start,p,ex.PUT,5)
    obs=dict(asof=end.isoformat(),quotes={},margin=42000)
    for s in r['symbols']:
        px=data[s]['bid']
        obs['quotes'][s]=dict(timestamp=end.isoformat(),last_price=px,
            depth=dict(buy=[dict(price=px,quantity=30)],sell=[dict(price=px+.1,quantity=30)]))
    sample=dict(decision=start.isoformat(),strategy=ex.PUT,holding='INTRADAY',lots=1,spot=50000,
                expiry='2027-01-25',regime='MILD_BULLISH',chain=data,symbols=r['symbols'],observations=[obs],
                spot_asof=start.isoformat(),regime_asof=start.isoformat(),margin_asof=start.isoformat(),
                margin=40000,funds=200000,calendar_verified=True,chain_complete=True)
    def trade():
        return replay(sample,p,settings({}),[SCHEDULE],{start.date():0},end,5)
    t=trade()
    assert t['exit_reason']=='TIME_EXIT' and t['margin']==42000 and t['net']==pytest.approx(-6-t['fees'])
    sample['holding']='POSITIONAL'
    with pytest.raises(ValueError,match='Missing completed exit'):
        trade()
    sample['regime_asof']=end.isoformat()
    with pytest.raises(ValueError,match='Invalid entry'):
        trade()


@pytest.mark.parametrize('direction,expected',[(1,'STRONG_BULLISH_TREND'),(0,'SIDEWAYS_LOW_VOLATILITY'),(-1,'STRONG_BEARISH_TREND')])
def test_regime(direction,expected):
    m,info,params=snapshot(direction)
    assert ex.regime(m,info,params,REG_NOW)[2]==expected
    assert ex.regime(m,info,dict(params,event='MAJOR'),REG_NOW)[2]=='HIGH_EVENT_RISK'


def test_no_trade_scan(hc):
    call,kite,_=hc
    report=call('scan',mode='PAPER',settings={},expectancy={},dynamic={})['expectancy']
    assert len(report['strategy_candidates'])==5 and report['decision']=='NO_TRADE'
    assert report['preferred_strategy'] is None and not report['execution_enabled'] and not kite.sent
    assert all(r['rejection_reasons'] for r in report['strategy_candidates'])
    json.dumps(report,allow_nan=False)


def test_rank_and_review_paper(hc,tmp_path,monkeypatch):
    from banknifty import hcredit_dynamic, hcredit_backtest, market
    call,kite,_=hc
    prices(kite)
    source=market.analytics
    def greeks(*a):
        result=source(*a)
        return dict(result,forward_delta=(-1 if a[-1]=='PE' else 1)*(.25 if a[1] in (49700,50300) else .06))
    monkeypatch.setattr(market,'analytics',greeks)
    monkeypatch.setattr(ex,'classify',lambda *a:dict(regime='RANGE_BOUND',action='EVALUATE',change=0,
        rv=10,iv=20,confidence='Moderate',reasons=[],expected=200,gap90=50,gap95=100))
    monkeypatch.setattr(hcredit_dynamic,'stress_path',lambda *a:[dict(gap90=0,gap95=0)])
    history=summarize(entries(180),179)
    monkeypatch.setattr(hcredit_backtest,'archive',lambda *a:dict(groups={ex.BALANCED:history},status='REPLAYED'))
    def req(action,**kw):
        return call(action,mode='PAPER',settings={},**kw)
    options=dict(event='CLEAR')
    cfg=dict(entry='11:00',max_dte=45)
    d=req('scan',dynamic=options,expectancy=cfg)['expectancy']
    assert d['preferred_strategy']==ex.BALANCED,d['rejection_reasons'][ex.BALANCED]
    c=d['strategy_candidates'][1]
    assert not kite.sent and c['max_profit']>0 and c['margin']>0
    sel=dict(expectancy=cfg,options=options,day=d['day'],regime=d['market_regime'],strategy=c['id'],
             symbols=c['symbols'],lots=1,gap={})
    kwargs=dict(selection=sel,symbols=c['symbols'],expiry=c['expiry'])
    with pytest.raises(ValueError,match='PAPER'):
        call('review',mode='LIVE',settings={},**kwargs)
    key=req('review',**kwargs)['review']
    repo=Journal(tmp_path/'isolated.db','demo')
    req('countdown',id=key,ack=True)
    earlier=(NOW-timedelta(seconds=11)).isoformat()
    repo.save(dict(repo.get(repo.owner,key),reviewed_at=earlier,countdown=earlier))
    assert req('enter',id=key,ack=True,serial_ack=True)['state']=='OPEN'
    assert req('monitor')['active'][0]['covered']
    req('close',id=key,ack=True,expiry=c['expiry'])
    assert repo.get(repo.owner,key)['state']=='CLOSED' and not kite.sent


def test_comparison_browser(hc,monkeypatch,tmp_path):
    from pathlib import Path
    import os, subprocess, shutil
    from banknifty import hcredit_dynamic, hcredit_backtest, market, hcredit
    node=shutil.which('node')
    modules=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
    if modules.exists():
        monkeypatch.setenv('NODE_PATH',str(modules))
    if not node or subprocess.run([node,'-e',"require.resolve('playwright')"],capture_output=True).returncode:
        pytest.skip('Playwright needed')
    call,kite,_=hc
    prices(kite)
    normal=call('scan',mode='PAPER',settings={})
    synthetic=chain(NOW)
    master=kite.master
    for i,(s,l) in enumerate(synthetic.items()):
        if not any(item['tradingsymbol']==s for item in master):
            master.insert(0,dict(master[0],**l,instrument_token=8000+i))
    for leg in master:
        distance=abs(leg['strike']-50000)
        if distance in (200,300,400,800,900,1000):
            leg['bid']={200:390,300:340,400:315,800:160,900:130,1000:110}[distance]
    def greeks(f,k,t,r,bid,ask,kind):
        delta=synthetic.get(f'BANKNIFTY27JAN{int(k)}{kind}',{}).get('delta',.05)
        return dict(iv_pct=16,forward_delta=delta,gamma=.001,theta_per_day=-abs(delta)*20,vega_per_pp=abs(delta)*30)
    monkeypatch.setattr(market,'analytics',greeks)
    monkeypatch.setattr(ex,'classify',lambda *a:dict(regime='RANGE_BOUND',action='EVALUATE',change=-.2,
        rv=10,iv=20,confidence='Moderate',reasons=[],expected=200,gap90=50,gap95=100))
    monkeypatch.setattr(hcredit_dynamic,'stress_path',lambda *a:[dict(gap90=0,gap95=0)])
    groups={}
    import random
    rng=random.Random(37)
    for j,sid in enumerate(ex.BANDS):
        rows=entries(240)
        for i,row in enumerate(rows):
            row['net']=rng.randint(300,2600) if rng.random()<[.59,.78,.6,.48,.54][j] else -rng.randint(300,2100)
            row['margin']=80000+4000*j
        groups[sid]=summarize(rows,239)
    monkeypatch.setattr(hcredit_backtest,'archive',lambda *a:dict(groups=groups,status='REPLAYED'))
    d=call('scan',mode='PAPER',settings={},dynamic={'event':'CLEAR'},expectancy={'entry':'11:00','max_dte':45})['expectancy']
    assert d['preferred_strategy'],d['rejection_reasons']
    fixture=tmp_path/'synthetic.json'
    fixture.write_text(json.dumps(dict(report=d,scan=normal,html=hcredit.render([], 'Demo',None).decode()),
                                  default=str,allow_nan=False),encoding='utf8')
    subprocess.run([node,str(Path(__file__).with_suffix('').with_name('test_hcredit_expectancy_ui.cjs')),str(fixture)],
                   check=True,timeout=75)
    if os.getenv('HC_EX_CAPTURE'):
        example=dict(source='Synthetic PAPER fixture. No current market data.',**d)
        (Path(os.environ['HC_EX_CAPTURE'])/'comparison.json').write_text(json.dumps(example,allow_nan=False,default=str),encoding='utf8')
    assert not kite.sent

