"""Synthetic volatility and SQLite observations only."""
from datetime import timedelta

import pytest

from banknifty import hcredit_ivx as ivx
from banknifty.journal import Journal
from test_bnf_hcredit import hc, m, NOW


@pytest.mark.parametrize('index,level,size',[(i,v,w) for i,(v,w) in enumerate(ivx.DEFAULT)])
def test_boundaries_and_floor(index,level,size):
    at=ivx.classify(level,4)
    assert at['rows'][index]['active']
    assert at['size']==size and at['reference_lots']==size*4//100
    below=ivx.classify(level-.00001,3)
    assert below['size']==(ivx.DEFAULT[index-1][1] if index else 0)
    assert below['reference_lots']==3*below['size']//100
    assert ivx.classify(level+.00001,1)['size']==size


def test_vetoes_and_unavailable():
    assert ivx.classify(10,1)['band']=='Below P10'
    assert ivx.classify(30,4)['band']=='P96+'
    custom=[[a,100] for a,_ in ivx.DEFAULT]
    conflict=ivx.classify(25.5,4,custom,[15]*232+[29]*20)
    assert conflict['reference_lots']==4 and 'P90' in ivx.veto(conflict)
    normal=ivx.classify(15,4,history=[14]*220+[16]*32)
    assert ivx.veto(normal,automated=True) is None
    missing=ivx.classify(18.5,4,history=[15]*251)
    assert missing['reference_lots']==3 and missing['rank'] is None
    assert ivx.veto(missing,True) and not ivx.veto(missing)
    assert ivx.veto(ivx.classify(None,4))
    assert ivx.classify(21.5,1)['reference_lots']==0


@pytest.mark.parametrize('row',[[12,0],[11,101],[11,-1],[11,True],[float('nan'),50],[0,0]])
def test_reject_bad_table(row):
    with pytest.raises(ValueError):
        ivx.reference([row]+[list(r) for r in ivx.DEFAULT[1:]])


def test_session_observations_no_vix_fallback(tmp_path):
    repo=Journal(tmp_path/'local.db','demo')
    now=NOW.replace(hour=15,minute=39)
    market=dict(underlying='BANKNIFTY',iv=None,vix=21,expiry='2027-01-25',quality='LIVE',
                asof=now.isoformat(),session=dict(regular_session_open=True,close_time='15:40',last_trading_date='2026-12-17'))
    assert ivx.assess(repo,market,now,4)['value'] is None
    market['iv']=15
    ivx.assess(repo,market,now,4)
    market['iv']=16
    ivx.assess(repo,market,now+timedelta(seconds=3),4)
    monday=now+timedelta(days=3)
    market.update(iv=20,asof=monday.isoformat())
    market['session']['last_trading_date']='2026-12-18'
    info=ivx.assess(repo,market,monday,4)
    assert (info['samples'],info['previous'],info['change'],info['change_pct'])==(1,16,4,25)
    market.update(expiry='2027-02-25')
    assert ivx.assess(repo,market,monday,4)['previous'] is None


def test_historical_block_rechecked_at_review(hc,monkeypatch):
    call,kite,_=hc
    c=call('scan')['candidates'][1]
    assert c['eligible']
    monkeypatch.setattr(ivx,'observations',lambda *_:(None,[1]*252))
    result=call('review',symbols=c['symbols'],expiry=c['expiry'],ivx_reference=[[v,100] for v,_ in ivx.DEFAULT])
    assert not result['review'] and any('historical P90' in b for b in result['selected']['blocks'])
    assert not kite.sent


def test_sized_dry_run(hc):
    call,kite,_=hc
    c=call('scan')['candidates'][1]
    params=dict(symbols=c['symbols'],expiry=c['expiry'],ivx_sized=True,settings=dict(width=300,method=4,stop=70,lots=2))
    with pytest.raises(ValueError,match='No whole TEST lots'):
        call('test',mode='TEST',**params,ivx_reference=[[v,0] for v,_ in ivx.DEFAULT])
    result=call('test',mode='TEST',**params,ivx_reference=[[v/10,50] for v,_ in ivx.DEFAULT])
    assert result['selected']['lots']==1 and result['writes']==0 and not kite.sent


def test_independent_caps_and_event(tmp_path):
    info=ivx.classify(25.5,4,history=[25.5]*252)
    assert info['reference_lots']==1
    c=dict(eligible=True,lots=4)
    ivx.approval(info,c)
    assert c['approved_lots']==4
    for issue in ('Margin unavailable','Portfolio cap','Event risk','Depth insufficient'):
        c=dict(eligible=False,lots=4,blocks=[issue])
        ivx.approval(info,c)
        assert not c['approved_lots']
    repo=Journal(tmp_path/'events.db','demo')
    assert ivx.event_veto(repo,'2026-12-18','MAJOR')
    assert ivx.event_veto(repo,'2026-12-18')
    assert not ivx.event_veto(repo,'2026-12-19')
    assert not ivx.event_veto(repo,'2026-12-18','CLEAR')
