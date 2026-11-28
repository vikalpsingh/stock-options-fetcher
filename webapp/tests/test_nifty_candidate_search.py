from datetime import datetime
import pytest
from nifty_options_engine.optimizer import candidate_contracts, candidate_quote_keys


@pytest.mark.parametrize('expiry', ['', None, 'invalid', '2026-02-30'])
def test_unselected_or_invalid_expiry_has_no_candidates(expiry):
    now=datetime.fromisoformat('2026-11-27T10:00:00+05:30')
    assert candidate_contracts({'expiry':expiry},[],spot=25550,now=now)=={'PE':[],'CE':[]}
    assert candidate_quote_keys({'expiry':expiry},[],300,spot=25550,now=now)==[]


def test_initial_page_load_resolves_expiry_before_candidate_search(tmp_path):
    from copy import deepcopy
    from test_nifty_ticket_service import market
    from nifty_options_engine.page import page_data
    _, context, config = market.__wrapped__()
    calls=[]
    def loader(selection):
        keys=candidate_quote_keys(selection,context['instruments'],300,
                                  spot=context['spot'],now=context['now'])
        calls.append((selection['expiry'],keys))
        return deepcopy(context)
    result=page_data('test',tmp_path/'page.db',config,loader,{})
    assert calls[0]==('',[])
    assert result['selection']['expiry']=='2026-11-24'
    assert any(expiry and keys for expiry,keys in calls[1:])


def test_stale_base_does_not_trap_long_dated_search():
    now=datetime.fromisoformat('2026-11-24T10:00:00+05:30')
    selection=dict(expiry='2026-12-29',base_pe='25000PE',base_ce='26000CE')
    master=[dict(name='NIFTY',instrument_type=side,strike=strike,
                 expiry=selection['expiry'],tradingsymbol=str(strike)+side)
            for side in ('PE','CE') for strike in range(23000,28501,100)]
    rows=candidate_contracts(selection,master,spot=25550,now=now)
    assert rows['PE'][0]['strike']==24500
    assert rows['CE'][0]['strike']==26600
    for side,candidates in rows.items():
        assert len(candidates)==27
        for row in candidates:
            assert abs(row['strike']-25550)>=1000
            width=abs(row['strike']-row['hedge']['strike'])
            assert width in {300,400,500}
            assert row['hedge']['strike']<row['strike'] if side=='PE' else row['hedge']['strike']>row['strike']
    keys=candidate_quote_keys(selection,master,300,spot=25550,now=now)
    assert all('NFO:'+r[k]['tradingsymbol'] in keys for rows_ in rows.values() for r in rows_ for k in ('short','hedge'))
