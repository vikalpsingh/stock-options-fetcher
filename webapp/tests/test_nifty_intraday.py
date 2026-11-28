"""Intraday mandate tests: temporary SQLite only, no broker imports/calls."""
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
import json

import pytest
from test_nifty_ticket_service import market

from nifty_options_engine.intraday import (
    IST, IntradayRepository, configuration, entry_timing, exit_reason, frozen_mandate,
    validate_intraday_ticket,
)

NOW = datetime(2026, 11, 27, 10, 15, tzinfo=IST)


@pytest.mark.parametrize('lots', [1, 2, 4, 6])
@pytest.mark.parametrize('scaling', ['PER_SETUP', 'PER_LOT'])
def test_frozen_targets(lots, scaling):
    mandate = frozen_mandate({'target_scaling_mode': scaling}, lots, NOW, 6)
    scale = lots if scaling == 'PER_LOT' else 1
    assert mandate['effective_profit_target'] == 1200 * scale
    assert mandate['effective_loss_trigger'] == 2450 * scale
    assert mandate['hard_exit_timestamp'].endswith('14:40:00+05:30')


def test_stricter_existing_limit_wins():
    with pytest.raises(ValueError):
        frozen_mandate({}, 6, NOW, 4)


@pytest.mark.parametrize('pnl,quality,reason', [
    (1200, True, 'PROFIT_TARGET'), (-2450, True, 'STOP_LOSS'),
    (1199, True, None), (-2449, True, None), (5000, False, None),
    (None, True, None), (float('nan'), True, None), (True, True, None),
])
def test_exit_thresholds(pnl, quality, reason):
    mandate = frozen_mandate({}, 1, NOW, 4)
    assert exit_reason(mandate, NOW, pnl, quote_verified=quality) == reason


def test_hard_exit_independent_of_ai_quotes_entry_flags_and_restart_date():
    mandate = frozen_mandate({'enabled': False, 'auto_exit_enabled': False}, 1, NOW, 4)
    for now in (NOW.replace(hour=14, minute=40), NOW + timedelta(days=1)):
        assert exit_reason(mandate, now) == 'MANDATORY_TIME_EXIT'
    assert exit_reason(mandate, NOW, emergency=True) == 'RISK_EXIT'


def test_manual_window_and_hard_cutoff():
    session = dict(new_entries_allowed=True, regular_session_open=True)
    assert entry_timing({}, NOW, session) == 'TIMING_ALLOWED'
    assert entry_timing({}, NOW.replace(hour=9), session) == 'OUTSIDE_ENTRY_WINDOW'
    assert entry_timing({}, NOW.replace(hour=14, minute=40), session) == 'EXIT_MODE'
    assert entry_timing({}, NOW, {}) == 'ENTRY_BLOCKED'


@pytest.mark.parametrize('settings', [
    {'auto_entry_enabled': True}, {'profit_target_inr': float('inf')},
    {'loss_trigger_inr': -1}, {'hard_exit_ist': '15:00'},
    {'entry_start_ist': '12:00'}, {'allow_naked_options': True},
])
def test_invalid_policy(settings):
    with pytest.raises(ValueError):
        configuration(settings)


@pytest.fixture
def registered(tmp_path):
    repo = IntradayRepository(tmp_path / 'test.sqlite')
    repo.ensure_schema()
    legs = [dict(tradingsymbol=f'NIFTY{strike}PE', instrument_token=index+1,
                 name='NIFTY', underlying='NIFTY', instrument_type='PE', option_type='PE',
                 expiry='2026-12-29', strike=strike, lot_size=50, quantity=100,
                 transaction_type=side, product='NRML', exchange='NFO')
            for index, (strike, side) in enumerate(((24000, 'BUY'), (24300, 'SELL')))]
    sid = repo.create_strategy('account-a', 'review-a', 'BULL_PUT_SPREAD', legs)
    repo.register('account-a', sid, 'review-a', {}, 2, NOW, 4)
    return repo, sid


def test_idempotent_registration_frozen_targets_and_quantities(registered):
    repo, sid = registered
    assert repo.register('account-a', sid, 'review-a', {}, 2, NOW, 4) == sid
    with pytest.raises(ValueError):
        repo.register('account-a', sid, 'review-a', {'profit_target_inr': 1500}, 2, NOW, 4)
    with pytest.raises(ValueError):
        repo.register('account-a', sid, 'review-a', {}, 4, NOW, 4)
    with repo.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM nifty_intraday_setups').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM nifty_fills').fetchone()[0] == 0


def test_account_mode_isolation_and_no_positional_inference(registered):
    repo, sid = registered
    for account, mode, strategy in [('other', 'PAPER', sid), ('account-a', 'LIVE', sid), ('account-a', 'PAPER', 'positional')]:
        with pytest.raises(ValueError):
            repo.observe(account, mode, strategy, NOW, 1200, quote_verified=True)


def test_concurrent_observations_and_restart_preserve_single_sticky_exit(registered):
    repo, sid = registered
    def observe(_):
        return repo.observe('account-a', 'PAPER', sid, NOW, 1200, quote_verified=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(observe, range(2))) == ['PROFIT_TARGET', 'PROFIT_TARGET']
    reopened = IntradayRepository(repo.db_path)
    reopened.ensure_schema()
    assert reopened.observe('account-a', 'PAPER', sid, NOW, 0, quote_verified=True) == 'PROFIT_TARGET'
    with reopened.connect() as conn:
        row = conn.execute('SELECT * FROM nifty_intraday_setups').fetchone()
        assert row['status'] == 'EXIT_PENDING'  # No fabricated closure.
        assert row['exit_requested_at'] == NOW.isoformat()
        assert json.loads(row['mandate'])['effective_profit_target'] == 1200


def test_restart_after_cutoff_creates_exit_intent(registered):
    repo, sid = registered
    repo = IntradayRepository(repo.db_path)
    assert repo.observe('account-a', 'PAPER', sid, NOW.replace(hour=15)) == 'MANDATORY_TIME_EXIT'


def basket(lots):
    legs = [dict(tradingsymbol=f'NIFTY{strike}{kind}', instrument_token=i+1,
                 underlying='NIFTY', option_type=kind, strike=strike,
                 expiry='2026-12-29', lot_size=50, quantity=lots*50,
                 transaction_type=side)
            for i, (kind, strike, side) in enumerate([
                ('PE', 23700, 'BUY'), ('CE', 26300, 'BUY'),
                ('PE', 24000, 'SELL'), ('CE', 26000, 'SELL')])]
    return dict(eligible=True, mode='PAPER', strategy_type='IRON_CONDOR',
                selection={'lots': lots}, legs=legs)


@pytest.mark.parametrize('lots', [1, 2, 4, 6])
def test_four_leg_master_quantities(lots):
    ticket = basket(lots)
    result = validate_intraday_ticket(ticket, {}, NOW,
        dict(new_entries_allowed=True, regular_session_open=True), 25000, 6)
    assert result['selected_lots'] == lots
    assert all(leg['quantity'] == lots*50 for leg in ticket['legs'])


@pytest.mark.parametrize('fault', ['risk', 'cross_expiry', 'dte', 'otm', 'hedge', 'quantity', 'underlying'])
def test_ticket_rejections(fault):
    ticket = basket(2)
    if fault == 'risk': ticket['eligible'] = False
    if fault == 'cross_expiry': ticket['legs'][0]['expiry'] = '2027-01-26'
    if fault == 'dte':
        for leg in ticket['legs']: leg['expiry'] = '2026-12-01'
    if fault == 'otm': ticket['legs'][2]['strike'] = 24100
    if fault == 'hedge': ticket['legs'][0]['strike'] = 24500
    if fault == 'quantity': ticket['legs'][0]['quantity'] = 50
    if fault == 'underlying': ticket['legs'][0]['underlying'] = 'OTHER'
    with pytest.raises((ValueError, PermissionError)):
        validate_intraday_ticket(ticket, {}, NOW,
            dict(new_entries_allowed=True, regular_session_open=True), 25000, 4)


@pytest.fixture
def monitor(registered):
    from nifty_options_engine.intraday_monitor import MonitorRepository
    old, sid = registered
    repo = MonitorRepository(old.db_path)
    repo.ensure_schema()
    return repo, sid


def test_profile_controls_preserve_other_profiles_and_settings():
    from nifty_options_engine.intraday_monitor import settings_update, profile_settings, SETTINGS_KEY
    settings = {SETTINGS_KEY: {'other': {'monitor_enabled': True}}, 'unrelated': 'keep'}
    update = settings_update(settings, 'account-a', {}, 'start')
    assert update[SETTINGS_KEY]['other'] == settings[SETTINGS_KEY]['other']
    assert profile_settings(update, 'account-a')['monitor_enabled'] is True
    assert 'account-a' not in settings[SETTINGS_KEY]
    config = configuration()
    form = {k: [str(v)] for k,v in config.items()}
    form['profit_target_inr'] = ['1500']
    form['auto_entry_enabled'] = ['true']
    form['execution_mode'] = ['LIVE']
    saved = settings_update(update, 'account-a', form, 'save')
    result = profile_settings(saved, 'account-a')
    assert result['config']['profit_target_inr'] == 1500
    assert result['config']['execution_mode'] == 'PAPER'
    assert result['config']['auto_entry_enabled'] is False
    assert result['monitor_enabled'] is True


def test_monitor_interval_sticky_trigger_and_no_order_api(monitor):
    from nifty_options_engine.intraday_monitor import monitor_tick, settings_update
    repo, sid = monitor
    settings = settings_update({}, 'account-a', {}, 'start')
    calls = []
    def mark(*args):
        calls.append(args)
        return dict(estimated_total_net_pnl=1200, verified=True)
    session = {'regular_session_open': True}
    assert monitor_tick(repo, 'account-a', settings, NOW, session, mark) == 'EXIT_REQUIRED_NOT_SENT'
    assert monitor_tick(repo, 'account-a', settings, NOW+timedelta(seconds=30), session, mark) == 'BUSY_OR_ALREADY_CHECKED'
    assert len(calls) == 1
    assert monitor_tick(repo, 'account-a', settings, NOW+timedelta(seconds=60), session, mark) == 'EXIT_REQUIRED_NOT_SENT'
    assert len(calls) == 2
    assert repo.setups('account-a')[0]['exit_reason'] == 'PROFIT_TARGET'
    with repo.connect() as conn:
        assert conn.execute('SELECT count(*) FROM nifty_order_events').fetchone()[0] == 0


def test_cutoff_overrides_stopped_monitor_and_recent_scan(monitor):
    from nifty_options_engine.intraday_monitor import monitor_tick, settings_update
    repo, sid = monitor
    started = settings_update({}, 'account-a', {}, 'start')
    before = NOW.replace(hour=14, minute=39, second=50)
    session = {'regular_session_open': True}
    assert monitor_tick(repo, 'account-a', started, before, session,
                        lambda *a: {'verified': True, 'estimated_total_net_pnl': 0}) == 'MONITORING_DRY_RUN'
    def forbidden(*args):
        pytest.fail('Stopped hard-exit trigger must not need broker or AI')
    assert monitor_tick(repo, 'account-a', {}, before+timedelta(seconds=10), {}, forbidden) == 'EXIT_REQUIRED_NOT_SENT'
    assert repo.setups('account-a')[0]['exit_reason'] == 'MANDATORY_TIME_EXIT'


def test_broker_failure_preserves_time_intent_and_safe_diagnostic(monitor):
    from nifty_options_engine.intraday_monitor import monitor_tick, settings_update
    repo, sid = monitor
    def disconnected(*args):
        raise TimeoutError('secret-token-must-not-be-recorded')
    result = monitor_tick(repo, 'account-a', settings_update({}, 'account-a', {}, 'start'),
        NOW.replace(hour=15), {'regular_session_open': True}, disconnected)
    assert result == 'ERROR_DRY_RUN'
    heartbeat = repo.heartbeat('account-a')
    assert heartbeat['error_type'] == 'TimeoutError'
    assert 'secret-token' not in str(heartbeat)
    assert repo.setups('account-a')[0]['exit_reason'] == 'MANDATORY_TIME_EXIT'


def test_worker_lock_restart_recovery_and_owner_isolation(monitor):
    from nifty_options_engine.intraday_monitor import MonitorRepository
    repo, sid = monitor
    token = repo.claim('account-a', NOW)
    assert token
    reopened = MonitorRepository(repo.db_path)
    assert reopened.claim('account-a', NOW, urgent=True) is None
    assert reopened.setups('other') == []
    recovered = reopened.claim('account-a', NOW+timedelta(minutes=6))
    assert recovered and recovered != token
    repo.finish('account-a', token, NOW, 'OLD')
    assert reopened.heartbeat('account-a')['token'] == recovered


def test_monitor_stale_marks_never_trigger_profit(monitor):
    from nifty_options_engine.intraday_monitor import monitor_tick
    repo, sid = monitor
    result = monitor_tick(repo, 'account-a', {}, NOW, {'regular_session_open': True},
        lambda *a: {'verified': False, 'estimated_total_net_pnl': 50000}, force=True)
    assert result == 'MONITORING_DRY_RUN'
    assert repo.setups('account-a')[0]['exit_reason'] is None


def test_intraday_ui_is_explicit_dry_run_escapes_text_and_limits_lots(monitor):
    from nifty_options_engine.intraday_ui import render
    from nifty_options_engine.intraday_monitor import profile_settings
    repo, sid = monitor
    view = dict(settings=profile_settings({}, 'account-a'), setups=repo.setups('account-a'),
                heartbeat={'error_type':'<script>bad()</script>'})
    html = render(view, NOW, {'status':'MARKET_OPEN','new_entries_allowed':True,'regular_session_open':True}, 4)
    assert 'DRY RUN · orders are not sent' in html
    assert 'value="6" disabled' in html
    assert '&lt;script&gt;' in html and '<script>bad()' not in html
    assert '/nifty-2/intraday/start' in html and '/nifty-2/intraday/check' in html
    assert 'Automatic entry is disabled' in html


def test_app_scheduler_bridge_uses_only_read_only_kite_calls(monitor, monkeypatch):
    """Execute just the extracted function; never import the running app."""
    import ast
    import sys
    from pathlib import Path
    from types import SimpleNamespace
    from nifty_options_engine.intraday_monitor import settings_update
    import trade_protected_execution
    import execution_pair_analytics
    repo, sid = monitor
    calls = []
    class ReadOnlyClient:
        def __init__(self, **kwargs): calls.append('connect')
        def set_access_token(self, value): calls.append('authenticate')
        def quote(self, keys): calls.append('quote'); return {}
        def __getattr__(self, name): pytest.fail('Unexpected broker operation: '+name)
    monkeypatch.setitem(sys.modules, 'kiteconnect', SimpleNamespace(KiteConnect=ReadOnlyClient))
    record = dict(strategy_id=sid, mode='PAPER', state='OPEN', legs=[{
        'payload':{'tradingsymbol':'NIFTYTESTPE','product':'NRML','exchange':'NFO','transaction_type':'SELL'}, 'filled':100}])
    monkeypatch.setattr(trade_protected_execution.ProtectedExecutionRepository, 'get', lambda *a: record)
    monkeypatch.setattr(execution_pair_analytics, 'pair_pnl', lambda *a: {'reasons':[], 'estimated_total_net_pnl':1500})
    source = (Path(__file__).parents[1]/'app.py').read_text(encoding='utf-8-sig')
    start = source.index('def run_nifty_intraday_monitors(')
    end = source.index('\ndef position_close_scheduler_loop(', start)
    class Clock:
        @staticmethod
        def now(tz): return NOW
    env = dict(APP_DB_PATH=repo.db_path, datetime=Clock, INDIA_TIME_ZONE=IST,
        load_app_settings=lambda:settings_update({}, 'account-a', {}, 'start'),
        load_kite_profiles=lambda:{'account-a':{'KITE_API_KEY':'fake','KITE_ACCESS_TOKEN':'fake'}},
        logger=SimpleNamespace(warning=lambda *a: pytest.fail('Unexpected bridge error')))
    exec(compile(ast.parse(source[start:end]), '<isolated-scheduler>', 'exec'), env)
    assert env['run_nifty_intraday_monitors']()['account-a'] == 'EXIT_REQUIRED_NOT_SENT'
    assert calls == ['connect','authenticate','quote']


def test_full_page_contains_one_intraday_control_card(tmp_path, market):
    from copy import deepcopy
    from nifty_options_engine.page import page_data
    from nifty_options_engine.ui import render_page
    from nifty_options_engine.intraday_monitor import profile_settings
    selection, context, config = market
    form = {k:[str(v)] for k,v in selection.items()}
    form['structure'] = ['PE']
    data = page_data('account-a', tmp_path/'page.sqlite', config, lambda _:deepcopy(context), form)
    data['intraday'] = dict(settings=profile_settings({}, 'account-a'), heartbeat={}, setups=[])
    html = render_page(data).decode('utf-8')
    assert html.count('id="nifty-intraday"') == 1
    assert '/nifty-2/intraday/save' in html
    assert 'No intraday setups registered' in html
