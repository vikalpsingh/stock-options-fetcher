"""Read-only evidence and replay, with no access to order adapters."""
import json
from datetime import datetime, timedelta
from typing import Literal
from nifty3.performance import summary
from nifty_options_engine.directional_trend import timestamp
from .engine import require, liquidation
from .market import finite


def advise(facts,advisor,clock):
    from pydantic import BaseModel, ConfigDict
    class Advice(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        underlying: Literal['BANKNIFTY','NIFTY']
        recommended_strategy: Literal['BULL_PUT_CREDIT_SPREAD','BEAR_CALL_CREDIT_SPREAD','IRON_CONDOR','NO_TRADE']
        selected_candidate_id: str|None
        reasons: list[str]
        entry_conditions: list[str]
        invalidation_conditions: list[str]
        risk_vetoes: list[str]
        execution_permitted: Literal[False]
    require(advisor is not None,'Configure OpenAI in Kite Setup.')
    safe=dict(facts,positions=[{k:p[k] for k in ('strike','expiry','qty','kind')} for p in facts['positions']])
    schema=Advice.model_json_schema()
    for prop in schema['properties'].values():
        if 'const' in prop:
            prop['enum']=[prop.pop('const')]
    text=advisor('Review this '+facts.get('underlying','BANKNIFTY')+' research snapshot. Respect all blocks. Choose only an eligible ID '
                 'or NO_TRADE with null ID. Give conditional PE and CE guidance if missing evidence. '
                 'Never construct order symbols, invent facts or authorize execution.',json.dumps(safe),schema)
    answer=Advice.model_validate_json(text).model_dump()
    require(answer['underlying']==facts.get('underlying','BANKNIFTY'),'Wrong advisory underlying')
    if answer['recommended_strategy']=='NO_TRADE':
        require(answer['selected_candidate_id'] is None,'Invalid NO_TRADE advisory')
    else:
        require(any(c['eligible'] and c['id']==answer['selected_candidate_id'] and
                    c['strategy_type']==answer['recommended_strategy'] for c in facts['candidates']),
                'GPT selected a blocked or unknown candidate.')
    expires=timestamp(facts['asof'])+timedelta(seconds=60)
    require(clock()<expires,'GPT snapshot expired. Refresh.')
    return dict(answer,asof_ist=facts['asof'],valid_until=expires.isoformat())


def replay(samples):
    """Replay recorded, disjoint basket decisions against timestamped depth.
    Each record represents an already frozen historical selection, never spot-only data.
    """
    require(isinstance(samples,list) and 3<=len(samples)<=1000,'Provide 3–1000 historical basket samples.')
    grouped={}
    for item in samples:
        strategy=item['strategy']
        require(strategy in ('PE','CE','BOTH','NIFTY_BASELINE'),'Unknown strategy.')
        start,end=timestamp(item['entry']),timestamp(item['exit'])
        require(timestamp(item['decision'])<=start<end,'Decision or quote timeline invalid.')
        legs=item['legs']
        require(2<=len(legs)<=4 and len({r['symbol'] for r in legs})==len(legs),'Missing historical legs')
        gross=0
        for r in legs:
            qty=r['quantity']
            require(type(qty) is int and qty,'Signed quantity required')
            opening=liquidation(r['entry_quote'],-qty,start)
            closing=liquidation(r['exit_quote'],qty,end)
            require(opening is not None and closing is not None,'Missing historical option depth.')
            gross+=opening+closing
        fees=finite(item['charges'])
        slip=finite(item['slippage'])
        require(fees is not None and fees>0 and slip is not None and slip>=0,'All charges and slippage required.')
        grouped.setdefault(strategy,[]).append(dict(start=start,end=end,net=gross-fees-slip,
                                                    gross=gross,fees=fees+slip,slippage=slip))
    results={}
    for strategy,rows in grouped.items():
        rows.sort(key=lambda r:r['start'])
        require(all(a['end']<=b['start'] for a,b in zip(rows,rows[1:])),'Overlapping samples in a strategy.')
        cut=len(rows)*2//3
        results[strategy]=dict(development=summary(rows[:cut]),held_out=summary(rows[cut:]))
    return results

