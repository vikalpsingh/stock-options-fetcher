"""Synthetic broker only; shared executor with temporary SQLite."""
from datetime import datetime,timedelta,timezone
from copy import deepcopy
import pytest
from test_nifty_ticket_service import market
from nifty_options_engine.ticket import build_ticket
from trade_protected_execution import ProtectedExecutionRepository
from nifty3.execution import advance,status,modify_pending


class Broker:
    paper_trading=False
    dry_run=False
    def __init__(self):self.orders=[];self.fills={};self.modifications=[]
    def place_order(self,payload):
        oid=str(len(self.orders)+1)
        self.orders.append(dict(payload,order_id=oid,status='OPEN',filled_quantity=0))
        self.fills[oid]=[]
        return {'order_id':oid}
    def get_orders(self):return deepcopy(self.orders)
    def get_order_trades(self,oid):return deepcopy(self.fills[oid])
    def fill(self,oid,quantity=None):
        o=next(o for o in self.orders if o['order_id']==oid);q=quantity or o['quantity']
        self.fills[oid]=[dict(o,trade_id=oid+'f',quantity=q,average_price=o['price'])]
        o.update(filled_quantity=q,status='COMPLETE' if q==o['quantity'] else 'OPEN')
    def get_positions(self):
        return {'net':[dict(o,quantity=o['filled_quantity']*(1 if o['transaction_type']=='BUY' else -1)) for o in self.orders]}
    def get_quote(self,keys):return {k:dict(timestamp=self.now,depth={'buy':[dict(price=21,quantity=10000)],'sell':[dict(price=21,quantity=10000)]}) for k in keys}
    def get_instruments(self,exchange):return [dict(tradingsymbol=o['tradingsymbol'],tick_size=.05) for o in self.orders]
    def modify_order(self,variety,oid,payload):
        self.modifications.append((oid,payload));raise TimeoutError('synthetic timeout')


def setup(tmp_path,market):
    selection,context,config=market
    ticket=build_ticket(selection,context,config)
    # Duplicate verified PE pair as outward CE pair for a four-leg test basket.
    for leg,payload in list(zip(ticket['legs'],ticket['order_payloads'])):
        leg=deepcopy(leg);payload=deepcopy(payload)
        strike=25000 if leg['transaction_type']=='BUY' else 24700
        symbol=f'NIFTY{strike}CE'
        leg.update(tradingsymbol=symbol,strike=strike,option_type='CE',instrument_type='CE',instrument_token=strike)
        payload['tradingsymbol']=symbol
        ticket['legs'].append(leg);ticket['order_payloads'].append(payload)
    repo=ProtectedExecutionRepository(tmp_path/'orders.db')
    row=repo.create_basket_review('A',ticket,'LIVE')
    row['origin']='NIFTY3';row=repo.save(row)
    now=datetime.fromisoformat(row['reviewed_at'])+timedelta(seconds=11)
    broker=Broker();broker.now=now
    return repo,row,broker,now


def test_four_legs_wait_for_both_hedges_and_restart(tmp_path,market):
    repo,row,broker,now=setup(tmp_path,market);approved=[]
    validator=lambda r,s:approved.append(s)
    eid=row['id'];r=advance(repo,'A',eid,broker,validator,now,confirmed=True)
    assert len(broker.orders)==2 and all(o['transaction_type']=='BUY' for o in broker.orders)
    broker.fill('1');broker.fill('2',65)
    r=advance(repo,'A',eid,broker,validator,now)
    assert len(broker.orders)==2 and not status(r)['all_filled']
    broker.fill('2')
    restarted=ProtectedExecutionRepository(repo.path)
    r=advance(restarted,'A',eid,broker,validator,now)
    assert len(broker.orders)==4 and approved.count('SELL')==2
    broker.fill('3');broker.fill('4')
    r=advance(restarted,'A',eid,broker,validator,now)
    assert status(r)['all_filled']
    advance(restarted,'A',eid,broker,validator,now)
    assert len(broker.orders)==4


def test_countdown_ownership_and_modify_timeout_no_retry(tmp_path,market):
    repo,row,broker,now=setup(tmp_path,market);validator=lambda r,s:None;eid=row['id']
    with pytest.raises(PermissionError):advance(repo,'A',eid,broker,validator,now-timedelta(seconds=5),confirmed=True)
    with pytest.raises(PermissionError):advance(repo,'B',eid,broker,validator,now,confirmed=True)
    advance(repo,'A',eid,broker,validator,now,confirmed=True)
    with pytest.raises(PermissionError):modify_pending(repo,'A',eid,broker,{'alien':21},validator,now,confirmed=True)
    r=modify_pending(repo,'A',eid,broker,{'1':21},validator,now,confirmed=True)
    assert r['modification']['status']=='UNKNOWN' and len(broker.modifications)==1
    with pytest.raises(PermissionError):modify_pending(repo,'A',eid,broker,{'1':21},validator,now,confirmed=True)
    assert len(broker.modifications)==1
