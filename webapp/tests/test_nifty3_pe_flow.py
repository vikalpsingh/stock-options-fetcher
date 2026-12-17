"""NIFTY3 dispatch through the real order adapter with a local Kite double."""
from datetime import timedelta
import pytest
from test_nifty_ticket_service import market
from test_nifty3_execution import Broker
from nifty3.repository import Repository
from nifty3.service import dispatch


@pytest.mark.parametrize('side,strategy,hedge,short',[
    ('PE','BULL_PUT_SPREAD','NIFTY22000PE','NIFTY22300PE'),
    ('CE','BEAR_CALL_SPREAD','NIFTY24600CE','NIFTY24300CE'),
])
def test_directional_entry(tmp_path,market,monkeypatch,side,strategy,hedge,short):
    _,ctx,risk=market
    path=tmp_path/'mock.db'
    monkeypatch.setenv('TRADING_APP_DB_PATH',str(path))
    repo=Repository(path)
    repo.initialize('A')
    csrf=repo.state('A')['csrf']
    now=ctx['now']+timedelta(minutes=1)
    master=ctx['instruments']
    for m in master:
        m.update(exchange='NFO')
    for strike,price in [(24300,100),(24600,20)]:
        symbol=f'NIFTY{strike}CE'
        master.append(dict(master[0],instrument_token=strike,strike=strike,instrument_type='CE',tradingsymbol=symbol))
        ctx['quotes']['NFO:'+symbol]=dict(ctx['quotes']['NFO:NIFTY22000PE'],last_price=price,depth=dict(buy=[dict(price=price,quantity=500)],sell=[dict(price=price+1,quantity=500)]))
    from nifty_options_engine.ledger import NiftyStrategyRepository
    ledger=NiftyStrategyRepository(path)
    ledger.ensure_schema()
    book=Broker()
    class Kite:
        def quote(self,keys):return {'NSE:NIFTY 50':dict(timestamp=now,last_price=23300)}
        def positions(self):return book.get_positions()
        def orders(self):return book.get_orders()
        def order_trades(self,order_id):return [dict(t,fill_timestamp=now.isoformat()) for t in book.get_order_trades(order_id)]
        def place_order(self,**payload):return book.place_order(payload)['order_id']
    kite=Kite()
    def context(selection,instruments):
        for q in ctx['quotes'].values():q['timestamp']=now.isoformat()
        ctx['quotes']['NFO:NIFTY22300PE'].update(last_price=100,depth=dict(buy=[dict(price=100,quantity=500)],sell=[dict(price=101,quantity=500)]))
        ctx['monthly'].update(loss_used=0,max_monthly_loss=60000,data_status='VERIFIED')
        ctx['dtv'].update(ce_status='ALLOW' if side=='CE' else 'BLOCK',
                          pe_status='ALLOW' if side=='PE' else 'BLOCK',
                          market_regime='STRONG_BEAR' if side=='CE' else 'STRONG_BULL',freshness=dict(status='FRESH',quote_timestamp=now.isoformat()))
        return dict(ctx,now=now,session_fingerprint='mock',live_ack_enabled=True,live_risk_gate={'allowed':True},
                    broker_available_margin=300000,broker_available_funds=200000,
                    positions=[dict(o,account_id='A',**{k:m[k] for k in ('strike','expiry','instrument_token','lot_size')},option_type=m['instrument_type'])
                               for o in kite.positions()['net'] for m in master if o['tradingsymbol']==m['tradingsymbol'] and o['quantity']],
                    orders=kite.orders(),allocations=ledger.position_allocations('A','LIVE'))
    # Use the production readiness calculation with synthetic inputs.
    def call(action,**body):
        return dispatch(repo,'A',action,dict(csrf=csrf,**body),now,lambda:kite,lambda:master,context,risk)
    cfg=dict(execution_mode='LIVE',expiry='2026-11-24',otm_points=1000,hedge_width=300,strike_selection='FIXED_OTM',max_loss_per_lot=16000)
    call('config',config=cfg,live_ack=True)
    ic=call('preview',config=cfg)
    assert not ic['risk_eligible'] and ic['directional_guidance']['strategy']==strategy
    cfg['strategy']=ic['directional_guidance']['strategy']
    p=call('preview',config=cfg)
    assert p['risk_eligible'],p['reasons']
    assert [l['symbol'] for l in p['legs']]==[hedge,short]
    key=p['preview_id']
    call('review-start',preview_id=key)
    now+=timedelta(seconds=9)
    with pytest.raises(PermissionError,match='countdown'):call('review-prices',preview_id=key)
    now+=timedelta(seconds=1)
    fresh=call('review-prices',preview_id=key)
    assert fresh['risk_eligible'],fresh['reasons']
    assert not book.orders
    now+=timedelta(seconds=1)
    body=dict(preview_id=key,confirmation=True,live_ack=True,manual_exit_ack=True)
    result=call('place',**body)
    assert len(book.orders)==1,result
    assert (book.orders[0]['transaction_type'],book.orders[0]['tradingsymbol'])==('BUY',hedge)
    eid=result['execution_id']
    assert call('place',**body)['execution_id']==eid
    def step():return call('execution-continue',execution_id=eid,confirmation=True)
    step()
    assert len(book.orders)==1
    book.fill('1')
    poll=call('execution-status',execution_id=eid)
    assert poll['can_continue'] and poll['hedges_filled']
    assert any(l['side']=='SELL' and l['status']=='NOT_SUBMITTED' for l in poll['legs'])
    step()
    assert [(o['transaction_type'],o['tradingsymbol']) for o in book.orders]==[('BUY',hedge),('SELL',short)]
    assert [o['quantity'] for o in book.orders]==[65,65]
    book.fill('2')
    assert call('execution-status',execution_id=eid)['all_filled']
