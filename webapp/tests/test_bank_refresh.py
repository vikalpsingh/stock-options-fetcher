from datetime import datetime
import json
import re
from banknifty import hcredit, ui
from nifty_options_engine.market_session import IST


def test_exchange_refresh_windows():
    script = ui.refresh_script(datetime(2026, 12, 24, 10, tzinfo=IST))
    windows = json.loads(re.search(r'windows=(.*)\)\{', script)[1])
    days = [datetime.fromtimestamp(a/1000, IST).date().isoformat() for a, b in windows]
    assert days[:2] == ['2026-12-24', '2026-12-28']
    assert all(a < b for a, b in windows)


def test_refresh_injected_only_for_bank_pages():
    bank = ui.render([], 'mock', ui.BANK).decode()
    credit = hcredit.render([], 'mock', ui.BANK).decode()
    plus = ui.render([], 'mock', ui.PLUS).decode()
    assert 'id="pageRefresh"' in bank
    assert 'id="interval"' in credit
    for page in bank, credit:
        assert page.count('function sessionRefresh(') == 1
        assert '/* session windows */' not in page
        assert '10 minutes' in page and 'No refresh' in page
    assert 'function sessionRefresh(' not in plus and 'id="pageRefresh"' not in plus
