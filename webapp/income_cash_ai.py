"""Optional AI notes: facts only; Python retains ranking and execution authority."""
import json
PROMPT="""You are a cautious Indian stock-option income research reviewer. Review only the supplied opaque candidate IDs and verified facts for the user's selected F&O universe. Rank up to five distinct stocks for cash-secured PE income, prioritizing durable ownership quality, reasonable acquisition valuation, confirmed stabilization, downside scenario loss and liquidity before net expected premium. Expected premium is one lot at the supplied executable bid less estimated costs, not a guaranteed return. Never invent current financials, recent results, contracts, prices, expiry, Greeks, probabilities or evidence. Explain ownership_case, key_risk and invalidation for each selected ID. Explicitly state missing financial/event evidence and supplied eligibility blockers. A blocked candidate may only be described as RESEARCH, never an eligible trade or instruction to sell. Return fewer or none if evidence is weak. No user balances or accounts are provided. Python alone decides eligibility, exact contracts, cash sizing and execution permission."""
SCHEMA={'type':'object','additionalProperties':False,'required':['reviews'],'properties':{'reviews':{'type':'array','maxItems':5,'items':{'type':'object','additionalProperties':False,'required':['id','ownership_case','key_risk','invalidation'],'properties':{k:{'type':'string'} for k in ['id','ownership_case','key_risk','invalidation']}}}}}
def review(candidates,call):
    facts=[{k:r.get(k) for k in ('id','symbol','expiry','dte','otm','delta','yield_pct','sector','timestamp','verified_facts','eligible','reasons','net','bid','ask','lot','assignment','maximum_loss','scenario20','scenario35','effective_entry')} for r in candidates]
    try:
        result=call(PROMPT,json.dumps(facts,default=str),SCHEMA)
        parsed=json.loads(result)
        if set(parsed)!={'reviews'} or not isinstance(parsed['reviews'],list) or len(parsed['reviews'])>5:raise ValueError()
        ids={r['id'] for r in candidates};seen=set()
        for r in parsed['reviews']:
            if set(r)!={'id','ownership_case','key_risk','invalidation'} or r['id'] not in ids or r['id'] in seen or not all(isinstance(v,str) for v in r.values()):raise ValueError()
            seen.add(r['id'])
        return parsed['reviews'],'OpenAI review received. Display order reflects validated IDs; Python eligibility and funding checks remain authoritative.'
    except Exception as exc:return [],'OpenAI review unavailable ('+type(exc).__name__+'); check server API/model settings. deterministic results retained.'
