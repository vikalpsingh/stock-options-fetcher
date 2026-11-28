"""Point-in-time Smart Entry research gate. No broker mutations are permitted here.

Scores are research parameters, never probabilities. Missing evidence blocks even
when a weighted score would otherwise pass. Execution activation is deliberately
separate from this dry-run engine.
"""
from datetime import datetime, timedelta
from math import isfinite
from app_time import to_ist

DEFAULTS = dict(smart_reversal_enabled=False, smart_entry_enabled=False, smart_entry_dry_run=True,
               smart_entry_start='10:00', smart_entry_end='11:15',
               smart_entry_min_score=80., smart_entry_bull_breadth=.60,
               smart_entry_bear_breadth=.40, smart_entry_quote_age=15,
               smart_entry_holding_days=5, smart_entry_target_pct=10.)
WEIGHTS = dict(entry_confirmation=30, risk_adjusted_credit=25,
               trend_breadth=20, execution_quality=15, event_overnight=10)
MANDATORY = ('contracts', 'hedge', 'capital', 'account_loss_budget', 'events',
             'liquidity', 'slippage', 'margin', 'max_loss', 'correlation',
             'pending_orders', 'closing_handoff')


def number(value):
    if isinstance(value, bool):
        raise ValueError('Boolean is not market data.')
    value = float(value)
    if not isfinite(value):
        raise ValueError('Non-finite market data.')
    return value


def settings(values=None):
    cfg = {**DEFAULTS, **{k:v for k,v in (values or {}).items() if k in DEFAULTS}}
    if any(type(cfg[key]) is not bool for key in ('smart_entry_enabled','smart_reversal_enabled')):
        raise ValueError('Smart Entry enable flag must be boolean.')
    # No configuration switch can activate orders before execution certification.
    cfg['smart_entry_dry_run'] = True
    for key in ('smart_entry_start', 'smart_entry_end'):
        parts = str(cfg[key]).split(':')
        if len(parts) != 2 or not all(p.isdigit() for p in parts):
            raise ValueError('Entry times require HH:MM.')
        hour, minute = map(int, parts)
        if not 0 <= hour < 24 or not 0 <= minute < 60 or minute % 5:
            raise ValueError('Entry times require five-minute boundaries.')
        cfg[key] = f'{hour:02d}:{minute:02d}'
    if not '09:50' <= cfg['smart_entry_start'] <= cfg['smart_entry_end'] <= '15:00':
        raise ValueError('Invalid research entry window.')
    for key in ('smart_entry_min_score', 'smart_entry_target_pct', 'smart_entry_bull_breadth', 'smart_entry_bear_breadth'):
        cfg[key] = number(cfg[key])
    if not 0 < cfg['smart_entry_min_score'] <= 100 or not 0 < cfg['smart_entry_target_pct'] <= 100:
        raise ValueError('Score and target must be positive and at most 100.')
    if not 0 < cfg['smart_entry_bear_breadth'] < .5 < cfg['smart_entry_bull_breadth'] < 1:
        raise ValueError('Breadth thresholds must straddle 0.5.')
    for key, limit in (('smart_entry_holding_days', 5), ('smart_entry_quote_age', 60)):
        value = number(cfg[key])
        if value != int(value) or not 1 <= value <= limit:
            raise ValueError('Invalid holding period or quote age.')
        cfg[key] = int(value)
    return cfg


def phase(now, cfg):
    minute = to_ist(now).strftime('%H:%M')
    if minute < '09:30': return 'OBSERVE'
    if minute < '09:50': return 'CALCULATE'
    if minute < cfg['smart_entry_start']: return 'VALIDATE'
    if minute <= cfg['smart_entry_end']: return 'EVALUATE'
    return 'NO TRADE'


def fresh(value, now, seconds):
    try:
        return 0 <= (to_ist(now)-to_ist(datetime.fromisoformat(str(value)))).total_seconds() <= seconds
    except (TypeError, ValueError):
        return False


def decide(candidate, evidence, now, config=None):
    cfg = settings(config); now = to_ist(now); stage = phase(now, cfg)
    reasons = []
    side = candidate.get('option_type')
    if candidate.get('eligible') is not True or side not in ('CE','PE'):
        reasons.append('TRADE eligibility or option type unverified')
    if stage != 'EVALUATE': reasons.append('Entry phase: '+stage)
    if cfg['smart_reversal_enabled'] and (evidence.get('sre') or {}).get('status')!='CONFIRMED':
        reasons.append('Smart Reversal multi-timeframe confirmation missing or blocked')
    for key in MANDATORY:
        if (evidence.get('gates') or {}).get(key) is not True:
            reasons.append(key+' unverified or blocked: '+str((evidence.get('gate_reasons') or {}).get(key,'Required confirmation missing')))
    if evidence.get('dtv') != 'ALLOW': reasons.append('Daily DTV not confirmed')
    if not fresh(evidence.get('quote_at'), now, cfg['smart_entry_quote_age']):
        reasons.append('Executable quotes missing/stale')
    if not fresh(evidence.get('market_at'), now, 330):
        reasons.append('Completed intraday evidence missing/stale')
    if not fresh(evidence.get('breadth_at'), now, 60):
        reasons.append('Breadth missing/stale')
    try:
        ratio = number(evidence['breadth']); coverage = number(evidence['breadth_coverage'])
        if not 0 <= ratio <= 1 or not .8 <= coverage <= 1:
            raise ValueError('Invalid breadth coverage')
        if (side == 'CE' and ratio > cfg['smart_entry_bear_breadth']) or (side == 'PE' and ratio < cfg['smart_entry_bull_breadth']):
            reasons.append('Breadth does not confirm direction')
    except (KeyError, ValueError, TypeError): reasons.append('Breadth UNVERIFIED')
    for key in ('vwap_confirmed', 'structure_confirmed', 'opening_range_confirmed', 'trend_15m_confirmed', 'sector_confirmed', 'volatility_ok'):
        if evidence.get(key) is not True: reasons.append(key+' missing or opposing')
    try:
        adx, plus, minus = (number(evidence[k]) for k in ('adx14','plus_di','minus_di'))
        if not all(0 <= v <= 100 for v in (adx,plus,minus)):
            raise ValueError('Invalid ADX/DMI')
        if adx >= 25 and ((side == 'CE' and plus >= minus) or (side == 'PE' and minus >= plus)):
            reasons.append('Strong opposing intraday momentum')
    except (KeyError, ValueError, TypeError): reasons.append('ADX/DMI UNVERIFIED')
    try:
        capital, profit, loss = (number(evidence[k]) for k in ('required_margin','potential_net_credit','max_loss'))
        if min(capital,profit,loss) <= 0: raise ValueError('Invalid spread economics')
        if profit < capital*cfg['smart_entry_target_pct']/100:
            reasons.append('TARGET UNREACHABLE')
    except (KeyError, ValueError, TypeError): reasons.append('Spread economics UNVERIFIED')
    score = 0.
    for key, weight in WEIGHTS.items():
        try:
            value = number((evidence.get('scores') or {})[key])
            if not 0 <= value <= 100: raise ValueError('Invalid score')
            score += weight*value/100
        except (KeyError, ValueError, TypeError): reasons.append(key+' score UNVERIFIED')
    if score < cfg['smart_entry_min_score']: reasons.append('Below minimum research score')
    end = now.replace(hour=int(cfg['smart_entry_end'][:2]), minute=int(cfg['smart_entry_end'][3:]), second=0,microsecond=0)
    next_at = now.replace(second=0,microsecond=0)+timedelta(minutes=5-now.minute%5)
    return dict(decision='NO TRADE' if stage=='NO TRADE' else ('WAIT' if reasons else 'READY'),
                phase=stage, score=round(score,2), reasons=reasons, symbol=candidate.get('symbol'),
                option_type=side, contract=candidate.get('contract'), sector=evidence.get('sector'),
                asof=now.isoformat(), next_evaluation=next_at.isoformat() if next_at<=end else None,
                dry_run=True, holding_days=cfg['smart_entry_holding_days'], evidence=evidence)


def select(results):
    """One candidate, deterministic ranking; premium alone never determines entry."""
    return sorted(results, key=lambda r:(r['decision']!='READY',-r['score'],str(r.get('contract'))))[0] if results else None
