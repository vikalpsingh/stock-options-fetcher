from datetime import timedelta,datetime
import pytest
from test_nifty3_submission import prepared
from test_nifty_ticket_service import market
from nifty3 import review,submission


def test_server_countdown_and_ten_second_grant(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    p=repo.get_preview('A',body['preview_id'],now)
    p.pop('submit_until');p.pop('prices_refreshed_at');repo.update_preview('A',p)
    args=(repo,'A')
    review.dispatch_review(*args,'review-start',body,now,lambda:[],context,{})
    with pytest.raises(PermissionError,match='countdown'):
        review.dispatch_review(*args,'review-prices',body,now+timedelta(seconds=9),lambda:[],context,{})
    monkeypatch.setattr(review,'preview',lambda *a:{**p,'legs':[{'limit':123}], 'risk_eligible':True})
    fresh=review.dispatch_review(*args,'review-prices',body,now+timedelta(seconds=10),lambda:[],context,{})
    assert fresh['legs'][0]['limit']==123
    assert datetime.fromisoformat(fresh['submit_until'])-datetime.fromisoformat(fresh['prices_refreshed_at'])==timedelta(seconds=10)
    with pytest.raises(PermissionError,match='Refresh'):
        review.dispatch_review(*args,'review-start',body,now+timedelta(seconds=11),lambda:[],context,{})
    with pytest.raises(ValueError,match='expired'):
        submission.place(repo,'A',body,datetime.fromisoformat(fresh['submit_until']),lambda:None,lambda:[],context,{})
    assert not broker.orders


def test_direct_submit_without_price_grant_blocked(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    p=repo.get_preview('A',body['preview_id'],now);p.pop('submit_until');repo.update_preview('A',p)
    with pytest.raises(PermissionError,match='Submission window'):
        submission.place(repo,'A',body,now,lambda:None,lambda:[],context,{})
    assert not broker.orders


def test_expired_indicative_preview_can_start_but_not_submit(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    p=repo.get_preview('A',body['preview_id'],now)
    p.pop('submit_until');p.pop('prices_refreshed_at');repo.update_preview('A',p)
    later=now+timedelta(minutes=3)
    with pytest.raises(ValueError,match='expired'):
        repo.get_preview('A',body['preview_id'],later)
    result=review.dispatch_review(repo,'A','review-start',body,later,lambda:[],context,{})
    assert datetime.fromisoformat(result['expires_at'])==later+timedelta(seconds=30)
    with pytest.raises(PermissionError,match='Submission window'):
        submission.place(repo,'A',body,later,lambda:None,lambda:[],context,{})
    with pytest.raises(PermissionError,match='countdown'):
        review.dispatch_review(repo,'A','review-prices',body,later+timedelta(seconds=9),lambda:[],context,{})
    assert not broker.orders
