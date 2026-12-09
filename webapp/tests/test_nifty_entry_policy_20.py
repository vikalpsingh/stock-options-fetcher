from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from nifty3.direction import suggestion
from nifty3.domain import configuration, expiries

NOW = datetime(2026, 12, 7, 14, 0, tzinfo=ZoneInfo('Asia/Kolkata'))

@pytest.mark.parametrize('pe,ce,strategy', [('ALLOW','BLOCK','BULL_PUT_SPREAD'), ('BLOCK','ALLOW','BEAR_CALL_SPREAD'), ('ALLOW','ALLOW','IRON_CONDOR'), ('BLOCK','BLOCK','WAIT')])
def test_shared_direction(pe, ce, strategy):
    d = dict(pe_status=pe, ce_status=ce, market_regime='STRONG_BULL', calculated_at=NOW.isoformat())
    assert suggestion(d, {'new_entries_allowed':True}, NOW)['strategy'] == strategy
    assert suggestion(d, {'new_entries_allowed':False}, NOW)['strategy'] == 'WAIT'
    assert suggestion(d, {'new_entries_allowed':True}, NOW+timedelta(minutes=6))['strategy'] == 'WAIT'

def test_minimum_dte_and_broker_dates():
    assert configuration({'min_dte':20},NOW)['min_dte'] == 20
    with pytest.raises(ValueError):configuration({'min_dte':19},NOW)
    rows=[dict(name='NIFTY',exchange='NFO',instrument_type='PE',expiry=(NOW.date()+timedelta(days=d)).isoformat(),lot_size=65) for d in [7,19,20,21]]
    assert [r['dte'] for r in expiries(rows,NOW,20) if r['eligible']] == [20,21]


@pytest.mark.parametrize('hour,minute,opened', [(9,30,True),(12,30,True),(15,0,True),(16,0,False)])
def test_full_session_preview(monkeypatch,hour,minute,opened):
    from nifty3.domain import generate, preview
    from test_nifty3 import master, EXPIRY
    at=NOW.replace(hour=hour,minute=minute)
    monkeypatch.setattr('nifty3.domain.build_ticket',lambda *a:dict(checks=[],estimated_fees=100,risk={'current_defined_max_loss':0}))
    basket=generate(dict(expiry=EXPIRY,max_loss_per_lot=20000),master(),26000,at)
    quotes={}
    for leg in basket['legs']:
        price=100 if leg['side']=='SELL' else 60
        quotes['NFO:'+leg['symbol']]=dict(timestamp=at,depth={'buy':[dict(price=price,quantity=1000)],'sell':[dict(price=price,quantity=1000)]})
    context=dict(now=at,quotes=quotes,margin=30000,funds=50000,broker_available_margin=100000,broker_available_funds=50000,market_session={'new_entries_allowed':opened})
    result=preview(basket,context,{'max_total_nifty_defined_loss_inr':100000})
    assert result['risk_eligible'] is opened
    if not opened:assert 'Exchange session does not permit new entries' in result['reasons']


def test_screen_expiry_and_direction_copy():
    from nifty3.ui import render
    html=render([]).decode()
    assert 'NIFTY expiry: Tuesday' in html and 'at least 20 calendar days' in html
    assert 'id="nifty2-direction"' in html and 'showDirection(d)' in html
    assert '10:00–11:30' not in html


def test_saved_nifty2_preferences_cannot_select_under_20_dte():
    from nifty_options_engine.config import income_v2_config
    config=income_v2_config({'alternate_entry_dte_min':18})
    assert config['alternate_entry_dte_min']==20
