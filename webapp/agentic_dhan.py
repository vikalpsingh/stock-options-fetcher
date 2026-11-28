"""AgenticDhan policy: no broker mutations; execution is delegated to TRADE.

Targets are total return on frozen verified capital, not daily compounded returns.
The caller supplies verified trading dates (never calendar-day holding age).
"""
from datetime import time
from decimal import Decimal, InvalidOperation
from app_time import to_ist


def amount(value):
    if isinstance(value, bool):
        raise ValueError('A finite amount is required.')
    try:
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError('A finite amount is required.')
        return result
    except (InvalidOperation, TypeError):
        raise ValueError('A finite amount is required.') from None


def choose_pair(candidates, capital_limit, target_pct=1):
    """Rank only fresh TRADE-approved pairs; retain its risk/selection decisions."""
    cap = amount(capital_limit)
    if cap <= 0:
        raise ValueError('Set a positive capital limit before starting.')
    eligible = []
    for row in candidates:
        try:
            capital = amount(row['verified_capital'])
            profit = amount(row['net_max_profit'])
            if (row.get('eligible') is not True or row.get('capital_verified') is not True
                    or row.get('fresh') is not True or row.get('protected') is not True
                    or not 0 < capital <= cap or profit < capital*amount(target_pct)/100):
                continue
            eligible.append((profit/capital, profit, str(row['candidate_id']), row))
        except (KeyError, ValueError):
            continue
    # Deterministic tie-break and no fabricated recommendation when none qualify.
    return sorted(eligible, key=lambda x: (-x[1], -x[0], x[2]))[0][3] if eligible else None


def evaluate_position(position, mark, now, trading_dates, session_open, settings=None):
    now = to_ist(now)
    result = dict(action='HOLD', reason='', target_pct=None, return_pct=None)
    if position.get('state') in {'ENTRY_PENDING','EXIT_PENDING','RECONCILIATION_REQUIRED'}:
        return dict(result, action='RECONCILE', reason='Pending execution must reconcile before any new intent.')
    if position.get('state') == 'CLOSED':
        return dict(result, action='NONE', reason='Already closed.')
    if not session_open:
        return dict(result, reason='Exchange closed; retain ownership and resume next session.')
    try:
        opened = to_ist(__import__('datetime').datetime.fromisoformat(position['opened_at'])).date()
        dates = sorted(set(trading_dates))
        if now.date() not in dates or opened not in dates:
            raise ValueError('Verified trading dates unavailable.')
        age = sum(opened <= day <= now.date() for day in dates)
        capital = amount(position['initial_capital'])
        if capital <= 0 or position.get('capital_verified') is not True:
            raise ValueError('Initial deployed capital is unverified.')
        if mark.get('verified') is not True or mark.get('fresh') is not True:
            raise ValueError('Fill-based executable P&L is unavailable or stale.')
        pnl = amount(mark['estimated_total_net_pnl'])
        roi = pnl/capital*100
        from agentic_dhan_config import policy
        cfg=policy(settings)
        target=amount(cfg['day_one_target_pct'] if age==1 else cfg['later_target_pct'])
        result.update(trading_day=age,target_pct=float(target),return_pct=float(roi))
        if roi >= target:
            return dict(result,action='CLOSE_PAIR',reason='NET_CAPITAL_PROFIT_TARGET')
        if roi <= -amount(cfg['loss_limit_pct']):
            return dict(result,action='CLOSE_PAIR',reason='INTRADAY_CAPITAL_LOSS_LIMIT')
        if age >= cfg['max_holding_days'] and now.time().replace(tzinfo=None) >= time(15,0):
            return dict(result,action='CLOSE_PAIR',reason='MAX_HOLDING_TRADING_DAYS')
        return dict(result,reason='Target not reached; carry position. Existing emergency risk controls remain authoritative.')
    except (KeyError, ValueError, TypeError) as exc:
        return dict(result,action='BLOCKED',reason=str(exc))
