from datetime import datetime, timezone
from nifty3.domain import configuration
from nifty3.ui import render


def test_fixed_assumptions_replace_saved_blanks_and_overrides():
    for saved in ({},dict(analytics_rate_pct='',analytics_rate_date='',directional_stress_budget='',iv_stress_budget=''),
                  dict(analytics_rate_pct=9,analytics_rate_date='2020-01-01',directional_stress_budget=100,iv_stress_budget=100)):
        c=configuration(saved,datetime(2026,11,29,19,tzinfo=timezone.utc))
        assert (c['analytics_rate_pct'],c['directional_stress_budget'],c['iv_stress_budget'])==(6,5000,3000)
        assert c['analytics_rate_date']=='2026-11-30'  # IST day, not UTC day.


def test_indicators_reuse_existing_table_without_separate_inputs_or_cards():
    html=render([]).decode()
    assert 'id="market-analytics"' not in html
    assert 'id="analytics_rate_pct"' not in html
    assert 'indicatorValue(p,r.analytics)' in html
    assert 'Not an observed market rate' in html
    assert 'whole(v.vega_per_pp)' in html
