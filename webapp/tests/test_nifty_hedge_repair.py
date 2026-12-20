from datetime import datetime,timedelta
from types import SimpleNamespace

import pytest
from nifty_options_engine.hedge_repair import dispatch,RepairError,IST
from nifty_options_engine.ledger import NiftyStrategyRepository
from test_nifty3_execution import Broker


def fixture(tmp_path,side='PE'):
    path=tmp_path/'mock.db'
    NiftyStrategyRepository(path).ensure_schema()
    broker=Broker()
    s=SimpleNamespace(now=datetime(2026,12,18,10,tzinfo=IST),price=21.1,broker=broker,user='mock',allowed=True)
    sign=1 if side=='CE' else -1
    s.master=[dict(exchange='NFO',name='NIFTY',instrument_type=side,instrument_token=i+1,
                   tradingsymbol=f'NIFTY{k}{side}',expiry='2027-01-05',strike=k,lot_size=65,tick_size=.05)
              for i,k in enumerate((25000,25000+300*sign))]
    s.rows=[dict(exchange='NFO',tradingsymbol=m['tradingsymbol'],product='NRML',quantity=q,average_price=p)
            for q,p,m in zip((-195,130),(75,20),s.master)]
    s.symbol=s.rows[0]['tradingsymbol']
    kite=SimpleNamespace(profile=lambda:{'user_id':s.user},orders=broker.get_orders,positions=lambda:{'net':s.rows},
                         quote=lambda keys:{keys[0]:dict(timestamp=s.now.isoformat(),last_price=s.price,
                          depth={'sell':[dict(price=22,quantity=130)]}),keys[1]:dict(last_price=25000)})
    def call(action,**body):
        return dispatch(path,'A',action,body,kite,s.master,broker,s.allowed,lambda:s.now)
    s.call=call
    s.review=call('preview',symbol=s.symbol)
    s.send=lambda:call('submit',id=s.review['id'],ack=True)
    return s


@pytest.mark.parametrize('side',['PE','CE'])
def test_hedge(tmp_path,side):
    s=fixture(tmp_path,side)
    assert not s.review['blocked'] and s.review['html'].count('data-payoff=')==2
    with pytest.raises(RepairError,match='ten seconds'):
        s.send()
    s.now+=timedelta(seconds=10)
    with pytest.raises(RepairError,match='approval'):
        s.call('submit',id=s.review['id'],ack=False)
    s.price=21
    assert s.send()['order_id']=='1'
    assert s.send()['state']=='OPEN'
    order,=s.broker.orders
    assert (order['transaction_type'],order['quantity'],order['price'],order['tradingsymbol'])==('BUY',65,21,s.rows[1]['tradingsymbol'])
    s.broker.fill('1')
    s.rows[1]['quantity']+=65
    status=s.call('status',id=s.review['id'])
    assert status['state']=='COMPLETE' and status['filled']==65
    assert s.send()==status and len(s.broker.orders)==1


@pytest.mark.parametrize('issue',['price','covered','disabled','user','pending','expired'])
def test_block(tmp_path,issue):
    s=fixture(tmp_path)
    s.now+=timedelta(seconds=11)
    if issue=='price':s.price+=1
    if issue=='covered':s.rows[1]['quantity']=195
    if issue=='disabled':s.allowed=False
    if issue=='user':s.user='different'
    if issue=='pending':s.broker.orders.append(dict(status='OPEN',tradingsymbol=s.symbol))
    if issue=='expired':s.now+=timedelta(seconds=121)
    with pytest.raises(RepairError):
        s.send()
    assert not any(o.get('order_id') for o in s.broker.orders)


def test_timeout(tmp_path):
    s=fixture(tmp_path)
    s.now+=timedelta(seconds=11)
    calls=[]
    def timeout(order):
        calls.append(order)
        raise TimeoutError()
    s.broker.place_order=timeout
    assert s.send()['state']=='UNRESOLVED'
    assert s.send()['state']=='UNRESOLVED'
    assert s.call('preview',symbol=s.symbol)['pending']==s.review['id']
    assert len(calls)==1


@pytest.mark.parametrize('side,strike', [('PE',24800),('CE',25200)])
def test_change_strike_updates_payoff_and_order(tmp_path,side,strike):
    s=fixture(tmp_path,side)
    target=f'NIFTY{strike}{side}'
    s.master.append(dict(s.master[-1],instrument_token=3,tradingsymbol=target,strike=strike))
    s.now+=timedelta(seconds=11)
    s.price=30
    s.review=s.call('preview',symbol=s.symbol,target=target)
    assert s.review['target']==target and s.review['quantity']==65
    assert s.review['quantity']*s.review['price']==1950
    assert [c['distance'] for c in s.review['choices']]==[200,300]
    # Credit = 195*75 - 130*20 - 65*30. Worst spread width cost = 130*300 + 65*200.
    assert '10,075.00' in s.review['html'] and '41,925.00' in s.review['html']
    assert f'>{strike:,}</text>' in s.review['html']
    with pytest.raises(RepairError,match='ten seconds'):
        s.send()
    s.now+=timedelta(seconds=10)
    s.send()
    assert [(o['tradingsymbol'],o['price']) for o in s.broker.orders]==[(target,30)]


def test_reject_invalid_hedges_and_changed_listing(tmp_path):
    s=fixture(tmp_path)
    for i,fields in enumerate([dict(strike=25200),dict(expiry='2027-02-01'),
                                dict(instrument_type='CE'),dict(lot_size=50)]):
        target=f'INVALID{i}'
        s.master.append(dict(s.master[1],instrument_token=3+i,tradingsymbol=target,**fields))
        review=s.call('preview',symbol=s.symbol,target=target)
        assert review['blocked'] and 'id' not in review
        assert len(review['choices'])==1
    s.master[1]['strike']=24600
    preview=s.call('preview',symbol=s.symbol)
    assert preview['blocked'] and preview['choices'][0]['strike']==24600
    s.now+=timedelta(seconds=11)
    with pytest.raises(RepairError):
        s.send()
    assert not s.broker.orders
