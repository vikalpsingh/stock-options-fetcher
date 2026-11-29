"""NIFTY3-only capital control. No cash/opening balance fallback or summation."""
from math import isfinite


def finite(value):
    if isinstance(value,bool):return None
    try:value=float(value)
    except (TypeError,ValueError):return None
    return value if isfinite(value) else None


def assess(required_margin,maximum_loss,available_margin,available_funds):
    required,loss,margin,funds=map(finite,(required_margin,maximum_loss,available_margin,available_funds))
    limit=margin*.5 if margin is not None and margin>0 else None
    reasons=[]
    if limit is None:reasons.append('Kite available margin is unavailable or non-positive')
    if required is None or required<=0:reasons.append('Verified required basket margin is unavailable')
    elif limit is not None and required>limit:reasons.append('Basket margin exceeds 50% of Kite available margin')
    if funds is None or funds<=0:reasons.append('Kite available live funds are unavailable or non-positive')
    if loss is None or loss<0:reasons.append('Maximum theoretical basket loss is unavailable')
    elif funds is not None and loss>=funds:reasons.append('Maximum theoretical loss must be strictly below available funds')
    return dict(allowed=not reasons,reasons=reasons,available_margin=margin,available_funds=funds,
        required_margin=required,maximum_loss=loss,margin_limit=limit,
        source='Kite equity.net / equity.available.live_balance')
