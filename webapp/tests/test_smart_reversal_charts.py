import json
import re

from smart_reversal_charts import render


def test_empty_history_does_not_create_chart():
    assert render(None) == ''


def test_chart_payload_is_escaped_and_preserves_missing_indicators():
    daily = {'history': [{'at': '2026-11-17T09:15:00+05:30', 'close': 100,
                          'rsi14': None, 'williams_r14': -25,
                          'source': '</script><script>bad()</script>'}]}
    html = render(daily)
    payload = re.search(r'data-source>(.*?)</script>', html).group(1)
    assert '</script>' not in payload
    assert json.loads(payload)['Daily'] == daily['history']
    assert '60-minute' in html and '5-minute' in html
    assert 'Research signals are not confirmed trades' in html
    assert re.search(r'id="(sre-[^"]+)"', html).group(1) != re.search(
        r'id="(sre-[^"]+)"', render(daily)).group(1)
