"""Additional hard gates; risk scores and outward moves never override these."""
def apply_policy(basket,original=None):
    reasons=[];regime=(basket.get('readiness') or {}).get('confirmed_regime') or {}
    if basket['config']['strategy']=='IRON_CONDOR' and not regime.get('entry_allowed'):
        reasons+=regime.get('reasons') or ['Verified market regime unavailable: NO TRADE']
    advisory=list(reasons)
    widths=[]
    for side in ('PE','CE'):
        legs=[l for l in basket['legs'] if l['option_type']==side]
        if len(legs)==2:widths.append(abs(legs[0]['strike']-legs[1]['strike']))
    denominator=max(widths)*basket['legs'][0]['quantity'] if widths else 0
    credit=basket.get('gross_credit');loss=basket.get('maximum_loss');lots=basket['config']['lots']
    efficiency=100*credit/denominator if credit is not None and denominator>0 else None
    if efficiency is None or efficiency<25:
        reasons.append('Executable credit efficiency must be at least 25%')
        advisory.append(reasons[-1])
    if loss is None or loss/lots>basket['config'].get('max_loss_per_lot',10000):reasons.append('Maximum loss exceeds configured per-lot limit or is unavailable')
    if loss is None or loss>basket['config'].get('portfolio_loss_cap',60000):reasons.append('Maximum basket loss exceeds configured portfolio cap or is unavailable')
    comparison=dict(regime=regime.get('market_regime','UNKNOWN'),selection_mode=basket['config'].get('strike_selection'),
        adjustment=basket.get('trend_adjustment'),expected_move=basket.get('expected_move'),credit_efficiency_pct=efficiency,
        original={k:original.get(k) for k in ('net_credit','maximum_profit','maximum_loss','margin','breakevens')} if original else None,
        adjusted={k:basket.get(k) for k in ('net_credit','maximum_profit','maximum_loss','margin','breakevens')},
        original_strikes=[(l['side'],l['symbol']) for l in original['legs']] if original else [],
        adjusted_strikes=[(l['side'],l['symbol']) for l in basket['legs']],reasons=reasons)
    basket['reasons']=list(dict.fromkeys(basket.get('reasons',[])+reasons))
    basket['risk_eligible']=not basket['reasons'];basket['execution_enabled']=basket.get('execution_enabled',False) and basket['risk_eligible']
    comparison['decision']='REVIEW' if basket['risk_eligible'] else 'NO TRADE'
    basket['dynamic_selection']=comparison
    basket['strategy_override_reasons']=advisory
    return basket


def apply_override(basket, enabled):
    """Explicit NIFTY3 override of regime/credit-efficiency research filters only.

    Capital, loss ceilings, quotes, contracts and shared risk remain mandatory.
    Missing regime evidence is accepted as a user decision, never fabricated.
    """
    if enabled:
        allowed=set(basket.get('strategy_override_reasons', []))
        basket['overridden_strategy_reasons']=[r for r in basket.get('reasons',[]) if r in allowed]
        basket['reasons']=[r for r in basket.get('reasons',[]) if r not in allowed]
        basket['risk_eligible']=not basket['reasons']
    return basket
