"""One strict response schema for every NIFTY advisor provider."""
import math

def obj(properties):
    return dict(type='object', properties=properties, required=list(properties), additionalProperties=False)

def enum(*values):
    return dict(type='string', enum=list(values))

TEXT = {'type':'string'}
NULL_TEXT = {'type':['string','null']}
NUMBER = {'type':['number','null']}
STRINGS = {'type':'array','items':TEXT}
SPREAD = obj(dict(candidate_id=TEXT,short_symbol=TEXT,short_strike=NUMBER,
    hedge_symbol=TEXT,hedge_strike=NUMBER,expiry=TEXT,lots={'type':'integer'},
    credit_inr=NUMBER,max_loss_inr=NUMBER,margin_inr=NUMBER,estimated_cost_inr=NUMBER,
    entry_condition=TEXT,eligibility=enum('ELIGIBLE','VALIDATION_REQUIRED','REJECTED'),rejection_reasons=STRINGS))
NULL_SPREAD = {'anyOf':[SPREAD,{'type':'null'}]}
CONDOR = {'anyOf':[obj(dict(candidate_id=TEXT,pe_candidate_id=TEXT,ce_candidate_id=TEXT,
    expiry=TEXT,lots={'type':'integer'},credit_inr=NUMBER,max_loss_inr=NUMBER,margin_inr=NUMBER)),{'type':'null'}]}
SCHEMA = obj(dict(snapshot_id=TEXT,plugin_version=enum('0.1.0'),asof_ist=TEXT,decision_valid_until=TEXT,
    intraday_direction=enum('BULLISH','BEARISH','SIDEWAYS','UNCERTAIN'),
    positional_direction=enum('BULLISH','BEARISH','SIDEWAYS','UNCERTAIN'),
    trend_strength=enum('STRONG','MODERATE','WEAK','UNKNOWN'),mmi_trend_conflict={'type':'boolean'},
    market_regime=enum('BULLISH','BEARISH','RANGE_BOUND','VOLATILE','UNCERTAIN'),
    action=enum('TRADE','WAIT','NO_TRADE'),strategy=enum('BULL_PUT_SPREAD','BEAR_CALL_SPREAD','IRON_CONDOR','NONE'),
    pe_spread=NULL_SPREAD,ce_spread=NULL_SPREAD,iron_condor=CONDOR,selected_candidate_id=NULL_TEXT,
    preferred_expiry=NULL_TEXT,suggested_lots={'type':'integer'},execution_permitted={'type':'boolean'},
    data_health=enum('GOOD','DEGRADED','STALE','UNAVAILABLE','UNKNOWN'),entry_trigger=TEXT,
    invalidation_trigger=NULL_TEXT,profit_target=NUMBER,stop_loss=NUMBER,estimated_margin_inr=NUMBER,
    max_loss_inr=NUMBER,reasons=STRINGS,risk_vetoes=STRINGS,
    market_news={'type':'array','items':obj(dict(title=TEXT,source_url=TEXT,published_at=TEXT,observed_at=TEXT))},
    next_review_trigger=NULL_TEXT))

from copy import deepcopy
LEGACY_SCHEMA=deepcopy(SCHEMA)
WATCH=obj(dict(status=enum('VERIFIED_CANDIDATE','INDICATIVE_LEVELS','RULE_ONLY','UNAVAILABLE'),
    candidate_id=NULL_TEXT,directional_fit=enum('PREFERRED','CONDITIONAL','COUNTERTREND','AVOID','UNKNOWN'),
    verification=enum('BROKER_VERIFIED','HYPOTHETICAL_NOT_LISTED','NOT_VERIFIED'),
    short_strike=NUMBER,hedge_strike=NUMBER,short_symbol=NULL_TEXT,hedge_symbol=NULL_TEXT,expiry=NULL_TEXT,
    dte=NUMBER,lot_size=NUMBER,short_delta=NUMBER,hedge_delta=NUMBER,hedge_width_points=NUMBER,
    credit_inr=NUMBER,max_loss_inr=NUMBER,margin_inr=NUMBER,entry_trigger=NULL_TEXT,
    confirmation_required=NULL_TEXT,hedge_selection_rule=NULL_TEXT,invalidation=NULL_TEXT,
    calculation_rule=NULL_TEXT,reference_asof_ist=NULL_TEXT,reason=TEXT,missing_information=STRINGS,
    executable={'type':'boolean'}))
VIEW=obj(dict(daily_direction=enum('BULLISH','BEARISH','SIDEWAYS','UNCERTAIN'),
    intraday_direction=enum('BULLISH','BEARISH','SIDEWAYS','UNCONFIRMED'),
    positional_direction=enum('BULLISH','BEARISH','SIDEWAYS','UNCERTAIN'),
    next_session_bias=enum('BULLISH','BEARISH','RANGE_BOUND','MIXED','UNKNOWN'),
    confidence_label=enum('LOW','MEDIUM','HIGH','UNKNOWN'),confidence_basis=TEXT,
    prediction_horizon=TEXT,data_asof_ist=NULL_TEXT,signal_conflict={'type':'boolean'},
    base_case=NULL_TEXT,bull_case=NULL_TEXT,bear_case=NULL_TEXT,
    support_levels={'type':'array','items':{'type':'number'}},resistance_levels={'type':'array','items':{'type':'number'}},
    bullish_confirmation=NULL_TEXT,bearish_confirmation=NULL_TEXT,invalidation=NULL_TEXT,key_drivers=STRINGS,unknowns=STRINGS))
SCHEMA['properties'].update(plugin_version=enum('0.5.0'),market_view=VIEW,PE=WATCH,CE=WATCH,
    analysis_status=enum('READY','PARTIAL','UNAVAILABLE'),watchlist_status=enum('VERIFIED','INDICATIVE','RULE_ONLY','UNAVAILABLE'),
    data_issues=STRINGS)
SCHEMA['required']=list(SCHEMA['properties'])

def watch_fallback():
    return {key:('RULE_ONLY' if key=='status' else 'UNKNOWN' if key=='directional_fit' else 'NOT_VERIFIED' if key=='verification'
                 else False if key=='executable' else [] if key=='missing_information' else 'Await timestamped evidence' if key=='reason' else None)
            for key in WATCH['properties']}

def analysis_fallback():
    return dict(daily_direction='UNCERTAIN',intraday_direction='UNCONFIRMED',positional_direction='UNCERTAIN',
        next_session_bias='UNKNOWN',confidence_label='UNKNOWN',confidence_basis='Evidence unavailable',prediction_horizon='UNKNOWN',
        data_asof_ist=None,signal_conflict=False,base_case=None,bull_case=None,bear_case=None,support_levels=[],resistance_levels=[],
        bullish_confirmation=None,bearish_confirmation=None,invalidation=None,key_drivers=[],unknowns=[])

def validate_schema(value, schema=None):
    if schema is None:schema=LEGACY_SCHEMA if isinstance(value,dict) and value.get('plugin_version')=='0.1.0' else SCHEMA
    if 'anyOf' in schema:
        for choice in schema['anyOf']:
            try:
                validate_schema(value,choice)
                return
            except ValueError:
                pass
        raise ValueError('AI schema violation')
    types=schema['type'];types=types if isinstance(types,list) else [types]
    kind=('null' if value is None else 'boolean' if type(value) is bool else 'integer' if type(value) is int
          else 'number' if type(value) is float else 'string' if isinstance(value,str)
          else 'array' if isinstance(value,list) else 'object' if isinstance(value,dict) else '')
    if kind not in types and not(kind=='integer' and 'number' in types):raise ValueError('AI schema type violation')
    if kind in {'integer','number'} and not math.isfinite(value):raise ValueError('Nonfinite AI number')
    if 'enum' in schema and value not in schema['enum']:raise ValueError('AI enum violation')
    if kind=='object':
        if set(value)!=set(schema['properties']):raise ValueError('AI schema fields mismatch')
        for key,item in value.items():validate_schema(item,schema['properties'][key])
    if kind=='array':
        for item in value:validate_schema(item,schema['items'])

def fallback(snapshot, reason):
    return dict(snapshot_id=snapshot.get('snapshot_id',''),plugin_version='0.5.0',
        market_view=analysis_fallback(),PE=watch_fallback(),CE=watch_fallback(),analysis_status='UNAVAILABLE',watchlist_status='RULE_ONLY',data_issues=[reason],
        asof_ist=snapshot.get('asof_ist',''),decision_valid_until=snapshot.get('valid_until',''),
        intraday_direction='UNCERTAIN',positional_direction='UNCERTAIN',trend_strength='UNKNOWN',
        mmi_trend_conflict=False,market_regime='UNCERTAIN',action='NO_TRADE',strategy='NONE',
        pe_spread=None,ce_spread=None,iron_condor=None,selected_candidate_id=None,preferred_expiry=None,
        suggested_lots=0,execution_permitted=False,data_health='UNAVAILABLE',entry_trigger='Await verified market data',
        invalidation_trigger=None,profit_target=None,stop_loss=None,estimated_margin_inr=None,max_loss_inr=None,
        reasons=[reason],risk_vetoes=[reason],market_news=[],next_review_trigger='Refresh market data and analyze again')
