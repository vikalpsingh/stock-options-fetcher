from datetime import datetime,timedelta
import sqlite3
import pytest
from agentic_dhan_smart_risk import evaluate,read_agent_monthly_snapshot

NOW=datetime.fromisoformat('2026-11-16T10:00:00+05:30')


def fixture():
    instruments=[dict(exchange='NFO',tradingsymbol=s,name='TEST',expiry='2026-11-26',
                      instrument_type='CE',strike=k,lot_size=10,tick_size=.05,instrument_token=t)
                 for s,k,t in [('SHORT',100,1),('HEDGE',110,2)]]
    preview=dict(symbol='TEST',short_symbol='SHORT',hedge_symbol='HEDGE',quantity=10,expiry='2026-11-26',
                 estimated_fees=1,eligible=True,initial_margin=90,final_margin=80,available_funds=100,
                 order_payloads=[dict(tradingsymbol=s,transaction_type=side,exchange='NFO',product='NRML',
                                      order_type='LIMIT',price=price,quantity=10)
                                 for s,side,price in [('HEDGE','BUY',3.05),('SHORT','SELL',6)]])
    quotes={}
    for s,bid in [('SHORT',6),('HEDGE',3)]:
        quotes['NFO:'+s]=dict(timestamp=NOW.isoformat(),depth={
            'buy':[dict(price=bid,quantity=10)],'sell':[dict(price=bid+.05,quantity=10)]})
    monthly=dict(account_id='A',month_key='2026-11',hard_locked=0,risk_state='GREEN',
                 updated_at=NOW.isoformat(),remaining_loss_budget=100,
                 data_status='CLOSED_TRADE_LEDGER|POSITION_SNAPSHOT:2026-11-16')
    return preview,dict(instruments=instruments,quotes=quotes,orders=[],config={'capital_limit':100},monthly=monthly,now=NOW)


def test_verified_plan_and_headroom():
    p,args=fixture();r=evaluate('A',p,**args)
    assert all(r['gates'].values()),r
    assert r['max_loss']==pytest.approx(71.5)
    assert r['potential_net_credit']==pytest.approx(28.5)
    assert r['required_margin']==90


@pytest.mark.parametrize('symbol,side',[('SHORT','BUY'),('SHORT','SELL'),('HEDGE','BUY'),('HEDGE','SELL')])
def test_any_pending_side_blocks_both_legs(symbol,side):
    p,args=fixture();args['orders']=[dict(tradingsymbol=symbol,transaction_type=side,status='OPEN',product='MIS')]
    assert not evaluate('A',p,**args)['gates']['pending_orders']


@pytest.mark.parametrize('field,value',[('expiry','2026-12-31'),('strike',90),('lot_size',20),('instrument_type','PE'),('name','OTHER')])
def test_wrong_protection_metadata(field,value):
    p,args=fixture();args['instruments'][1][field]=value
    assert not evaluate('A',p,**args)['gates']['hedge']


@pytest.mark.parametrize('field,value',[('account_id','B'),('remaining_loss_budget',70),('hard_locked',1),
                                     ('risk_state','ORANGE'),('data_status','LOCAL_LEDGER'),('month_key','2026-10')])
def test_monthly_budget_not_just_unlocked(field,value):
    p,args=fixture();args['monthly'][field]=value
    assert not evaluate('A',p,**args)['gates']['account_loss_budget']


def test_stale_monthly_snapshot_and_quotes():
    p,args=fixture();args['monthly']['updated_at']=(NOW-timedelta(minutes=6)).isoformat()
    assert not evaluate('A',p,**args)['gates']['account_loss_budget']
    args['quotes']['NFO:HEDGE']['timestamp']=(NOW-timedelta(seconds=16)).isoformat()
    assert not evaluate('A',p,**args)['gates']['liquidity']


def test_depth_slippage_margin_cap_and_nan_fail_closed():
    p,args=fixture();args['quotes']['NFO:HEDGE']['depth']['sell'][0]['quantity']=9
    assert not evaluate('A',p,**args)['gates']['liquidity']
    p,args=fixture();p['order_payloads'][0]['price']=3.10
    assert not evaluate('A',p,**args)['gates']['slippage']
    p,args=fixture();p['available_funds']=85;args['config']['capital_limit']=85
    r=evaluate('A',p,**args)
    assert not r['gates']['margin'] and not r['gates']['capital']
    p,args=fixture();p['quantity']=float('nan')
    assert not evaluate('A',p,**args)['gates']['contracts']


def test_readonly_snapshot_missing_and_account_isolation(tmp_path):
    path=tmp_path/'risk.sqlite'
    assert read_agent_monthly_snapshot(path,'A',NOW)=={} and not path.exists()
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE monthly_risk_ledger(account_id,month_key,remaining_loss_budget)')
        db.execute("INSERT INTO monthly_risk_ledger VALUES('A','2026-11',100)")
    assert read_agent_monthly_snapshot(path,'B',NOW)=={}
    assert read_agent_monthly_snapshot(path,'A',NOW)['remaining_loss_budget']==100


def test_adapter_uses_bound_account_and_readonly_broker_methods():
    from agentic_dhan_trade_adapter import TradeAgentAdapter
    from types import SimpleNamespace
    p,args=fixture();calls=[]
    client=SimpleNamespace(instruments=lambda exchange:args['instruments'],
                           quote=lambda symbols:args['quotes'],orders=lambda:args['orders'])
    def context(account,now):
        calls.append((account,now))
        return dict(config=args['config'],monthly=args['monthly'])
    adapter=TradeAgentAdapter('A',client,None,None,None,None,None,None,None,smart_risk_context=context)
    result=adapter.risk_evidence(p,NOW)
    assert all(value for key,value in result['gates'].items() if key not in {'events','correlation'})
    assert not result['gates']['events'] and not result['gates']['correlation']
    assert calls==[('A',NOW)]
