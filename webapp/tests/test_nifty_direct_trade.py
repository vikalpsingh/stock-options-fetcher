from datetime import datetime, timedelta
from nifty_options_engine.direct_trade import allowed, button
from nifty_options_engine.page import selection_from_form


def test_directional_gate_is_side_specific_and_expires():
    now=datetime.fromisoformat('2026-11-19T10:00:00+05:30')
    context=dict(now=now,dtv=dict(pe_status='ALLOW',ce_status='BLOCK',
                 calculated_at=now.isoformat(),valid_until=(now+timedelta(seconds=30)).isoformat()))
    assert allowed(context,'PE') and not allowed(context,'CE')
    assert ' disabled' not in button(context,'PE')
    assert ' disabled' in button(context,'CE')
    context['now']=now+timedelta(minutes=1)
    assert not allowed(context,'PE')
    assert not allowed({},'PE')


def test_direct_trade_preserves_lots_and_cannot_skip_directional_gate():
    for lots in range(1,5):
        selection=selection_from_form(dict(direct_trade=['PE'],lots=[str(lots)],
            skip_strategy_validation=['yes'],structure=['BOTH']))
        assert selection['lots']==str(lots)
        assert selection['include_pe'] and not selection['include_ce']
        assert not selection['skip_strategy_validation']
        assert selection['quick_pair']=='PE' and selection['direct_trade']=='PE'
