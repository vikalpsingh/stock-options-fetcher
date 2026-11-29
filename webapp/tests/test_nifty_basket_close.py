"""No broker clients: synthetic fills and temporary SQLite only."""
import pytest
from test_nifty_ticket_service import market
from test_nifty3_execution import setup
from nifty3.execution import advance
from nifty_options_engine.basket_close import close_basket
from trade_protected_execution import ProtectedExecutionRepository
from pair_exit_review import save_exit_review


def opened(tmp_path, market):
    repo, row, broker, now = setup(tmp_path, market)
    advance(repo, 'A', row['id'], broker, lambda r,s: None, now, confirmed=True)
    broker.fill('1'); broker.fill('2')
    advance(repo, 'A', row['id'], broker, lambda r,s: None, now)
    broker.fill('3'); broker.fill('4')
    row = advance(repo, 'A', row['id'], broker, lambda r,s: None, now)
    row.pop('origin'); row['strategy_id'] = 'registered-test-strategy'
    row = repo.save(row)
    return repo, row, broker


def prices(record, stage):
    return {leg['payload']['tradingsymbol']: 20 for leg in record['legs']}


def test_target_closes_shorts_then_hedges_across_restart(tmp_path, market):
    repo, row, broker = opened(tmp_path, market)
    def tick():
        return close_basket(ProtectedExecutionRepository(repo.path), 'A', row['id'],
                            broker, prices, reason='PROFIT_TARGET', authorized=True)
    result = tick()
    assert result['state'] == 'EXIT_PENDING'
    assert not result.get('basket_close_worker')
    assert [o['transaction_type'] for o in broker.orders[4:]] == ['BUY', 'BUY']
    broker.fill('5', 65)
    tick(); assert len(broker.orders) == 6  # Partial short retains every hedge.
    broker.fill('5'); broker.fill('6')
    result = tick()
    assert [o['transaction_type'] for o in broker.orders[6:]] == ['SELL', 'SELL']
    assert result['basket_close_intent']['reason'] == 'PROFIT_TARGET'
    tick(); assert len(broker.orders) == 8
    broker.fill('7'); broker.fill('8')
    assert tick()['state'] == 'CLOSED'
    tick(); assert len(broker.orders) == 8


def test_manual_review_authorization_and_account_isolation(tmp_path, market):
    repo, row, broker = opened(tmp_path, market)
    with pytest.raises(PermissionError):
        close_basket(repo,'A',row['id'],broker,prices)
    with pytest.raises(PermissionError):
        close_basket(repo,'B',row['id'],broker,prices,authorized=True)
    with pytest.raises(PermissionError):
        close_basket(repo,'A',row['id'],broker,prices,authorized=True)
    row = repo.get('A',row['id'])
    assert not row.get('basket_close_worker')
    save_exit_review(repo,row,prices(row,''))
    close_basket(repo,'A',row['id'],broker,prices,authorized=True)
    assert len(broker.orders)==6


def test_claim_and_rejected_short_do_not_release_hedges(tmp_path, market):
    repo, row, broker = opened(tmp_path, market)
    row['basket_close_worker']='abandoned'; repo.save(row)
    with pytest.raises(PermissionError):
        close_basket(repo,'A',row['id'],broker,prices,authorized=True)
    row=repo.get('A',row['id']); row.pop('basket_close_worker'); repo.save(row)
    close_basket(repo,'A',row['id'],broker,prices,reason='STOP_LOSS',authorized=True)
    broker.orders[4]['status']='REJECTED'
    broker.fill('6')
    close_basket(repo,'A',row['id'],broker,prices,reason='STOP_LOSS',authorized=True)
    assert len(broker.orders)==6


def test_timeout_never_blindly_retries(tmp_path, market):
    repo, row, broker = opened(tmp_path, market)
    attempts=[]
    def timeout(payload):
        attempts.append(payload)
        raise TimeoutError('Synthetic disconnected broker')
    broker.place_order=timeout
    for _ in range(2):
        close_basket(repo,'A',row['id'],broker,prices,reason='STOP_LOSS',authorized=True)
    assert len(attempts)==1
    assert attempts[0]['transaction_type']=='BUY'
