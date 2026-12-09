from datetime import datetime,timedelta
from decimal import Decimal
import pytest
from income_cash_policy import *
from income_cash_repository import Repository
from income_cash_ai import review
NOW=datetime(2026,12,7,10,tzinfo=IST)

def fixture(days=25,name='INFY'):
    m=dict(name=name,tradingsymbol=name+'PUT',expiry=(NOW.date()+timedelta(days=days)).isoformat(),lot_size=100,strike=900,instrument_token=1,tick_size=.05,exchange='NFO',instrument_type='PE')
    q=dict(timestamp=NOW,last_price=10,oi=10000,volume=10000,depth={'buy':[dict(price=10,quantity=100)],'sell':[dict(price=10.1,quantity=100)]})
    evidence=dict(source='mock verified feed',timestamp=NOW,contract=m['tradingsymbol'],delta=-.15,support=920,stabilization_confirmed=True,breakdown=False,ownership_quality_verified=True,valuation_verified=True,fundamentals_healthy=True,events_clear=True,fno_allowed=True,events_through=m['expiry'],sector='IT',ownership_score=80,valuation_score=70,stabilization_score=80)
    evidence.update(fundamentals_asof='2026-11-01',financial_type='INDUSTRIAL',growth_pct=10,profit=100,operating_cash_flow=90,debt_equity=.2,events_checked_at=NOW)
    return m,q,dict(last_price=1000,timestamp=NOW),dict(approved=True),evidence

def assess_one(days=25):return assess(*fixture(days),NOW,DEFAULTS)

def funds(cash=1000000,collateral=0):
    return {'equity':{'enabled':True,'net':cash+collateral,'available':dict(cash=cash,opening_balance=cash,live_balance=cash,collateral=collateral),'utilised':dict(holding_sales=0,option_premium=0)}}

@pytest.mark.parametrize('days,eligible',[(24,False),(25,True)])
def test_calendar_dte_boundary(days,eligible):assert assess_one(days)['eligible'] is eligible

def test_exact_identity_and_missing_evidence():
    m,q,s,a,e=fixture();e['contract']='OTHER';assert not assess(m,q,s,a,e,NOW,DEFAULTS)['eligible']
    assert not assess(m,q,s,a,{},NOW,DEFAULTS)['eligible']

def test_stale_depth():
    m,q,s,a,e=fixture();q['timestamp']=NOW-timedelta(seconds=121)
    assert not assess(m,q,s,a,e,NOW,DEFAULTS)['eligible']

def test_partial_fills_reserve_only_unfilled():
    m,*_=fixture();master={m['tradingsymbol']:m}
    c=cash_state(funds(),[dict(tradingsymbol=m['tradingsymbol'],quantity=-40,pnl=0)],[dict(tradingsymbol=m['tradingsymbol'],transaction_type='SELL',status='OPEN',quantity=100,filled_quantity=40)],master,DEFAULTS)
    assert dec(c['reserve'])==90000 and c['blocked']==['INFY']

def test_bse_infy_requested_total_synthetic_fixture():
    master={'BSEPE':dict(strike=1900,name='BSE',expiry='2026-12-29'),'INFYPE':dict(strike=1670,name='INFY',expiry='2026-12-29')}
    c=cash_state(funds(2000000),[dict(tradingsymbol='BSEPE',quantity=-250),dict(tradingsymbol='INFYPE',quantity=-400)],[],master,DEFAULTS)
    assert dec(c['reserve'])==Decimal('1143000')
    # Synthetic quantities/strikes reproduce the requested 11.44L total; not broker data.
    master['INFYPE']['strike']='1672.50'
    assert dec(cash_state(funds(2000000),[dict(tradingsymbol='BSEPE',quantity=-250),dict(tradingsymbol='INFYPE',quantity=-400)],[],master,DEFAULTS)['reserve'])==1144000

def test_pledge_not_cash_and_unknown():
    c=cash_state(funds(0,2000000),[],[],{},DEFAULTS)
    assert dec(c['remaining'])==0
    assert cash_state(funds(),None,[],{},DEFAULTS)['remaining'] is None

def test_five_eligible_only_two_fundable():
    config={**DEFAULTS,'buffer':'0','charges':'0','stock_cap_pct':'100','sector_cap_pct':'100'}
    rows=[]
    for i in range(5):
        m,q,s,a,e=fixture(name='S'+str(i));rows.append(assess(m,q,s,a,e,NOW,config))
    c=cash_state(funds(180000),[],[],{},config);short,funded=plan(rows,c,config)
    assert len(short)==5 and len(funded)==2

def test_profile_sources_and_seed_idempotence(tmp_path):
    repo=Repository(tmp_path/'test.db')
    assert len(repo.settings('A')[1])==17 and len(repo.settings('A')[1])==17
    repo.watch('A','NSE:infy',True,'900',{'INFY'})
    assert repo.settings('A')[1]['INFY']['approved']
    assert not repo.settings('B')[1]['INFY']['approved']
    repo.source('A','RESERVE1','BANK','100000','2026-12-20T10:00')
    with pytest.raises(ValueError):repo.source('B','reserve1','BANK','100000','2026-12-20T10:00')

def test_unknown_ai_id_and_no_private_facts():
    r=assess_one()
    def call(prompt,facts,schema):
        assert 'balance' not in facts and 'account' not in facts
        return '{"reviews":[{"id":"unknown","ownership_case":"x","key_risk":"x","invalidation":"x"}]}'
    notes,status=review([r],call)
    assert notes==[] and 'deterministic' in status

def test_review_idempotency(tmp_path):
    repo=Repository(tmp_path/'test.db');key=repo.review('A',{'symbol':'TEST'})
    with pytest.raises(PermissionError):repo.claim('B',key)
    assert repo.claim('A',key)['symbol']=='TEST'
    with pytest.raises(PermissionError):repo.claim('A',key)

def test_discovery_dated_and_no_auto_add():
    from income_cash_discovery import discover
    rows=discover('Symbol,Industry\nINFY,IT\nNOTFO,Other\n','2026-12-01',{'INFY'},NOW.date())
    assert len(rows)==1 and rows[0]['status']=='WATCH ONLY'
    with pytest.raises(ValueError):discover('Symbol\nINFY','2025-01-01',{'INFY'},NOW.date())

def test_service_batches_quotes_and_stays_read_only(tmp_path):
    from income_cash_service import evaluate,order_snapshot
    m,q,spot,a,e=fixture()
    class Kite:
        def __init__(self):self.quote_calls=0
        def profile(self):return {'user_id':'MOCK'}
        def positions(self):return {'net':[]}
        def orders(self):return []
        def margins(self):return funds()
        def quote(self,keys):
            self.quote_calls+=1
            return {k:q if k.startswith('NFO:') else spot for k in keys}
        def basket_order_margins(self,payload):return {'initial':{'total':10000}}
        def place_order(self,**kwargs):pytest.fail('Evaluation cannot submit orders')
    repo=Repository(tmp_path/'test.db');repo.settings('A');repo.watch('A','INFY',True,None,{'INFY'})
    kite=Kite();data=evaluate(kite,'A',tmp_path/'test.db',[m],[dict(tradingsymbol='INFY',exchange='NSE',instrument_type='EQ')],lambda s:e,NOW)
    assert len(data['funded'])==1 and kite.quote_calls==2
    snap=order_snapshot(data,data['funded'][0]['id'])
    assert snap['symbol']==m['tradingsymbol'] and snap['limit_price']==10
    with pytest.raises(PermissionError):order_snapshot(data,'invented')

def test_uncertain_order_guard_reconciles_only_known_order(tmp_path):
    repo=Repository(tmp_path/'test.db');snap=dict(symbol='INFYPE',quantity=100)
    repo.reserve_submission('account',{},snap)
    assert not repo.reconcile_pending('account',[],[])
    with pytest.raises(PermissionError):repo.reserve_submission('account',{},snap)
    repo.record_order('account',{'order_id':'1'})
    book=[dict(order_id='1',tradingsymbol='INFYPE',transaction_type='SELL',quantity=100,filled_quantity=40,status='OPEN')]
    assert not repo.reconcile_pending('account',book,[])
    assert repo.reconcile_pending('account',book,[dict(tradingsymbol='INFYPE',product='NRML',quantity=-40)])

def test_stock_master_excludes_index_and_non_nse():
    m,*_=fixture()
    index={**m,'tradingsymbol':'NIFTYPE','name':'NIFTY'}
    assert set(stock_master([m,index],[dict(exchange='NSE',instrument_type='EQ',tradingsymbol='INFY')]))=={'INFYPUT'}

def test_lender_uses_asset_quality_not_industrial_leverage():
    m,q,s,a,e=fixture();e.update(financial_type='LENDER',gnpa_pct=2,nnpa_pct=.5,capital_adequacy_pct=18,credit_cost_pct=1)
    e.pop('debt_equity');e.pop('operating_cash_flow')
    assert assess(m,q,s,a,e,NOW,DEFAULTS)['eligible']
    e['gnpa_pct']=8
    assert not assess(m,q,s,a,e,NOW,DEFAULTS)['eligible']

def test_unknown_short_contract_blocks_cash():
    c=cash_state(funds(),[dict(exchange='NFO',tradingsymbol='UNLISTEDPE',quantity=-100)],[],{},DEFAULTS)
    assert c['remaining'] is None

def test_render_preserves_review_button_and_escapes_notes():
    from income_cash_ui import render
    r=assess_one();r['fundable']=True
    html=render('A',['A'],DEFAULTS,{},[],dict(at='mock',cash={},shortlist=[r],funded=[r],blocked=[],notes=[dict(id=r['id'],ownership_case='<script>',key_risk='x',invalidation='y')]))
    assert 'income-pe-order-button' in html and 'data-candidate="'+r['id']+'"' in html
    assert '&lt;script&gt;' in html
    assert 'api_secret' not in html and 'access_token' not in html

def test_existing_order_adapter_uses_exact_reviewed_contract():
    # Extract only the adapter: never import app.py or initialize runtime services.
    import ast,os
    from pathlib import Path
    from typing import Any
    tree=ast.parse(Path('app.py').read_text(encoding='utf-8-sig'))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='place_income_cash_secured_put_order')
    sent=[];client=object()
    def send(kite,payload,live):
        assert kite is client and live is True
        sent.append(payload);return 'MOCK_ORDER','accepted'
    env=dict(Any=Any,os=os,kite_orders=object(),send_order_with_lpp_retry=send,invalidate_kite_trade_cache=lambda:None,
             income_pe_order_snapshot=lambda *a:pytest.fail('Must not resolve another contract'))
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'isolated-income-adapter','exec'),env)
    snap=dict(symbol='EXACTPE',quantity=100,ltp=10,limit_price=10,strike=900,assignment_value=90000,markup_percent=0)
    result=env['place_income_cash_secured_put_order']('TEST',verified_snapshot=snap,bound_kite=client,live_ack='YES')
    assert result['order_id']=='MOCK_ORDER' and sent[0]['tradingsymbol']=='EXACTPE'
    assert sent[0]['transaction_type']=='SELL' and sent[0]['price']==10 and sent[0]['quantity']==100
    with pytest.raises(PermissionError):env['place_income_cash_secured_put_order']('TEST',verified_snapshot=snap,bound_kite=client,live_ack='NO')
    assert len(sent)==1

def test_income_simplified_ui_and_nuvama_removed():
    from income_cash_ui import render
    from income_cash_policy import SEEDS
    html=render('A',['A','B'],DEFAULTS,{'NUVAMA':{'approved':False}},[],{})
    assert 'NUVAMA' not in SEEDS and 'NUVAMA' not in html
    assert '<select name="kite_profile"' not in html
    assert 'type="hidden" name="kite_profile"' in html
    assert 'name="cash_buffer"' in html and 'name="cash_spread_pct"' not in html
    assert 'name="source_key"' not in html
    assert 'Refresh candidates &amp; OpenAI review' in html


def test_page_load_display_cache_does_not_extend_execution():
    from income_cash_service import recent_review
    assert recent_review(dict(at=(NOW-timedelta(seconds=300)).isoformat(),ai_requested=True),NOW)
    assert not recent_review(dict(at=(NOW-timedelta(seconds=301)).isoformat(),ai_requested=True),NOW)
    assert not recent_review(dict(at=(NOW+timedelta(seconds=1)).isoformat(),ai_requested=True),NOW)
    assert not recent_review(None,NOW)


def test_research_card_never_exposes_order_button():
    from income_cash_ui import card
    r=assess_one();r.update(eligible=False,reasons=['Financial evidence missing'])
    html=card(r,[dict(id=r['id'],ownership_case='Watch only',key_risk='unverified',invalidation='breakdown')])
    assert 'RESEARCH · NOT ELIGIBLE' in html
    assert 'class="income-pe-order-button"' not in html
    assert 'Expected net premium' in html
