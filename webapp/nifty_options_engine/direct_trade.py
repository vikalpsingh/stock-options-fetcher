"""Shared directional gate for the explicit NIFTY TRADE shortcut."""
from .directional_trend import timestamp


def allowed(context, side):
    if side not in {'PE', 'CE'}:
        return False
    data = context.get('dtv') or {}
    try:
        return (data.get(side.lower()+'_status') == 'ALLOW'
                and timestamp(data['calculated_at']) <= timestamp(context['now'])
                <= timestamp(data['valid_until']))
    except (KeyError, ValueError, TypeError):
        return False


def button(context, side):
    if side not in {'PE', 'CE'}:
        raise ValueError('Invalid pair side')
    disabled = '' if allowed(context, side) else ' disabled'
    return (f'<button type="submit" formaction="/nifty-2/review" name="direct_trade" '
            f'value="{side}"{disabled} title="Requires fresh {side} SELL ALLOW">TRADE</button>')
