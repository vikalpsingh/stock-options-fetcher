from types import SimpleNamespace

import pytest

from banknifty.kite_logs import Trace, recent, traced


def test_order_diagnostics_are_private_and_preserve_replies():
    key = object()
    secret = "private-test-string"
    calls = []

    def place_order(**kwargs):
        calls.append(kwargs)
        return secret

    def modify_order(**kwargs):
        raise TimeoutError(secret)

    leg = dict(tradingsymbol="BANKNIFTY27JAN61300PE", transaction_type="BUY",
               quantity=30, price=100, tag=secret)
    client = SimpleNamespace(place_order=place_order, modify_order=modify_order,
        orders=lambda: [dict(leg, status="REJECTED", status_message=secret),
                        dict(leg, tradingsymbol="NIFTY27JAN26400CE", status="OPEN")])
    kite = Trace(client, key, "enter", "LIVE")
    assert kite.place_order(**leg) == secret
    assert calls == [leg]
    with pytest.raises(TimeoutError):
        kite.modify_order(order_id=secret)
    assert len(kite.orders()) == 2
    log = str(recent(key))
    assert secret not in log and "REJECTED" in log and "1 pending" in log
    assert "BANKNIFTY27JAN61300PE" in log and "NIFTY27JAN26400CE" in log
    assert not recent(object())


def test_blocked_scan_diagnostics_do_not_submit_or_leak():
    key = object()
    result = {"ranked": {"BOTH": [{"eligible": False, "blocks": [
        "Outstanding index order needs reconciliation", "Trading calendar unverified through expiry",
        "sensitive text"]}]}}
    scan = traced(lambda *args: result)
    assert scan(None, key, "scan", {}, None) is result
    event = recent(key)[0]
    assert event["result"] == "Blocked · pending order, calendar"
    assert "sensitive text" not in str(event)
    for _ in range(302):
        scan(None, key, "scan", {}, None)
    assert len(recent(key)) == 300
