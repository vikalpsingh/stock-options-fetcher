from copy import deepcopy
import pytest
from nifty_options_engine.basket_close_ui import render_basket_close
from nifty_options_engine import page, basket_close


def record():
    return dict(id='safe-id',strategy_id='s',kind='BASKET',state='OPEN',mode='LIVE',
                preview={'selection':{},'session_fingerprint':'test'},
                legs=[dict(payload=dict(tradingsymbol='TEST<PE',transaction_type=side,quantity=65),
                           filled=65) for side in ('SELL','BUY')])


def test_review_before_confirm_and_escaped_symbols():
    row=record()
    assert 'Review basket exit' in render_basket_close(row)
    assert '/nifty-2/close-basket' not in render_basket_close(row)
    row['close_review']={'prices':{'TEST<PE':20}}
    html=render_basket_close(row)
    assert 'TEST&lt;PE' in html and 'basket_close_ack' in html
    assert '/nifty-2/close-basket' in html
    assert 'Automatic monitoring is not enabled' in html


@pytest.mark.parametrize('state', ['EXIT_PENDING','RECONCILIATION_REQUIRED','PARTIALLY_CLOSED','CLOSED'])
def test_no_submission_control_while_pending_or_closed(state):
    row=record(); row['state']=state
    assert '/nifty-2/close-basket' not in render_basket_close(row)


def test_paper_is_explicitly_unavailable():
    row=record(); row['mode']='PAPER'
    assert 'PAPER closure is not activated' in render_basket_close(row)


def test_route_requires_both_consents_and_uses_shared_coordinator(monkeypatch):
    from datetime import datetime,timedelta,timezone
    row=record(); row['close_review']={'at':(datetime.now(timezone.utc)-timedelta(seconds=11)).isoformat()}; calls=[]
    class Repo:
        def __init__(self,path): pass
        def get(self,account,eid): return deepcopy(row)
    monkeypatch.setattr(page,'ProtectedExecutionRepository',Repo)
    monkeypatch.setattr(page,'sync_execution_fills',lambda *args:None)
    def close(*args,**kwargs):
        calls.append(kwargs); return deepcopy(row)
    monkeypatch.setattr(basket_close,'close_basket',close)
    context=lambda selection:dict(live_ack_enabled=True,session_fingerprint='test')
    form=dict(execution_id=['safe-id'],live_ack=['PLACE LIVE ORDERS'],ack=['yes'])
    with pytest.raises(PermissionError):
        page.execute_action('/nifty-2/close-basket',form,'A','unused',{},context,lambda mode:object())
    assert not calls
    form['basket_close_ack']=['yes']
    page.execute_action('/nifty-2/close-basket',form,'A','unused',{},context,lambda mode:object())
    assert calls[0]['authorized'] is True
