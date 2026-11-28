"""Intraday policy and durable setup intents; no broker calls or scheduler activation.

Legs, orders and fills remain owned by NiftyStrategyRepository. This extension
stores only frozen intraday mandates and observations. An exit intent is NOT a
filled order, and cannot mark a strategy CLOSED.
"""
from copy import deepcopy
from datetime import datetime, time
import json
import math
from zoneinfo import ZoneInfo

from .ledger import NiftyStrategyRepository

IST = ZoneInfo('Asia/Kolkata')
DEFAULTS = {
    'enabled': True, 'execution_mode': 'PAPER', 'entry_mode': 'MANUAL',
    'auto_entry_enabled': False, 'auto_exit_enabled': True,
    'entry_start_ist': '10:00', 'entry_end_ist': '11:30',
    'hard_exit_ist': '14:40', 'allowed_lots': [1, 2, 4, 6],
    'default_lots': 1, 'profit_target_inr': 1200, 'loss_trigger_inr': 2450,
    'target_scaling_mode': 'PER_SETUP', 'scheduler_interval_seconds': 60,
    'max_trades_per_day': 2, 'max_consecutive_losses': 2,
    'min_expiry_dte': 21, 'min_otm_points': 1000, 'min_otm_pct': 4.0,
    'allow_naked_options': False, 'allow_overnight': False,
    'entry_execution_policy': 'HEDGE_FIRST', 'exit_execution_policy': 'SHORT_FIRST',
}


def ist(now):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError('An aware clock is required')
    return now.astimezone(IST)


def positive(value):
    if isinstance(value, bool):
        raise ValueError('A positive finite number is required')
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError('A positive finite number is required')
    return number


def configuration(values=None):
    values = values or {}
    if set(values) - set(DEFAULTS):
        raise ValueError('Unknown intraday configuration')
    result = {**deepcopy(DEFAULTS), **values}
    # Until the execution worker is integrated, configuration cannot activate it.
    if result['auto_entry_enabled'] is not False:
        raise ValueError('Automatic intraday entry is not available')
    for key in ('allow_naked_options', 'allow_overnight', 'allowed_lots',
                'entry_execution_policy', 'exit_execution_policy', 'scheduler_interval_seconds'):
        if result[key] != DEFAULTS[key]:
            raise ValueError('Unsupported execution policy: ' + key)
    for key in ('enabled', 'auto_entry_enabled', 'auto_exit_enabled'):
        if not isinstance(result[key], bool):
            raise ValueError('Boolean required: ' + key)
    if result['execution_mode'] not in {'PAPER', 'LIVE'} or result['entry_mode'] != 'MANUAL':
        raise ValueError('Invalid execution mode')
    if result['target_scaling_mode'] not in {'PER_SETUP', 'PER_LOT'}:
        raise ValueError('Invalid target scaling')
    for key in ('profit_target_inr', 'loss_trigger_inr', 'min_otm_points', 'min_otm_pct'):
        result[key] = positive(result[key])
    for key in ('max_trades_per_day', 'max_consecutive_losses', 'min_expiry_dte', 'default_lots'):
        value = positive(result[key])
        if value != int(value):
            raise ValueError('Whole number required: ' + key)
        result[key] = int(value)
    if result['default_lots'] not in result['allowed_lots']:
        raise ValueError('Unsupported default lots')
    start, end, cutoff = (time.fromisoformat(result[k]) for k in
                          ('entry_start_ist', 'entry_end_ist', 'hard_exit_ist'))
    if any(t.tzinfo or t.second or t.microsecond for t in (start, end, cutoff)):
        raise ValueError('Use local HH:MM times')
    if not time(9, 15) <= start < end < cutoff <= time(14, 40):
        raise ValueError('Entry window must precede the approved 14:40 cutoff')
    return result


def frozen_mandate(config, lots, now, maximum_lots):
    config = configuration(config)
    now = ist(now)
    if isinstance(lots, bool) or lots not in config['allowed_lots'] or lots > positive(maximum_lots):
        raise ValueError('Lots exceed the permitted selection or existing risk limit')
    scale = lots if config['target_scaling_mode'] == 'PER_LOT' else 1
    return {
        'selected_lots': lots, 'trade_date': now.date().isoformat(),
        'effective_profit_target': config['profit_target_inr'] * scale,
        'effective_loss_trigger': config['loss_trigger_inr'] * scale,
        'hard_exit_timestamp': datetime.combine(now.date(), time.fromisoformat(config['hard_exit_ist']), IST).isoformat(),
        'config': config,
    }


def entry_timing(config, now, session):
    config = configuration(config)
    clock = ist(now).time()
    if clock >= time.fromisoformat(config['hard_exit_ist']):
        return 'EXIT_MODE'
    if not config['enabled'] or not session.get('new_entries_allowed') or not session.get('regular_session_open'):
        return 'ENTRY_BLOCKED'
    if not time.fromisoformat(config['entry_start_ist']) <= clock < time.fromisoformat(config['entry_end_ist']):
        return 'OUTSIDE_ENTRY_WINDOW'
    return 'TIMING_ALLOWED'  # This is not risk approval.


def validate_intraday_ticket(ticket, config, now, session, spot, maximum_lots):
    """Additional intraday restrictions on an already approved existing ticket.

    This does not rerun or replace the existing liquidity/margin/risk engine.
    Both OTM thresholds apply to shorts. Protective legs must be further OTM.
    """
    config = configuration(config)
    now = ist(now)
    if entry_timing(config, now, session) != 'TIMING_ALLOWED':
        raise PermissionError('Intraday entry timing is blocked')
    if ticket.get('eligible') is not True:
        raise PermissionError('Existing ticket risk checks must pass')
    lots = int(ticket['selection']['lots'])
    mandate = frozen_mandate(config, lots, now, maximum_lots)
    if ticket.get('mode') != config['execution_mode']:
        raise PermissionError('Ticket mode differs from intraday configuration')
    legs = ticket.get('legs') or []
    expected = {'PE', 'CE'} if ticket.get('strategy_type') == 'IRON_CONDOR' else (
        {'PE'} if ticket.get('strategy_type') == 'BULL_PUT_SPREAD' else
        {'CE'} if ticket.get('strategy_type') == 'BEAR_CALL_SPREAD' else set())
    if not expected or len(legs) != len(expected) * 2:
        raise ValueError('A complete verified two- or four-leg basket is required')
    expiries = {str(leg['expiry'])[:10] for leg in legs}
    if len(expiries) != 1:
        raise ValueError('Cross-expiry baskets are not supported')
    expiry = datetime.fromisoformat(next(iter(expiries))).date()
    if (expiry - now.date()).days < config['min_expiry_dte']:
        raise PermissionError('Expiry is inside the minimum intraday DTE')
    spot = positive(spot)
    distance = max(config['min_otm_points'], spot * config['min_otm_pct'] / 100)
    for leg in legs:
        if (not leg.get('instrument_token') or not leg.get('tradingsymbol')
                or str(leg.get('underlying') or leg.get('name')) != 'NIFTY'
                or positive(leg['quantity']) != lots * positive(leg['lot_size'])):
            raise ValueError('Verified NIFTY metadata and exact quantities are required')
    for kind in expected:
        typed = [leg for leg in legs if (leg.get('option_type') or leg.get('instrument_type')) == kind]
        shorts = [leg for leg in typed if leg.get('transaction_type') == 'SELL']
        hedges = [leg for leg in typed if leg.get('transaction_type') == 'BUY']
        if len(shorts) != 1 or len(hedges) != 1:
            raise ValueError('Each selected wing needs exactly one short and protective hedge')
        short, hedge = shorts[0], hedges[0]
        direction = 1 if kind == 'CE' else -1
        if direction * (positive(short['strike']) - spot) < distance:
            raise PermissionError('Short must satisfy both point and percentage OTM limits')
        if direction * (positive(hedge['strike']) - positive(short['strike'])) <= 0 or hedge['quantity'] != short['quantity']:
            raise ValueError('Matched further-OTM protection is required')
    return mandate


def exit_reason(mandate, now, verified_net_pnl=None, *, quote_verified=False, emergency=False):
    """Time/risk exits do not depend on quote availability, AI or entry flags.

    Prices still require validation at submission. A stop is a trigger, never
    a guaranteed realised loss. The caller supplies complete net liquidation
    P&L from the existing fill-based analytics, not a sum of broker LTP P&Ls.
    """
    if ist(now) >= ist(datetime.fromisoformat(mandate['hard_exit_timestamp'])):
        return 'MANDATORY_TIME_EXIT'
    if emergency:
        return 'RISK_EXIT'
    if not mandate['config']['auto_exit_enabled'] or not quote_verified:
        return None
    if verified_net_pnl is None or isinstance(verified_net_pnl, bool):
        return None
    pnl = float(verified_net_pnl)
    if not math.isfinite(pnl):
        return None
    if pnl <= -mandate['effective_loss_trigger']:
        return 'STOP_LOSS'
    if pnl >= mandate['effective_profit_target']:
        return 'PROFIT_TARGET'
    return None


class IntradayRepository(NiftyStrategyRepository):
    def ensure_schema(self):
        super().ensure_schema()
        with self.connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS nifty_intraday_setups (
                    strategy_id TEXT PRIMARY KEY REFERENCES nifty_strategies(strategy_id),
                    execution_id TEXT UNIQUE NOT NULL,
                    mandate TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'VALIDATED',
                    exit_reason TEXT,
                    exit_requested_at TEXT
                );
                CREATE TABLE IF NOT EXISTS nifty_intraday_observations (
                    id INTEGER PRIMARY KEY,
                    strategy_id TEXT NOT NULL REFERENCES nifty_intraday_setups(strategy_id),
                    checked_at TEXT NOT NULL,
                    net_pnl REAL,
                    quote_verified INTEGER NOT NULL,
                    decision TEXT
                );
            ''')

    def register(self, account, strategy_id, execution_id, config, lots, now, maximum_lots):
        """Link a persisted review before any orders; never create synthetic fills."""
        mandate = frozen_mandate(config, lots, now, maximum_lots)
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            strategy = conn.execute('SELECT * FROM nifty_strategies WHERE strategy_id=? AND account_id=?',
                                    (strategy_id, account)).fetchone()
            if not strategy or strategy['mode'] != mandate['config']['execution_mode'] or strategy['request_key'] != execution_id:
                raise ValueError('Execution, strategy, account and mode must match')
            legs = conn.execute('SELECT quantity,metadata FROM nifty_strategy_legs WHERE strategy_id=?', (strategy_id,)).fetchall()
            if not legs or any(row['quantity'] != lots * positive(json.loads(row['metadata'])['lot_size']) for row in legs):
                raise ValueError('Selected lots differ from registered quantities')
            prior = conn.execute('SELECT * FROM nifty_intraday_setups WHERE strategy_id=?', (strategy_id,)).fetchone()
            if prior:
                if prior['execution_id'] != execution_id or json.loads(prior['mandate']) != mandate:
                    raise ValueError('Intraday mandate is frozen; use an audited amendment')
                return strategy_id
            conn.execute('INSERT INTO nifty_intraday_setups(strategy_id,execution_id,mandate) VALUES (?,?,?)',
                         (strategy_id, execution_id, json.dumps(mandate, sort_keys=True)))
        return strategy_id

    def observe(self, account, mode, strategy_id, now, net_pnl=None, *, quote_verified=False, emergency=False):
        """Atomically persist a sticky exit intent. No broker action is performed."""
        stamp = ist(now).isoformat()
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('''SELECT i.* FROM nifty_intraday_setups i
                JOIN nifty_strategies s USING(strategy_id)
                WHERE i.strategy_id=? AND s.account_id=? AND s.mode=?''', (strategy_id, account, mode)).fetchone()
            if not row:
                raise ValueError('Owned intraday setup not found')
            if row['status'] == 'CLOSED':
                return None
            reason = row['exit_reason'] or exit_reason(json.loads(row['mandate']), now, net_pnl,
                                                       quote_verified=quote_verified, emergency=emergency)
            pnl = None if net_pnl is None or isinstance(net_pnl, bool) else float(net_pnl)
            if pnl is not None and not math.isfinite(pnl):
                pnl = None
            conn.execute('INSERT INTO nifty_intraday_observations(strategy_id,checked_at,net_pnl,quote_verified,decision) VALUES (?,?,?,?,?)',
                         (strategy_id, stamp, pnl, bool(quote_verified), reason))
            if reason and not row['exit_reason']:
                conn.execute("UPDATE nifty_intraday_setups SET status='EXIT_PENDING',exit_reason=?,exit_requested_at=? WHERE strategy_id=?",
                             (reason, stamp, strategy_id))
            return reason
