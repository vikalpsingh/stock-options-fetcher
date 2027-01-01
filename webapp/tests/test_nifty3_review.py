from datetime import timedelta,datetime
import pytest
from test_nifty3_submission import prepared
from test_nifty_ticket_service import market
from nifty3 import review,submission


def test_server_countdown_and_thirty_second_grant(tmp_path,market,monkeypatch):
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
    assert datetime.fromisoformat(fresh['submit_until'])-datetime.fromisoformat(fresh['prices_refreshed_at'])==timedelta(seconds=30)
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


def test_countdown_ui_offline():
    import os
    import shutil
    import subprocess
    from pathlib import Path
    from nifty3.ui import render
    env=os.environ.copy()
    modules=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
    if modules.exists():
        env['NODE_PATH']=str(modules)
    if not shutil.which('node') or subprocess.run(['node','-e',"require.resolve('playwright')"],env=env,capture_output=True).returncode:
        pytest.skip('Requires Node and Playwright')
    subprocess.run(['node',str(Path(__file__).with_name('test_nifty3_countdown.cjs'))],
                   env=env,input=render([], 'Demo'),check=True,timeout=150)


def test_late_confirmation_still_revalidates_and_starts_hedges(tmp_path,market,monkeypatch):
    repo,_,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    p=repo.get_preview('A',body['preview_id'],now)
    p['prices_refreshed_at']=now.isoformat()
    p['submit_until']=p['expires_at']=(now+timedelta(seconds=30)).isoformat()
    repo.update_preview('A',p)
    calls=[]
    def reload_context(*args):
        calls.append(True)
        return dict(context(*args),now=now+timedelta(seconds=29))
    submission.place(repo,'A',body,now+timedelta(seconds=29),lambda:object(),lambda:[],reload_context,{})
    assert calls and len(broker.orders)==2
    assert all(order['transaction_type']=='BUY' for order in broker.orders)


def test_direct_cmp_single_countdown_and_exact_overlap(tmp_path,market,monkeypatch):
    repo,store,broker,now,body,context=prepared(tmp_path,market,monkeypatch)
    p=repo.get_preview('A',body['preview_id'],now)
    p.pop('submit_until')
    p.pop('prices_refreshed_at')
    p['config']['strategy']='IRON_CONDOR'
    p['cmp_terms']=dict(max_loss=15000)
    repo.update_preview('A',p)
    body.update(place_after_countdown=True,cmp_entry=True,cmp_max_loss=15000)
    other=store.recent_baskets('A')[0]
    other.update(state='RECONCILIATION_REQUIRED',entry_stopped_at=now.isoformat())
    other=store.save(other)
    with pytest.raises(PermissionError,match='reserves'):
        review.dispatch_review(repo,'A','review-start',body,now,lambda:[],context,{})
    other['state']='CLOSED'
    store.save(other)
    review.dispatch_review(repo,'A','review-start',body,now,lambda:[],context,{})
    with pytest.raises(PermissionError,match='countdown'):
        submission.place(repo,'A',body,now+timedelta(seconds=9),lambda:None,lambda:[],context,{})
    assert not broker.orders
    submission.place(repo,'A',body,now+timedelta(seconds=10),lambda:None,lambda:[],context,{})
    assert len(broker.orders)==2 and all(o['transaction_type']=='BUY' for o in broker.orders)
