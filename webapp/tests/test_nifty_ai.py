import json
from copy import deepcopy
from datetime import datetime,timedelta
from unittest.mock import Mock
import pytest
from nifty_options_engine.ai_contract import fallback,validate_schema
from nifty_options_engine.ai_advisor import AdvisorStore,NiftyOptionsAdvisor,validate_decision,public_result
from nifty_options_engine.ai_snapshot import build_nifty_ai_snapshot
from nifty_options_engine.ai_ui import render

NOW=datetime.fromisoformat('2026-11-27T10:00:00+05:30')


def fixture(side='PE'):
    short=25000 if side=='PE' else 27000;hedge=short+(-300 if side=='PE' else 300)
    candidate=dict(candidate_id='pair',strategy='BULL_PUT_SPREAD' if side=='PE' else 'BEAR_CALL_SPREAD',
        expiry='2026-12-29',lots=2,credit_inr=5000,max_loss_inr=34500,margin_inr=50000,estimated_cost_inr=500,
        eligible=True,risk_vetoes=[],quote_timestamps=[NOW.isoformat(),NOW.isoformat()],legs=[dict(tradingsymbol='NIFTY'+str(strike)+side,strike=strike,transaction_type=action)
        for strike,action in ((short,'SELL'),(hedge,'BUY'))])
    snapshot=dict(snapshot_id='test',asof_ist=NOW.isoformat(),valid_until=(NOW+timedelta(seconds=30)).isoformat(),
                  mode='PAPER',risk_vetoes=[],candidates=[candidate],market_news=[],market={'spot_timestamp':NOW.isoformat()})
    result=fallback(snapshot,'test');result.update(action='TRADE',strategy=candidate['strategy'],reasons=[],risk_vetoes=[],
        execution_permitted=True,preferred_expiry=candidate['expiry'],suggested_lots=2,selected_candidate_id='pair',
        estimated_margin_inr=50000,max_loss_inr=34500,data_health='GOOD')
    result[side.lower()+'_spread']=dict(candidate_id='pair',short_symbol=candidate['legs'][0]['tradingsymbol'],short_strike=short,
        hedge_symbol=candidate['legs'][1]['tradingsymbol'],hedge_strike=hedge,expiry=candidate['expiry'],lots=2,
        credit_inr=5000,max_loss_inr=34500,margin_inr=50000,estimated_cost_inr=500,entry_condition='Confirm retest',
        eligibility='ELIGIBLE',rejection_reasons=[])
    return snapshot,result


@pytest.mark.parametrize('side',['PE','CE'])
def test_exact_candidate_may_enter_existing_preview(side):
    snapshot,result=fixture(side)
    assert validate_decision(result,snapshot,NOW)['execution_permitted']


@pytest.mark.parametrize('fault',['id','expiry','symbol','strike','lots','financial','extra','snapshot','news','boolean'])
def test_invented_or_invalid_output_rejected(fault):
    snapshot,result=fixture()
    if fault=='id':result['selected_candidate_id']='invented'
    if fault=='expiry':result['pe_spread']['expiry']='2027-01-01'
    if fault=='symbol':result['pe_spread']['hedge_symbol']='OTHER'
    if fault=='strike':result['pe_spread']['short_strike']=1
    if fault=='lots':result['suggested_lots']=4
    if fault=='financial':result['max_loss_inr']=1
    if fault=='extra':result['html']='<script>'
    if fault=='snapshot':result['snapshot_id']='old'
    if fault=='news':result['market_news']=[dict(title='Buy now',source_url='https://example.org',published_at='now',observed_at='now')]
    if fault=='boolean':result['suggested_lots']=True
    with pytest.raises(ValueError):validate_decision(result,snapshot,NOW)


@pytest.mark.parametrize('reason',['Stale spot','Monthly cap','Bullish CE veto','Unreconciled positions','Margin insufficient'])
def test_hard_veto_beats_ai_trade(reason):
    snapshot,result=fixture();snapshot['risk_vetoes']=[reason]
    answer=validate_decision(result,snapshot,NOW)
    assert answer['action']=='WAIT' and answer['suggested_lots']==0 and not answer['execution_permitted']


def test_expiry_and_model_veto():
    snapshot,result=fixture()
    assert not validate_decision(deepcopy(result),snapshot,NOW+timedelta(seconds=31))['execution_permitted']
    result['risk_vetoes']=['Event unknown']
    assert not validate_decision(result,snapshot,NOW)['execution_permitted']


def test_quotes_can_expire_before_decision_ttl():
    snapshot,result=fixture()
    answer=validate_decision(result,snapshot,NOW+timedelta(seconds=16))
    assert not answer['execution_permitted'] and answer['suggested_lots']==0


def test_condor_checks_exact_combined_candidate():
    snapshot,result=fixture();other,ce=fixture('CE')
    other['candidates'][0]['candidate_id']='ce';ce['ce_spread']['candidate_id']='ce'
    snapshot['candidates'].append(other['candidates'][0])
    combined=deepcopy(snapshot['candidates'][0]);combined.update(candidate_id='ic',strategy='IRON_CONDOR',
        legs=snapshot['candidates'][0]['legs']+snapshot['candidates'][1]['legs'],credit_inr=10000,max_loss_inr=29500,margin_inr=60000)
    snapshot['candidates'].append(combined)
    result.update(strategy='IRON_CONDOR',selected_candidate_id='ic',ce_spread=ce['ce_spread'],
        max_loss_inr=29500,estimated_margin_inr=60000,iron_condor=dict(candidate_id='ic',pe_candidate_id='pair',
        ce_candidate_id='ce',expiry=combined['expiry'],lots=2,credit_inr=10000,max_loss_inr=29500,margin_inr=60000))
    assert validate_decision(result,snapshot,NOW)['execution_permitted']
    result['iron_condor']['max_loss_inr']=69000
    with pytest.raises(ValueError):validate_decision(result,snapshot,NOW)


def response(result,status='completed'):
    return dict(status=status,output=[dict(content=[dict(type='output_text',text=json.dumps(result))])],usage={'total_tokens':100})


def test_provider_pinned_skill_and_dedup_isolation(tmp_path):
    snapshot,result=fixture();transport=Mock(return_value=response(result));store=AdvisorStore(tmp_path/'ai.db')
    advisor=NiftyOptionsAdvisor(transport,{'OPENAI_API_KEY':'synthetic'})
    first=advisor.analyze(store,'a',snapshot,{},NOW)
    second=advisor.analyze(store,'a',snapshot,{},NOW)
    assert first['id']==second['id'] and transport.call_count==1
    assert first['status']=='COMPLETE' and len(first['metadata']['checksum'])==64
    assert 'NIFTYOptions decision workflow' in transport.call_args.args[2]
    assert 'NIFTYOptions decision workflow v0.5.0' in transport.call_args.args[2]
    assert first['metadata']['plugin_version']=='0.5.0'
    assert first['decision']['plugin_version']=='0.5.0'
    assert store.latest('b','PAPER') is None and store.latest('a','LIVE') is None
    with pytest.raises(PermissionError):store.get('b',first['id'])
    assert not public_result(store.get('a',first['id']),NOW+timedelta(seconds=31))['decision']['execution_permitted']


@pytest.mark.parametrize('failure',['missing_key','plugin','incomplete','refusal','timeout','bad_json'])
def test_unavailable_does_not_leak_errors_or_claim_connection(tmp_path,failure):
    snapshot,result=fixture();env={'OPENAI_API_KEY':'synthetic'};transport=Mock(return_value=response(result))
    if failure=='missing_key':env={}
    if failure=='plugin':env['NIFTY_AI_BACKEND']='AGENTS_PLUGIN'
    if failure=='incomplete':transport.return_value=response(result,'incomplete')
    if failure=='refusal':transport.return_value=dict(status='completed',output=[dict(content=[dict(type='refusal')])])
    if failure=='timeout':transport.side_effect=TimeoutError('secret-in-sdk-exception')
    if failure=='bad_json':transport.return_value=dict(status='completed',output=[dict(content=[dict(type='output_text',text='invalid')])])
    answer=NiftyOptionsAdvisor(transport,env).analyze(AdvisorStore(tmp_path/'ai.db'),'a',snapshot,{},NOW)
    assert answer['status']=='AI_UNAVAILABLE' and not answer['decision']['execution_permitted']
    assert 'secret-in-sdk-exception' not in json.dumps(answer)
    if failure in {'missing_key','plugin'}:transport.assert_not_called()


def test_snapshot_allowlist_and_missing_evidence(tmp_path):
    from test_nifty_ticket_service import market
    from nifty_options_engine.page import page_data
    selection,context,config=market.__wrapped__()
    context['api_secret']='must-not-export';context['session_fingerprint']='must-not-export'
    data=page_data('a',tmp_path/'page.db',config,lambda _:deepcopy(context),{})
    snapshot,_=build_nifty_ai_snapshot(data,context['now'],margin_estimator=lambda _:dict(initial={'total':1000},final={'total':1000}))
    assert 'must-not-export' not in json.dumps(snapshot)
    assert snapshot['risk_vetoes'] and all(not c['eligible'] for c in snapshot['candidates'])
    assert snapshot['market_news']==[]


def test_card_has_required_rows_and_no_ai_html_insertion():
    html=render({'mode':'PAPER','lots':'2'})
    for label in ['Current NIFTY-Positions decision','Intraday direction','Positional direction','PE spread to monitor',
                  'CE spread to monitor','Preferred expiry','Trade size now','Entry trigger']:
        assert label in html
    assert 'innerHTML' not in html and 'textContent' in html


@pytest.mark.parametrize('version',['0.1.0','0.2.0','0.2.1','0.3.0','0.4.0'])
def test_old_analysis_retained_but_never_reapproved(version):
    snapshot,result=fixture()
    result['plugin_version']=version
    result['market_view']['daily_direction']='BULLISH'
    row=dict(id='old',status='COMPLETE',snapshot=json.dumps(snapshot),result=json.dumps(result),metadata='{}')
    public=public_result(row,NOW)
    assert public['decision']['market_view']['daily_direction']=='BULLISH'
    assert public['execution_approval']=='BLOCKED'
    assert public['decision']['suggested_lots']==0
    assert not public['decision']['execution_permitted']


def test_v050_indicative_levels_without_atr_are_watch_only():
    snapshot,result=fixture()
    snapshot['market']['spot']=26000
    result.update(action='WAIT',execution_permitted=False,suggested_lots=0)
    result['PE'].update(status='INDICATIVE_LEVELS',short_strike=24900,hedge_strike=24600,
        verification='HYPOTHETICAL_NOT_LISTED',hedge_width_points=300,
        calculation_rule='max(1000, spot * 4%), rounded outward; policy buffer only',
        reference_asof_ist=NOW.isoformat())
    decision=validate_decision(result,snapshot,NOW)
    assert decision['PE']['short_strike']==24900 and not decision['execution_permitted']
    result['PE']['short_strike']=25000
    with pytest.raises(ValueError):validate_decision(result,snapshot,NOW)


def test_old_environment_version_pin_fails_before_api(tmp_path):
    snapshot,result=fixture();transport=Mock(return_value=response(result))
    reply=NiftyOptionsAdvisor(transport,{'OPENAI_API_KEY':'synthetic','NIFTY_PLUGIN_VERSION':'0.2.1'}).analyze(
        AdvisorStore(tmp_path/'pin.db'),'a',snapshot,{},NOW)
    assert reply['status']=='AI_UNAVAILABLE'
    transport.assert_not_called()


def test_v050_package_digest_and_ui_label():
    import hashlib
    from pathlib import Path
    root=Path(__file__).parents[1]/'nifty_options_engine'/'ai_plugin'
    manifest=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['version']=='0.5.0'
    assert hashlib.sha256((root/'SKILL.md').read_bytes()).hexdigest()==manifest['sha256']
    assert 'NIFTYOptions v0.5.0' in render({'mode':'PAPER'})
