from datetime import datetime, timedelta
from trade_protected_execution import ProtectedExecutionRepository
from nifty_options_engine.ledger import NiftyStrategyRepository
import pytest

from test_nifty_ticket_service import market
from nifty_options_engine.balance_preview import resolve, compare, BalanceError
from nifty_options_engine.page import execute_action


def setup_pair(market, side):
    _, ctx, config = market
    source = 'CE' if side == 'PE' else 'PE'
    direction = 1 if side == 'PE' else -1
    rows = []
    for i, instrument in enumerate(ctx['instruments']):
        strike = 23300 + direction * (1300 - i * 300)
        rows.append(dict(account_id='A', tradingsymbol=f'NIFTY{strike}{source}', product='NRML',
                         quantity=130 if not i else -130, average_price=20 if not i else 60,
                         option_type=source, strike=strike, expiry=instrument['expiry'], lot_size=65))
        symbol = f'NIFTY{46600-strike}{side}'
        ctx['quotes']['NFO:'+symbol] = ctx['quotes'].pop('NFO:'+instrument['tradingsymbol'])
        instrument.update(exchange='NFO', instrument_type=side, strike=46600-strike, tradingsymbol=symbol)
    ctx.update(broker_positions=rows, vix=10)
    for key in ('NSE:NIFTY 50', 'NSE:INDIA VIX'):
        ctx['quotes'][key] = dict(timestamp=ctx['now'].isoformat())
    proposal = dict(side=side, quantity=130, expiry=rows[0]['expiry'],
                    source=sorted(r['tradingsymbol'] for r in rows),
                    hedge=ctx['instruments'][0]['strike'], short=ctx['instruments'][1]['strike'])
    selection, pair = resolve(proposal, ctx['instruments'], 'PAPER', config)
    return proposal, selection, pair, ctx


@pytest.mark.parametrize('side', ['PE', 'CE'])
def test_review(tmp_path, market, side):
    proposal, selection, pair, ctx = setup_pair(market, side)
    result = compare(proposal, selection, pair, ctx)
    for label in ('Before', 'After', '5,200', '33,800', '10,270', '28,730', 'data-payoff'):
        assert label in result['html']
    form = {k:[v] for k,v in result['fields'].items()}
    sent = []
    limits = []

    class Paper:
        paper_trading = True
        dry_run = False

        def place_order(self, payload):
            sent.append(payload['transaction_type'])
            limits.append(payload['price'])
            return {'order_id': str(len(sent))}

    def run(action, payload):
        return execute_action('/nifty-2/'+action, payload, 'A', tmp_path/'test.db',
                              market[2], lambda _:ctx, lambda _:Paper())
    record, ticket = run('review', form)
    assert record, ticket['checks']
    assert [p['transaction_type'] for p in ticket['order_payloads']] == ['BUY','SELL']
    with pytest.raises(PermissionError, match='countdown'):
        run('start', dict(execution_id=[record['id']], ack=['yes']))
    path = tmp_path/'test.db'
    record['reviewed_at'] = (datetime.fromisoformat(record['reviewed_at'])-timedelta(seconds=11)).isoformat()
    ProtectedExecutionRepository(path).save(record)
    action = dict(execution_id=[record['id']], ack=['yes'], balance_auto=['yes'])
    ctx['broker_positions'][0]['quantity'] += 65
    with pytest.raises(BalanceError):
        run('start', action)
    assert not sent
    ctx['broker_positions'][0]['quantity'] -= 65
    run('start', action)
    assert sent == ['BUY']
    run('reconcile', action)
    ctx['positions'] = ctx['allocations'] = NiftyStrategyRepository(path).position_allocations('A', 'PAPER')
    ctx['quotes']['NFO:'+pair[1]['tradingsymbol']]['last_price'] = 61.12
    poll = dict(execution_id=[record['id']], balance_tick=['yes'])
    pending, _ = run('reconcile', poll)
    assert pending['state'] == 'SHORT_PENDING'
    assert limits == [21, 61.10]
    opened, _ = run('reconcile', poll)
    assert opened['state'] == 'OPEN'
    run('reconcile', poll)
    assert sent == ['BUY', 'SELL']
    ctx['broker_positions'].pop()
    with pytest.raises(BalanceError):
        run('review', form)


def test_invalid(market):
    proposal, selection, pair, ctx = setup_pair(market, 'CE')
    with pytest.raises(BalanceError, match='master'):
        resolve(proposal, pair[:1], 'PAPER', market[2])
    ctx['quotes']['NFO:'+pair[0]['tradingsymbol']]['timestamp'] = (ctx['now']-timedelta(minutes=3)).isoformat()
    with pytest.raises(BalanceError, match='CMP'):
        compare(proposal, selection, pair, ctx)


@pytest.mark.parametrize('scenario', ['filled', 'expired', 'stale', 'rejected'])
def test_mock_kite_balance(tmp_path, market, scenario):
    from test_nifty3_execution import Broker
    from nifty_options_engine.balance_preview import progress
    broker = Broker()
    proposal, selection, pair, ctx = setup_pair(market, 'PE')
    selection['mode'] = 'LIVE'
    market[2]['live_enabled'] = True
    ctx.update(live_ack_enabled=True, session_fingerprint='mock', live_risk_gate={'allowed':True})
    path = tmp_path/'mock.db'
    repo = ProtectedExecutionRepository(path)

    def load(_):
        ctx['allocations'] = NiftyStrategyRepository(path).position_allocations('A', 'LIVE')
        ctx['positions'] = [dict(r, account_id='A', instrument_token=i['instrument_token'], strike=i['strike'], expiry=i['expiry'],
                                 option_type='PE', lot_size=65, average_price=r['price'])
                            for r,i in zip(broker.get_positions()['net'],pair) if r['quantity']]
        return ctx

    def run(action, fields):
        return execute_action('/nifty-2/'+action, fields, 'A', path, market[2], load, lambda _:broker)[0]

    NiftyStrategyRepository(path).ensure_schema()
    form = compare(proposal, selection, pair, ctx)['fields']
    record = run('review', {k:[v] for k,v in form.items()})
    record['reviewed_at'] = (datetime.fromisoformat(record['reviewed_at'])-timedelta(seconds=11)).isoformat()
    repo.save(record)
    eid = record['id']
    run('start', dict(execution_id=[eid], ack=['yes'], balance_auto=['yes'], live_ack=['PLACE LIVE ORDERS']))
    def poll():
        return run('reconcile', dict(execution_id=[eid], balance_tick=['yes']))
    assert poll()['state'] == 'HEDGE_PENDING'
    if scenario == 'rejected':
        broker.orders[0]['status'] = 'REJECTED'
        assert poll()['state'] == 'CLOSED'
        assert len(broker.orders) == 1
        return
    broker.fill('1',65)
    broker.fills['1'][0].update(fill_timestamp=ctx['now'].isoformat())
    assert poll()['state'] == 'HEDGE_PARTIAL'
    assert len(broker.orders) == 1
    broker.fills['1'].append(dict(broker.fills['1'][0],trade_id='second'))
    broker.orders[0].update(status='COMPLETE',filled_quantity=130)
    if scenario == 'expired':
        row = repo.get('A',eid)
        row['balance_auto_until'] = row['reviewed_at']
        repo.save(row)
    if scenario == 'stale':
        ctx['quotes']['NFO:NIFTY22300PE']['timestamp'] = (ctx['now']-timedelta(seconds=25)).isoformat()
    final = poll()
    if scenario != 'filled':
        assert final['state']=='HEDGE_FILLED' and len(broker.orders)==1
        return
    assert final['state']=='SHORT_PENDING', final.get('note')
    assert [o['transaction_type'] for o in broker.orders] == ['BUY','SELL']
    broker.fill('2')
    broker.fills['2'][0].update(fill_timestamp=ctx['now'].isoformat())
    status = progress(poll())
    assert status['state']=='OPEN'
    assert [(l['order_id'],l['status']) for l in status['legs']]==[('1','COMPLETE'),('2','COMPLETE')]
