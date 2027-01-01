"""Exercise the page/controller without importing app.py or contacting Kite."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from test_nifty_ticket_service import market
from nifty_options_engine.page import execute_action, page_data
from nifty_options_engine.ui import render_page
from nifty_options_engine.ledger import NiftyStrategyRepository
from trade_protected_execution import ProtectedExecutionRepository
from kite_broker_adapter import KiteBrokerAdapter


def test_page_paper_lifecycle_and_analytics(tmp_path, market, monkeypatch):
    selection, context, config = market
    path = tmp_path / 'page.db'
    monkeypatch.setattr(KiteBrokerAdapter, '_client', lambda self: pytest.fail('Broker access forbidden'))

    def loader(selection):
        value = deepcopy(context)
        ledger = NiftyStrategyRepository(path)
        ledger.ensure_schema()
        value['allocations'] = ledger.position_allocations('A', selection['mode'])
        value['positions'] = deepcopy(value['allocations'])
        return value

    factory = lambda mode: KiteBrokerAdapter(paper_trading=True)
    form = {key: [str(value)] for key, value in selection.items()}
    form['structure'] = ['PE']
    record, ticket = execute_action('/nifty-2/review', form, 'A', path, config, loader, factory)
    assert ticket['eligible']
    action = {'execution_id': [record['id']], 'ack': ['yes']}
    with pytest.raises(PermissionError, match='countdown'):
        execute_action('/nifty-2/start', action, 'A', path, config, loader, factory)
    repo = ProtectedExecutionRepository(path)
    record['reviewed_at'] = (datetime.now(timezone.utc)-timedelta(seconds=12)).isoformat()
    repo.save(record)
    for endpoint, expected in [('start','HEDGE_PENDING'), ('reconcile','HEDGE_FILLED'),
                                ('confirm-sell','SHORT_PENDING'), ('reconcile','OPEN'),
                                ('close-shorts','EXIT_PENDING'), ('reconcile','SHORT_CLOSED_HEDGE_OPEN'),
                                ('close-hedges','EXIT_PENDING'), ('reconcile','CLOSED')]:
        if endpoint.startswith('close-'):
            context['dtv'].update(pe_status='BLOCK', ce_status='BLOCK')
            execute_action('/nifty-2/review-exit', action, 'A', path, config, loader, factory)
        record, _ = execute_action('/nifty-2/'+endpoint, action, 'A', path, config, loader, factory)
        assert record['state'] == expected
    assert not NiftyStrategyRepository(path).position_allocations('A','PAPER')
    data = page_data('A', path, config, loader, form)
    html = render_page(data).decode('utf-8')
    assert 'Execution window' in html and 'Monthly performance' in html
    assert 'FULLY_CLOSED' in html
    assert data['analytics']['rows'][0]['realised_gross'] == -260  # bid/ask round-trip costs
    assert data['analytics']['rows'][0]['hedge_cost'] == 2730
    assert '<script>alert' not in render_page(error='<script>alert(1)</script>').decode()


def test_live_action_requires_typed_ack_before_adapter_creation(tmp_path, market):
    selection, context, config = market
    from nifty_options_engine.ticket import build_ticket
    from nifty_options_engine.service import persist_review
    ticket = build_ticket(selection, context, config)
    ticket['mode'] = 'LIVE'
    record = persist_review(tmp_path/'live.db', 'A', ticket)
    with pytest.raises(PermissionError, match='PLACE LIVE ORDERS'):
        execute_action('/nifty-2/start', {'execution_id':[record['id']]}, 'A', tmp_path/'live.db', config,
                       lambda _: pytest.fail('No data needed'), lambda _: pytest.fail('No adapter allowed'))


def test_market_adapter_uses_read_only_kite_and_temporary_database(tmp_path, market):
    from nifty_options_engine.service import load_market_context
    selection, context, config = market

    broker_rows = []
    class KiteReadOnly:
        def orders(self):
            return []
        def positions(self):
            return {'net': list(broker_rows)}
        def quote(self, keys):
            return {**context['quotes'], 'NSE:NIFTY 50': {'last_price':23000, 'timestamp':context['now']},
                    'NSE:INDIA VIX': {'last_price':15, 'timestamp':context['now']}}
        def margins(self):
            return {'equity':{'available':{'live_balance':100000}}}
        def basket_order_margins(self, orders):
            assert len(orders)==2
            return {'initial':{'total':50000}, 'final':{'total':40000}}
        def place_order(self, *args, **kwargs):
            pytest.fail('Market context must never submit orders')

    # NIFTY 3 reads may straddle a quote update. Retry stale data only once.
    from datetime import timedelta
    received = context['now'] + timedelta(seconds=2)
    class DelayedKite(KiteReadOnly):
        calls = 0
        def quote(self, keys):
            self.calls += 1
            quotes = super().quote(keys)
            quotes['NSE:NIFTY 50']['timestamp'] = (received if self.calls == 3
                else received - timedelta(seconds=20))
            return quotes
    delayed = DelayedKite()
    result = load_market_context(delayed, 'A', tmp_path/'n3.db', selection, config,
        context['now'], context['instruments'], quote_clock=lambda: received)
    assert delayed.calls == 3 and result['now'] == received
    assert result['quotes']['NSE:NIFTY 50']['timestamp'] == received

    # Even if the first book looks fresh, refresh the exact selection after history.
    class UpdatedBook(KiteReadOnly):
        calls = 0
        def quote(self, keys):
            self.calls += 1
            quotes = super().quote(keys)
            if self.calls == 3:
                assert set(keys) == {'NSE:NIFTY 50', *context['quotes']}
                quotes['NSE:NIFTY 50']['last_price'] = 23005
                quotes.pop('NFO:'+selection['hedge_pe'])
            return quotes
    refreshed = load_market_context(UpdatedBook(), 'A', tmp_path/'book.db', selection, config,
        context['now'], context['instruments'], quote_clock=lambda: received, nifty3_entry=True)
    assert refreshed['spot'] == 23005
    assert refreshed['quotes']['NFO:'+selection['hedge_pe']] == {}
    assert refreshed['margin'] is None

    loaded = load_market_context(KiteReadOnly(), 'A', tmp_path/'context.db', selection, config,
                                  context['now'], context['instruments'])
    assert loaded['margin']==50000 and loaded['market_open']
    assert loaded['monthly']['risk_state'] in {'GREEN','AMBER','ORANGE','RED'}
    assert loaded['positions']==[] and loaded['orders']==[]
    instrument = next(r for r in context['instruments'] if r.get('name')=='NIFTY' and r.get('instrument_type')=='PE')
    broker_rows.append(dict(tradingsymbol=instrument['tradingsymbol'],exchange='NFO',product='NRML',
                            quantity=65,average_price=100,last_price=105,pnl=325))
    refreshed=load_market_context(KiteReadOnly(),'A',tmp_path/'context.db',selection,config,
                                  context['now'],context['instruments'])
    assert len(refreshed['broker_positions'])==1
    assert refreshed['broker_positions'][0]['pnl']==325
    assert refreshed['positions_refreshed_at']
    broker_rows.clear()
    closed=load_market_context(KiteReadOnly(),'A',tmp_path/'context.db',selection,config,
                               context['now'],context['instruments'])
    assert closed['broker_positions']==[]



def test_actions_require_ack_and_account_ownership(tmp_path, market):
    selection, context, config = market
    from nifty_options_engine.ticket import build_ticket
    from nifty_options_engine.service import persist_review
    path = tmp_path/'ack.db'
    record = persist_review(path, 'A', build_ticket(selection, context, config))
    record['reviewed_at'] = (datetime.now(timezone.utc)-timedelta(seconds=12)).isoformat()
    ProtectedExecutionRepository(path).save(record)
    action = {'execution_id':[record['id']]}
    with pytest.raises(PermissionError, match='acknowledgement'):
        execute_action('/nifty-2/start', action, 'A', path, config, lambda _:context,
                       lambda _:KiteBrokerAdapter(paper_trading=True))
    with pytest.raises(PermissionError, match='account'):
        execute_action('/nifty-2/start', action, 'B', path, config, lambda _:context,
                       lambda _:pytest.fail('Wrong account must not construct adapter'))


def test_recovery_guidance_and_currency():
    from nifty_options_engine.ui import execution_guidance, money
    record = {'state':'RECOVERY_READY','legs':[{'filled':65,'payload':{'transaction_type':'SELL'}}]}
    assert 'filled short quantity first' in execution_guidance(record)
    record['legs'][0]['filled'] = 0
    assert 'orphan hedges' in execution_guidance(record)
    record['state'] = 'SHORT_PARTIAL'
    assert 'Pending entry orders must finish' in execution_guidance(record)
    record['state'] = 'CLOSED'
    assert 'No position was opened' in execution_guidance(record)
    assert money(100) == '\u20b9100.00'


def test_top_market_refresh_preserves_selection_without_execution(tmp_path,market):
    selection,context,config=market
    form={k:[str(v)] for k,v in selection.items()}
    form.update(structure=['PE'],auto_best=['no'])
    data=page_data('A',tmp_path/'refresh.db',config,lambda _:deepcopy(context),form)
    html=render_page(data).decode('utf-8')
    assert html.index('Refresh market data')<html.index('id="market-risk"')
    from html.parser import HTMLParser
    class Forms(HTMLParser):
        def __init__(self):super().__init__();self.fields={};self.active=False
        def handle_starttag(self,tag,attrs):
            attrs=dict(attrs)
            if tag=='form':self.active=attrs.get('aria-label')=='Refresh NIFTY market data'
            if self.active and tag=='input':self.fields[attrs.get('name')]=attrs.get('value')
        def handle_endtag(self,tag):
            if tag=='form':self.active=False
    parser=Forms();parser.feed(html)
    assert parser.fields['refresh_market']=='yes'
    assert parser.fields['short_pe']==selection['short_pe']
    assert parser.fields['lots']==selection['lots']
    assert 'ack' not in parser.fields and 'execution_id' not in parser.fields
