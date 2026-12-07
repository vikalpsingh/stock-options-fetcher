from copy import deepcopy
from datetime import datetime,timedelta,timezone
import pytest
from nifty_options_engine.manual_position_close import dispatch
NOW=datetime(2026,12,4,10,tzinfo=timezone(timedelta(hours=5,minutes=30)))

class Kite:
    def __init__(self):
        self.pos=[dict(exchange='NFO',tradingsymbol=s,product='NRML',quantity=q) for s,q in [('SHORT',-130),('LONG',195)]]
        self.book=[];self.fills={}
    def profile(self):return {'user_id':'mock'}
    def positions(self):return {'net':deepcopy(self.pos)}
    def orders(self):return deepcopy(self.book)
    def quote(self,keys):return {k:dict(last_price=10,timestamp=NOW+timedelta(seconds=11),depth={'buy':[dict(price=10,quantity=1000)],'sell':[dict(price=11,quantity=1000)]}) for k in keys}
    def order_trades(self,oid):return self.fills.get(oid,[])
    def place_order(self,**p):
        oid=str(len(self.book)+1);self.book.append(dict(p,order_id=oid,status='OPEN',filled_quantity=0));return oid
    def fill(self,oid,q=None):
        o=next(x for x in self.book if x['order_id']==oid);q=q or o['quantity'];o.update(status='COMPLETE' if q==o['quantity'] else 'OPEN',filled_quantity=q)
        self.fills[oid]=[dict(order_id=oid,trade_id=oid,tradingsymbol=o['tradingsymbol'],transaction_type=o['transaction_type'],quantity=q)]
        p=next(p for p in self.pos if p['tradingsymbol']==o['tradingsymbol']);p['quantity']=(-130+q) if o['transaction_type']=='BUY' else 195-q

@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setattr('nifty_options_engine.manual_position_close.cmp_limit',lambda q,s,n,t,now:11 if s=='BUY' else 10)
    monkeypatch.setattr('nifty_options_engine.market_session.get_nse_market_session',lambda now:{'regular_session_open':True})
    master=[dict(tradingsymbol=s,name='NIFTY',instrument_type='CE',expiry='2026-12-29',tick_size=.05,lot_size=65) for s in ['SHORT','LONG']]
    kite=Kite()
    def call(action,body,at=NOW):return dispatch(tmp_path/'temporary.db','A',action,body,kite,master,at,True)
    return kite,call

def test_excess_long_short_first_and_duplicate_submit(env):
    kite,call=env;r=call('review',{'symbols':['SHORT','LONG']});body={'id':r['id'],'confirmed':True}
    with pytest.raises(PermissionError):call('submit',body)
    call('submit',body,NOW+timedelta(seconds=11));assert len(kite.book)==1 and kite.book[0]['transaction_type']=='BUY'
    kite.fill('1',65);call('status',body,NOW+timedelta(seconds=12));assert len(kite.book)==1
    kite.fill('1');call('status',body,NOW+timedelta(seconds=13));assert len(kite.book)==2 and kite.book[1]['quantity']==195
    call('submit',body,NOW+timedelta(seconds=14));assert len(kite.book)==2
    kite.fill('2');assert call('status',body,NOW+timedelta(seconds=15))['state']=='CLOSED'

def test_rejected_short_retains_long(env):
    kite,call=env;r=call('review',{'symbols':['SHORT','LONG']});b={'id':r['id'],'confirmed':True}
    call('submit',b,NOW+timedelta(seconds=11));kite.book[0]['status']='REJECTED'
    assert call('status',b,NOW+timedelta(seconds=12))['state']=='REVIEW_REQUIRED'
    assert len(kite.book)==1

def test_unselected_short_blocks_hedge_sale(env):
    _,call=env
    with pytest.raises(PermissionError,match='Unselected short'):call('review',{'symbols':['LONG']})

def test_unknown_submission_never_retried(env):
    kite,call=env;r=call('review',{'symbols':['SHORT','LONG']});b={'id':r['id'],'confirmed':True}
    def timeout(**payload):raise TimeoutError('synthetic')
    kite.place_order=timeout
    assert call('submit',b,NOW+timedelta(seconds=11))['state']=='REVIEW_REQUIRED'
    assert call('status',b,NOW+timedelta(seconds=12))['state']=='REVIEW_REQUIRED'

def test_missing_quote_returns_positions_without_allowing_submit(env,monkeypatch):
    kite,call=env
    def unavailable(*args):raise PermissionError('synthetic invalid quote')
    monkeypatch.setattr('nifty_options_engine.manual_position_close.cmp_limit',unavailable)
    r=call('review',{'symbols':['SHORT','LONG']})
    assert r['state']=='QUOTE_BLOCKED' and len(r['legs'])==2
    assert all(l['price'] is None and l['blocker'] for l in r['legs'])
    assert call('submit',{'id':r['id'],'confirmed':True},NOW+timedelta(seconds=11))['state']=='QUOTE_BLOCKED'
    assert not kite.book


@pytest.mark.parametrize("side,expected", [("BUY",10.05),("SELL",10.0)])
def test_cmp_limit_works_without_depth(side,expected):
    from nifty_options_engine.manual_position_close import cmp_limit
    assert cmp_limit({'last_price':10.02,'timestamp':NOW},side,65,.05,NOW)==expected


@pytest.mark.parametrize("quote,tick", [
    ({'last_price':10},.05),
    ({'last_price':10,'timestamp':NOW-timedelta(seconds=121)},.05),
    ({'last_price':float('nan'),'timestamp':NOW},.05),
    ({'last_price':10,'timestamp':NOW},0),
])
def test_cmp_invalid_data_blocks(quote,tick):
    from nifty_options_engine.manual_position_close import cmp_limit
    with pytest.raises(PermissionError):cmp_limit(quote,'BUY',65,tick,NOW)


def test_combined_pnl_and_kite_acceptance_response(env):
    kite,call=env
    for p in kite.pos:p['average_price']=12
    r=call('review',{'symbols':['SHORT','LONG']})
    assert r['estimated_pnl']==-130
    assert [l['cmp'] for l in r['legs']]==[10,10]
    result=call('submit',{'id':r['id'],'confirmed':True},NOW+timedelta(seconds=11))
    assert result['legs'][0]['order_id']=='1'
    assert result['legs'][0]['filled']==0
    assert result['legs'][1]['order_id'] is None
    assert kite.book[0]['order_type']=='LIMIT'
    assert 'awaiting confirmed fills' in result['note']


def test_missing_average_is_unknown_not_zero(env):
    _,call=env
    assert call('review',{'symbols':['SHORT','LONG']})['estimated_pnl'] is None


def test_adverse_cmp_move_blocks_before_order(env,monkeypatch):
    kite,call=env
    r=call('review',{'symbols':['SHORT','LONG']})
    monkeypatch.setattr('nifty_options_engine.manual_position_close.cmp_limit',lambda *args:12)
    with pytest.raises(PermissionError,match='more than 1%'):
        call('submit',{'id':r['id'],'confirmed':True},NOW+timedelta(seconds=11))
    assert not kite.book
