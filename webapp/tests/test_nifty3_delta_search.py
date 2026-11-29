from copy import deepcopy
import pytest
from nifty3.delta_search import candidates,basket_from_candidate


def chain():
    rows=[]
    for kind,strike,sign in [('PE',25400,-1),('CE',26600,1)]:
        for width in (0,100,150,200,250,300):
            k=strike+sign*width
            rows.append(dict(symbol=f'N{k}{kind}',strike=k,option_type=kind,expiry='2026-12-29',lot_size=65,
                analytics={'forward_delta':sign*(.17 if width==0 else .06)},sell_limit=70 if width==0 else 20,
                buy_limit=72 if width==0 else 25))
    return rows


def search(rows=None,lots=1,regime='SIDEWAYS'):
    return candidates(chain() if rows is None else rows,26000,600,regime,lots,500,500)


def test_all_listed_widths_and_no_accumulation():
    rows=chain()
    for r in rows:r['lot_size']=25  # Verify historical/master lot sizes, not a fixed 65.
    before=deepcopy(rows)
    result=search(rows)
    assert {c['width'] for c in result}=={100,150,200,250,300}
    assert result==search(rows) and rows==before
    assert all(c['legs'][0]['strike']<c['legs'][1]['strike']<26000<c['legs'][3]['strike']<c['legs'][2]['strike'] for c in result)
    assert all(c['legs'][0]['quantity']==25 for c in result)


def test_regime_delta_bands_and_no_unknown_recommendations():
    assert not search(regime='UNKNOWN') and not search(regime='STRONG_BULLISH')
    assert not search(regime='MILD_BULLISH')  # CE .17 exceeds threatened-side band.
    rows=chain()
    next(r for r in rows if r['strike']==26600)['analytics']['forward_delta']=.12
    assert search(rows,regime='MILD_BULLISH')
    assert not search(rows,regime='SIDEWAYS')


def test_missing_depth_low_credit_and_quantity_caps():
    rows=chain()
    for r in rows:
        if r['strike']==25400:r['sell_limit']=None
    assert not search(rows)
    rows=chain()
    for r in rows:
        if abs(r['analytics']['forward_delta'])>.1:r['sell_limit']=26
    assert not search(rows)
    six=search(lots=6)
    assert six and all(r['maximum_loss']<=25000 for r in six)
    assert all(l['quantity']==390 for r in six for l in r['legs'])
    assert {r['width'] for r in six} < {100,150,200,250,300}


def test_missing_hedge_and_expiry_isolation():
    rows=chain()
    for r in rows:
        if r['strike']<25400:r['expiry']='2027-01-26'
    assert not search(rows)


def test_apply_candidate_does_not_mutate_baseline():
    original={'selection':{},'legs':[]}
    selected=basket_from_candidate(original,search()[0])
    assert original=={'selection':{},'legs':[]}
    assert set(selected['selection'])=={'short_pe','hedge_pe','short_ce','hedge_ce'}
