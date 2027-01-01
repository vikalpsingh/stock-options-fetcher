"""Synthetic NIFTY3 execution only."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from nifty3.cmp_entry import price_unsent, terms
from nifty3.execution import advance
from test_nifty3_execution import setup
from test_nifty_ticket_service import market


def basket(tmp_path, market):
    repo, row, broker, now = setup(tmp_path, market)
    config = dict(strategy='IRON_CONDOR', execution_mode='LIVE', lots=2,
                  max_loss_per_lot=20000, min_net_credit=2000)
    legs = []
    context = dict(quotes={}, now=now, broker_available_margin=300000, broker_available_funds=100000)
    for item in row['legs']:
        p = item['payload']
        buy = p['transaction_type']=='BUY'
        symbol = p['tradingsymbol']
        legs.append(dict(symbol=symbol, limit=21 if buy else 60, quantity=130))
        context['quotes']['NFO:'+symbol] = dict(timestamp=now, depth={
            'sell' if buy else 'buy': [dict(price=21.1 if buy else 59.9, quantity=130)]})
    policy = terms(config, legs, 29360, 39000, 40000, 2000)
    row.update(cmp_terms=policy, cmp_target=2000, nifty3_config=config)
    row['preview']['estimated_fees']=500
    row['preview']['max_loss']=policy['max_loss']
    repo.save(row)
    kite = SimpleNamespace(basket_order_margins=lambda orders:dict(initial=dict(total=90000),final=dict(total=80000)))
    return repo,row,broker,now,context,kite


def test_current_depth_then_new_sell_quotes_after_fills(tmp_path,market):
    repo,row,broker,now,context,kite=basket(tmp_path,market)
    def validate(record, stage):
        price_unsent(record, context, stage, kite, 30)
    def step():
        return advance(repo,'A',row['id'],broker,validate,now,confirmed=True)
    step()
    assert [(o['transaction_type'],o['price']) for o in broker.orders]==[('BUY',21.1)]*2
    broker.fill('1')
    broker.fill('2',65)
    step()
    assert len(broker.orders)==2
    broker.fill('2')
    for quote in context['quotes'].values():
        if 'buy' in quote['depth']:
            quote['depth']['buy'][0]['price']=59.8
    step()
    assert [(o['transaction_type'],o['price']) for o in broker.orders[2:]]==[('SELL',59.8)]*2
    assert all(o['order_type']=='LIMIT' for o in broker.orders)
    step()
    assert len(broker.orders)==4


@pytest.mark.parametrize('failure',['age','depth','band','loss','margin','hedges'])
def test_cmp_stops_before_order(tmp_path,market,failure):
    repo,row,broker,now,c,kite=basket(tmp_path,market)
    q=next(iter(c['quotes'].values()))
    if failure=='age':q['timestamp']=now-timedelta(seconds=31)
    if failure=='depth':q['depth']={}
    if failure=='band':q['depth']['sell'][0]['price']=21.25
    if failure=='loss':row['cmp_terms']['max_loss']=29360
    if failure=='margin':c['broker_available_margin']=50000
    with pytest.raises(PermissionError):
        price_unsent(row,c,'SELL' if failure=='hedges' else 'ENTRY',kite,30)
    assert not broker.orders


def test_margin_latency_can_expire_cmp_before_submission(tmp_path,market):
    repo,row,broker,now,c,kite=basket(tmp_path,market)
    with pytest.raises(PermissionError,match='expired during margin'):
        price_unsent(row,c,'ENTRY',kite,30,clock=lambda:now+timedelta(seconds=31))
    assert not broker.orders


def test_cmp_consent_must_match_server_loss(tmp_path,market,monkeypatch):
    from test_nifty3_submission import prepared
    from nifty3.submission import place
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    saved=repo.get_preview('A',body['preview_id'],now)
    saved['config']['strategy']='IRON_CONDOR'
    saved['cmp_terms']=dict(max_loss=15000)
    repo.update_preview('A',saved)
    body.update(cmp_entry=True,cmp_max_loss=16000)
    with pytest.raises(PermissionError,match='CMP loss ceiling'):
        place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    assert not broker.orders
