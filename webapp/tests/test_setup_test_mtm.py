from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import Mock

import pytest

from banknifty.index_spec import BANK, PLUS
from banknifty.service import dispatch


NOW = datetime(2026, 12, 23, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


@pytest.mark.parametrize("desk", [BANK, PLUS])
def test_refresh_reads_quotes_only_and_validates_contracts(desk):
    symbols = [desk.symbol + "27JAN" + s for s in ("24450PE", "24650PE", "26250CE", "26450CE")]
    other = (PLUS if desk == BANK else BANK).symbol + "27JAN24450PE"
    master = [dict(tradingsymbol=s, name=desk.symbol, instrument_token=i, expiry="2027-01-25",
                   exchange="NFO", instrument_type=s[-2:]) for i, s in enumerate(symbols, 1)]
    kite = Mock(spec=["quote"])
    kite.quote.return_value = {
        "NFO:"+symbols[0]: dict(last_price=65.7, timestamp=NOW, instrument_token=1),
        "NFO:"+symbols[1]: dict(last_price=89.15, timestamp=NOW-timedelta(minutes=5)),
        "NFO:"+symbols[2]: dict(last_price=float("nan"), timestamp=NOW),
        "NFO:"+symbols[3]: dict(last_price=104.1, timestamp=NOW, instrument_token=99),
    }
    def refresh(ids):
        return dispatch(None, "fixture", "test-mtm", dict(symbols=ids, mode="LIVE"),
                        kite, master, {}, None, lambda: NOW, desk=desk)
    result = refresh(symbols+[other,symbols[0]])
    kite.quote.assert_called_once_with(sorted("NFO:"+s for s in symbols))
    assert set(result["marks"]) == set(symbols[:2])
    assert result["marks"][symbols[0]]["fresh"]
    assert not result["marks"][symbols[1]]["fresh"]
    assert refresh([other])["marks"] == {}
    with pytest.raises(ValueError):
        refresh(symbols*3)
    assert kite.quote.call_count == 1
