from math import floor, ceil
import pytest
from banknifty.engine import evaluate, margin_check
from banknifty.journal import Journal
from banknifty.strategy import configured, validate, preferences
from test_banknifty import m, Kite


def contracts(m,otm=5,gap=600,lot=15):
    m.update(spot=64021,chain={},live_entry=True,funds=200000)
    for kind,sign,rounding in [('PE',-1,floor),('CE',1,ceil)]:
        short=rounding(m['spot']*(1+sign*otm/100)/100)*100
        for strike,bid in [(short,150),(short+sign*gap,49),(short-sign*100,200)]:
            name=f'fixture{strike}{kind}'
            m['chain'][name]=dict(tradingsymbol=name,instrument_type=kind,strike=strike,
                expiry=m['expiry'],instrument_token=len(m['chain'])+1,tick_size=.05,lot_size=lot,
                bid=bid,ask=bid+1,age=0,iv=15,ask_qty=90,bid_qty=90)
    return m


@pytest.mark.parametrize('otm',range(3,9))
@pytest.mark.parametrize('gap',range(500,901,100))
def test_outward_and_gap(m,otm,gap):
    data=contracts(m,otm,gap)
    result,notes=configured(data,dict(risk=dict(otm=otm,gap=gap)),'BOTH')
    assert not notes
    c=result['BOTH'][0]
    assert [l['quantity'] for l in c['legs']]==[15]*4
    for k,w in c['budget']['sides'].items():
        assert w['otm']>=otm
        assert w['hedge']-w['short']==gap*(1 if k=='CE' else -1)
        assert w['requested']==15000 and w['limit']==10000
        assert w['loss']==(gap-100)*15+253
    assert c['budget']['requested']['basket']==25000
    assert c['loss']==gap*15-3000+506
    assert c['profit']==2494 and not c['budget']['feasible_7000']
    assert sum(s['net'] for s in c['budget']['sides'].values())==c['profit']


@pytest.mark.parametrize('key',['pe','ce','basket','per_lot'])
def test_lower_limits_preserve_selection(m,key):
    data=contracts(m)
    c=configured(data,{},'BOTH')[0]['BOTH'][0]
    assert margin_check(Kite(),data,c)['eligible']
    rejected=evaluate(data,c['symbols'],dict(risk={key:6000,'exit_debit':25}))
    assert rejected['symbols']==c['symbols']
    assert rejected['budget']['early_profit']==2494-375
    assert not margin_check(Kite(),data,rejected)['eligible']
    if key in ('pe','ce'):
        assert rejected['budget']['sides'][key.upper()]['excess']==1753
        assert len(rejected['budget']['blocks'])==1


def test_missing_gap_no_substitution(m):
    data=contracts(m,gap=700)
    groups,notes=configured(data,{},'BOTH')
    assert not groups['BOTH'] and 'alternatives' in notes[0]
    groups,_=configured(data,{'risk':{'gap':700}},'BOTH',True)
    assert all(groups.values())
    c=groups['BOTH'][0]
    data['chain'][c['symbols'][0]]['lot_size']=30
    with pytest.raises(ValueError,match='Lots differ'):
        evaluate(data,c['symbols'],{})


def test_strict_risk_and_negative_wing(m):
    data=contracts(m,lot=30)
    c=configured(data,dict(risk=dict(per_lot=50000,pe=50000,ce=50000)),'BOTH')[0]['BOTH'][0]
    assert c['budget']['sides']['PE']['limit']==10000 and c['budget']['blocks']
    data['remaining']=5000
    assert evaluate(data,c['symbols'],{})['budget']['basket_limit']==5000
    data['chain'][c['symbols'][0]]['ask']=149
    with pytest.raises(ValueError,match='allocated costs'):
        evaluate(data,c['symbols'],{})


@pytest.mark.parametrize('bad',[dict(otm=2),dict(gap=550),dict(basket=0),dict(pe=-1),
                                dict(ce=float('nan')),dict(per_lot=True),dict(exit_debit=-1)])
def test_invalid_settings(bad):
    with pytest.raises(ValueError):
        validate(bad)


@pytest.mark.parametrize('basis',['INR_NET_PROFIT','INR_PER_LOT'])
def test_persist_and_isolate(tmp_path,basis):
    path=tmp_path/'prefs.db'
    settings=dict(revision=0,lots=2,side='PE',basis=basis,value=7000,
                  expiry='2027-01-25',risk=dict(ce=12000))
    saved=preferences(Journal(path,'demo'),settings)
    assert saved==preferences(Journal(path,'demo'))
    assert saved['settings']['risk']['ce']==12000
    assert preferences(Journal(path,'other'))['revision']==0
    with pytest.raises(ValueError,match='changed'):
        preferences(Journal(path,'demo'),settings)
    assert not Journal(path,'demo').records()


def test_configured_scan_and_reprice(tmp_path,m,monkeypatch):
    from test_banknifty import Feed, SPOT, dispatch, income_v2_config, NOW

    class ProfileFeed(Feed):
        def quote(self,keys):
            result=super().quote(keys)
            if SPOT in keys:
                result[SPOT]['last_price']=64021
            return result

    kite=ProfileFeed(contracts(m))
    def request(action,**body):
        return dispatch(tmp_path/'demo.db','demo',action,body,kite,kite.master,
                        income_v2_config({}),lambda key,fetch,ttl:fetch(),lambda:NOW)

    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    condor=dict(positional=True,holding='POSITIONAL',basis='INR_NET_PROFIT',value=7000,
                risk=dict(optimizer='BALANCED'))
    result=request('scan',find=True,side='BOTH',policy=condor)
    c=result['ranked']['BOTH'][0]
    assert set(c['profiles'])=={'BALANCED','CONSERVATIVE','HIGHER_CREDIT'}
    assert not c['eligible'] and result['best'] is None
    assert c['condor']['sessions']==24 and len(c['legs'])==4
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:20)
    condor['value']=500
    blocked=request('review',symbols=c['symbols'],policy=condor)
    assert not blocked['review'] and any('20 trading' in msg for msg in blocked['selected']['blocks'])
    cfg=dict(configured=True,risk=dict(otm=5,gap=600))
    scan=request('scan',find=True,side='BOTH',policy=cfg)
    assert all(scan['ranked'][key] for key in ('PE','CE','BOTH'))
    preview=request('preview',derive=True,side='BOTH',policy=cfg,check_lots=True)['selected']
    assert preview['symbols']==scan['ranked']['BOTH'][0]['symbols']
    cfg['risk']['pe']=5000
    revised=request('preview',symbols=preview['symbols'],policy=cfg)['selected']
    assert revised['symbols']==preview['symbols']
    assert revised['budget']['sides']['PE']['excess']>0 and not revised['eligible']


    cfg.update(basis='INR_PER_LOT',value=500,lots=2,risk={'pe':20000,'ce':20000})
    result=request('scan',find=True,spreads_only=True,side='CE',policy=cfg)
    assert not result['ranked']['BOTH']
    for side in ('PE','CE'):
        c=result['ranked'][side][0]
        assert c['target']==1000
        assert c['budget']['exit_ceiling']==pytest.approx((c['profit']-1000)/30)
    cfg['value']=10000
    result=request('scan',find=True,spreads_only=True,side='PE',policy=cfg)
    assert not result['best']
    for side in ('PE','CE'):
        c=result['ranked'][side][0]
        assert any('TARGET NOT FEASIBLE' in reason for reason in c['blocks'])


@pytest.mark.parametrize('side,regime',[('PE','STRONG_BULL'),('CE','STRONG_BEAR')])
def test_per_lot_eligible(m,side,regime):
    data=contracts(m)
    data['regime']=regime
    policy=dict(basis='INR_PER_LOT',value=500,configured=True)
    groups,_=configured(data,policy,'BOTH',search=True,spreads_only=True)
    assert not groups['BOTH']
    c=margin_check(Kite(),data,groups[side][0])
    assert c['eligible'],c['blocks']
    assert c['target']==500
    assert c['budget']['exit_ceiling']==pytest.approx((c['profit']-500)/15)
    assert not margin_check(Kite(),data,evaluate(data,c['symbols'],dict(policy,value=10000)))['eligible']



def test_per_lot_research_prioritizes_attainable_target(m):
    from banknifty.engine import ranking_key
    data=contracts(m)
    data.update(research=True,regime='STRONG_BULL')
    for row in data['chain'].values():
        row.update(source='Last depth',mark=row['bid'])
    groups,_=configured(data,dict(basis='INR_PER_LOT',value=500),'PE',search=True)
    candidate=groups['PE'][0]
    blocked=evaluate(data,candidate['symbols'],dict(basis='INR_PER_LOT',value=1500))
    blocked['rank']=candidate['rank']+10
    assert ranking_key(data,candidate)<ranking_key(data,blocked)
    assert not candidate['order_payloads']



@pytest.mark.parametrize('days,blocked',[(None,True),(20,True),(21,False)])
def test_positional_horizon(m,days,blocked):
    from banknifty.condor import score
    data=contracts(m)
    data.update(condor_sessions=days,condor_history=dict(windows=[(1,2),(8,4)],up=4,down=4,
        percentile=80,joint=60,asof='2026-12-18',start='2024-12-18',end='2026-12-17',horizon=20))
    for leg in data['chain'].values():
        leg.update(delta=-.15 if leg['instrument_type']=='PE' else .15,gamma=.001,theta_per_day=-2,vega_per_pp=3)
    policy=dict(positional=True,configured=True,basis='INR_NET_PROFIT',value=2000,risk=dict(optimizer='BALANCED'))
    c=configured(data,policy,'BOTH',search=True)[0]['BOTH'][0]
    assert len(c['legs'])==4 and c['condor']['history']['touch']==50
    assert c['condor']['greeks']['theta_per_day']==0
    assert score(c,'BALANCED')>score(c,'HIGHER_CREDIT')
    assert any('session' in b or 'calendar' in b for b in c['blocks'])==blocked
    policy.update(lots=4,value=70000)
    c=configured(data,policy,'BOTH',search=True)[0]['BOTH'][0]
    assert all(l['quantity']==60 for l in c['legs'])
    assert any('TARGET NOT FEASIBLE' in b for b in c['blocks'])
    assert len(c['budget']['blocks'])>=2


@pytest.mark.parametrize('deny_top,expected_width', [(False,300),(True,200)])
def test_balanced_auto_margin_fallback(tmp_path,m,monkeypatch,deny_top,expected_width):
    from test_banknifty import Feed, dispatch, income_v2_config, NOW
    monkeypatch.setattr('banknifty.market.classify',lambda *_:'SIDEWAYS')
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    template=next(iter(m['chain'].values()))
    m['chain']={}
    for kind,short,sign in [('PE',48000,-1),('CE',52000,1)]:
        for i,bid in enumerate([150,124,99,79,69,64,59,54,49,44]):
            strike=short+sign*100*i
            symbol=f'BANKNIFTY27JAN{strike}{kind}'
            m['chain'][symbol]=dict(template,tradingsymbol=symbol,strike=strike,
                instrument_type=kind,bid=bid,instrument_token=1000+len(m['chain']))

    class MarginFeed(Feed):
        def basket_order_margins(self,payload):
            if deny_top and any(l['transaction_type']=='BUY' and l['price']<100 for l in payload):
                return dict(initial=dict(total=900000),final=dict(total=900000))
            return super().basket_order_margins(payload)

    kite=MarginFeed(m)
    policy=dict(positional=True,holding='POSITIONAL',basis='INR_NET_PROFIT',value=500,
                risk=dict(optimizer='BALANCED',otm=4))
    def request(action,**extra):
        return dispatch(tmp_path/'auto.db','demo',action,dict(policy=policy,**extra),kite,
                        kite.master,income_v2_config({}),lambda k,f,t:f(),lambda:NOW)
    result=request('scan',find=True,side='BOTH')
    c=result['ranked']['BOTH'][0]
    assert c['eligible'] and c['id']==result['best'],c['blocks']
    assert {w['width'] for w in c['budget']['sides'].values()}=={expected_width}
    assert c['profit']==pytest.approx((70 if expected_width==300 else 50)*60-512)
    assert max(c['stage_loss'],c['loss'])<=10000
    assert request('review',symbols=c['symbols'],expiry=c['expiry'])['review']
    policy['risk']['width_mode']='FIXED'
    assert not request('review',symbols=c['symbols'],expiry=c['expiry'])['review']
    policy['risk'].update(width_mode='AUTO',per_lot=1000)
    assert request('scan',find=True,side='BOTH')['best'] is None


def test_comparison_checks_next_condor_when_first_margin_exceeds_balance(tmp_path,m,monkeypatch):
    from test_banknifty import Feed, dispatch, income_v2_config, NOW
    monkeypatch.setattr('banknifty.market.classify',lambda *_:'SIDEWAYS')
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    template=next(iter(m['chain'].values()))
    m['chain']={}
    for kind,short,sign in [('PE',48000,-1),('CE',52000,1)]:
        for i,bid in enumerate([150,124,99,79]):
            strike=short+sign*100*i
            symbol=f'BANKNIFTY27JAN{strike}{kind}'
            m['chain'][symbol]=dict(template,tradingsymbol=symbol,strike=strike,
                instrument_type=kind,bid=bid,instrument_token=1000+len(m['chain']))
    class MarginFeed(Feed):
        denied=None
        def basket_order_margins(self,payload):
            names=frozenset(l['tradingsymbol'] for l in payload)
            if len(names)==4 and self.denied is None:
                self.denied=names
            if self.denied==names:
                return dict(initial=dict(total=900000),final=dict(total=900000))
            return super().basket_order_margins(payload)
    kite=MarginFeed(m)
    policy=dict(holding='POSITIONAL',basis='INR_NET_PROFIT',value=500,risk=dict(gap=200,otm=4))
    result=dispatch(tmp_path/'compare.db','demo','scan',dict(find=True,side='BOTH',policy=policy),
                    kite,kite.master,income_v2_config({}),lambda k,f,t:f(),lambda:NOW)
    best,denied=result['ranked']['BOTH']
    assert best['eligible'] and result['best']==best['id'] and best['margin']==80000
    assert not denied['eligible'] and set(denied['symbols'])==kite.denied
    assert best['entry_sessions']==24 and best['expiry']==denied['expiry']


@pytest.mark.parametrize('pending,regime',[(True,'SIDEWAYS'),(False,'STRONG_BULL'),(False,'SIDEWAYS')])
def test_live_width_search_keeps_scanning_after_overpriced_hedges(m,pending,regime):
    from banknifty.condor import premium_finalists
    data=contracts(m,lot=30,gap=300)
    data.update(condor_sessions=24,regime=regime)
    if pending:
        data.update(blocks=['Outstanding index order needs reconciliation'],remaining=None)
    template=next(iter(data['chain'].values()))
    wings={'PE':[],'CE':[]}
    for kind,sign in [('PE',-1),('CE',1)]:
        for distance,buy,sell in [(3500,180,250),(4000,45,100)]:
            pair=[]
            for strike,px in [(64000+sign*(distance+300),buy),(64000+sign*distance,sell)]:
                symbol=f'BANKNIFTY27JAN{strike}{kind}'
                pair.append(symbol)
                data['chain'][symbol]=dict(template,tradingsymbol=symbol,strike=strike,
                    instrument_type=kind,instrument_token=len(data['chain'])+1,
                    bid=px if len(pair)==2 else px-1,ask=px if len(pair)==1 else px+1)
            wings[kind].append(pair)
    policy=dict(positional=True,configured=True,basis='INR_NET_PROFIT',value=2500,
                risk=dict(optimizer='BALANCED'))
    c=next(premium_finalists(data,wings,policy,[]))
    assert c['stage_loss']<=10000 and c['profit']>=2500
    assert c['symbols']==wings['PE'][1]+wings['CE'][1]
    if pending:
        assert c['stage_cap']==0 and data['blocks'][0] in c['blocks']
    elif regime!='SIDEWAYS':
        assert any('Trend conflict' in b for b in c['blocks'])
    else:
        assert not c['blocks']


def test_auto_width_extremes_and_locked_wing(m):
    data=contracts(m,lot=10,gap=900)
    data['condor_sessions']=24
    for leg in list(data['chain'].values()):
        if leg['bid']!=150:
            continue
        direction=1 if leg['instrument_type']=='CE' else -1
        symbol=leg['tradingsymbol']+'hedge'
        data['chain'][symbol]=dict(leg,tradingsymbol=symbol,instrument_token=len(data['chain'])+1,
                                   strike=leg['strike']+100*direction,bid=115,ask=116)
    policy=dict(positional=True,configured=True,basis='INR_NET_PROFIT',value=100,
                risk=dict(optimizer='BALANCED',pe_gap=100))
    c=configured(data,policy,'BOTH',search=True)[0]['BOTH'][0]
    assert not c['blocks']
    assert {k:w['width'] for k,w in c['budget']['sides'].items()}=={'PE':100,'CE':900}
    assert c['profit']==pytest.approx((34+100)*10-504)
    held=next(l['tradingsymbol'] for l in c['legs'] if l['instrument_type']=='CE' and l['transaction_type']=='BUY')
    data.update(separate_positions=True,positions=[dict(symbol=held)])
    alternative=configured(data,policy,'BOTH',search=True)[0]['BOTH'][0]
    assert held not in alternative['symbols']
    assert alternative['budget']['sides']['CE']['width']==100


def test_condor_session_count():
    from datetime import date
    from banknifty.condor import sessions
    assert sessions(date(2026,12,18),'2026-12-28')==5
    assert sessions(date(2026,12,18),'2026-12-26') is None


def test_premium_comparison_does_not_authorize_basket_d(m):
    from banknifty.condor import premium_comparisons
    data=contracts(m,otm=3,gap=500,lot=30)
    data.update(condor_sessions=None,spot=62284.95,chain={})
    for i,(kind,strike,bid) in enumerate([('PE',59900,296.60),('PE',60400,375.20),
                                          ('CE',64700,440.25),('CE',64200,593.70)]):
        symbol=f'fixture{strike}{kind}'
        data['chain'][symbol]=dict(tradingsymbol=symbol,instrument_type=kind,strike=strike,
            expiry=m['expiry'],instrument_token=i+1,tick_size=.05,lot_size=30,bid=bid,ask=bid+1,
            age=0,iv=15,ask_qty=90,bid_qty=90)
    policy=dict(positional=True,configured=True,holding='POSITIONAL',basis='INR_NET_PROFIT',
                value=5000,risk=validate(dict(optimizer='BALANCED',otm=5)))
    row,=premium_comparisons(data,policy)
    assert row['profit']==pytest.approx(6389.5)
    assert row['loss']==pytest.approx(8610.5)
    assert row['stage_loss']==pytest.approx(26421.5)
    assert not {'eligible','order_payloads','review'} & row.keys()
    assert policy['risk']['otm']==5
    for reason in ('OTM below','Intermediate','calendar','RISK LIMIT'):
        assert any(reason in block for block in row['blocks'])
    assert not premium_comparisons(data,dict(policy,value=6400))
    assert not premium_comparisons(data,dict(policy,risk=dict(policy['risk'],per_lot=8500)))
    data['chain'][row['symbols'][0]]['age']=20
    assert not premium_comparisons(data,policy)


@pytest.mark.parametrize('quotes',[(301.95,364.80,362.25,501.05),(205,335,115,245),(110.90,177.40,140.35,258)])
def test_sequence_matches_independent_expiry_payoffs(quotes):
    from itertools import permutations
    from banknifty.sequence import optimize
    strikes=[60000,60400,65000,64500]
    legs=[dict(strike=k,price=quotes[i],quantity=30,tradingsymbol=str(k),
               transaction_type='BUY' if i%2==0 else 'SELL',
               option_type='PE' if i<2 else 'CE',expiry='2027-01-25')
          for i,k in enumerate(strikes)]
    def loss(order):
        def payoff(spot):
            return sum(30*(1 if i%2==0 else -1)*(max(0,(spot-strikes[i])*(1 if i>=2 else -1))-quotes[i])
                       for i in order)-512
        return -min(payoff(spot) for spot in [0,*strikes,100000])
    peaks=[]
    for order in permutations(range(4)):
        if order.index(0)<order.index(1) and order.index(2)<order.index(3):
            peaks.append(max(loss(order[:n]) for n in range(1,5)))
    result=optimize(legs,512)
    assert len(peaks)==6 and result['peak']==pytest.approx(min(peaks))
    chosen=[strikes.index(int(s)) for s in result['symbols']]
    assert chosen.index(0)<chosen.index(1) and chosen.index(2)<chosen.index(3)
    assert result['losses']==pytest.approx([loss(chosen[:n]) for n in range(1,5)])
