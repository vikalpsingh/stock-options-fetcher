"""Reuse NIFTY2 decisions; no second indicator feed or broker calls."""
from datetime import timedelta
from app_time import to_ist


def suggestion(dtv, session, now):
    dtv, session = dtv or {}, session or {}
    result = dict(regime=dtv.get('daily_regime') or dtv.get('market_regime') or 'UNKNOWN',
                  pe_status='BLOCK', ce_status='BLOCK', strategy='WAIT',
                  reason='Fresh NIFTY2 direction and an open exchange session are required.')
    try:
        from nifty_options_engine.directional_trend import timestamp
        stamp = timestamp(dtv['calculated_at'])
        fresh = timedelta(0) <= to_ist(now)-stamp <= timedelta(minutes=5)
        if dtv.get('valid_until'):
            fresh = fresh and to_ist(now) <= timestamp(dtv['valid_until'])
        if dtv.get('freshness'):
            fresh = fresh and dtv['freshness'].get('status') == 'FRESH'
    except (KeyError, ValueError, TypeError):
        fresh = False
    if not fresh or not session.get('new_entries_allowed') or result['regime'] in {'UNKNOWN', 'DISABLED'}:
        return result
    pe, ce = dtv.get('pe_status') == 'ALLOW', dtv.get('ce_status') == 'ALLOW'
    result.update(pe_status='ALLOW' if pe else 'BLOCK', ce_status='ALLOW' if ce else 'BLOCK',
                  strategy='IRON_CONDOR' if pe and ce else 'BULL_PUT_SPREAD' if pe else 'BEAR_CALL_SPREAD' if ce else 'WAIT',
                  reason='NIFTY2 side permissions reused. Review a hedged candidate; POP, loss, liquidity and final broker checks still apply.')
    return result
