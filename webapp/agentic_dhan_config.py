"""Validated, profile-specific AgenticDhan mandate settings."""
from agentic_dhan import amount

DEFAULTS=dict(roundtrip_cost_reserve_inr=500.0,day_one_target_pct=1.0,later_target_pct=2.0,loss_limit_pct=5.0,max_holding_days=5,
              final_exit_time='15:00',loss_trigger='INTRADAY',rank_basis='MAX_NET_PROFIT')


def policy(values=None):
    result={**DEFAULTS,**{k:v for k,v in (values or {}).items() if k in DEFAULTS}}
    for key in ('day_one_target_pct','later_target_pct'):
        value=amount(result[key])
        if not 0<value<=100:raise ValueError('Profit target must be greater than zero and at most 100%.')
        result[key]=float(value)
    reserve=amount(result['roundtrip_cost_reserve_inr'])
    if reserve<=0:raise ValueError('A positive round-trip cost reserve is required.')
    result['roundtrip_cost_reserve_inr']=float(reserve)
    loss=amount(result['loss_limit_pct'])
    if loss not in (5,10):raise ValueError('Loss limit must be 5% or 10%.')
    result['loss_limit_pct']=float(loss)
    days=amount(result['max_holding_days'])
    if not 1<=days<=60 or days!=int(days):raise ValueError('Holding period must be 1–60 whole trading days.')
    result['max_holding_days']=int(days)
    result.update(final_exit_time='15:00',loss_trigger='INTRADAY',rank_basis='MAX_NET_PROFIT')
    from agentic_dhan_smart_entry import settings
    result.update(settings(values))
    return result


def form_policy(form):
    from agentic_dhan_smart_entry import DEFAULTS as SMART
    values={k:(form.get('agentic_'+k) or [str(v)])[0] for k,v in DEFAULTS.items()
            if k in {'day_one_target_pct','later_target_pct','loss_limit_pct','max_holding_days','roundtrip_cost_reserve_inr'}}
    values.update({k:(form.get('agentic_'+k) or [str(v)])[0] for k,v in SMART.items() if not isinstance(v,bool)})
    values['smart_entry_enabled']=(form.get('agentic_smart_entry_enabled') or [''])[0]=='yes'
    values['smart_reversal_enabled']=(form.get('agentic_smart_reversal_enabled') or [''])[0]=='yes'
    return policy(values)
