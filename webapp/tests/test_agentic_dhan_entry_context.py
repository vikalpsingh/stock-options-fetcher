from datetime import datetime,timedelta
import pytest
from agentic_dhan_entry_context import holding_end,event_check,portfolio_check,read_allocations

NOW=datetime.fromisoformat('2026-11-20T10:00:00+05:30')


def calendar():
    return dict(symbol='TEST',verified=True,source='fixture-only',asof=NOW.isoformat(),
                coverage_start='2026-11-20',coverage_end='2026-11-30',covered_types=['EARNINGS','RESTRICTED'],events=[])


def test_horizon_skips_weekend_and_holiday():
    assert holding_end(NOW,3).isoformat()=='2026-11-25'
    assert event_check('TEST','2026-12-01',NOW,3,calendar())['passed']
    with pytest.raises(ValueError):holding_end(NOW.replace(year=2027),3)


@pytest.mark.parametrize('change',[{'verified':False},{'symbol':'OTHER'},{'covered_types':['EARNINGS']},
                                 {'coverage_end':'2026-11-23'},{'events':[{'type':'RESTRICTED','date':'2026-11-22'}]},
                                 {'events':[{'type':'EARNINGS','date':'unknown'}]},
                                 {'asof':(NOW-timedelta(hours=2)).isoformat()}])
def test_event_coverage_unknown_or_weekend_event_blocks(change):
    assert not event_check('TEST','2026-12-01',NOW,3,{**calendar(),**change})['passed']


def test_expiry_inside_horizon_blocks():
    assert not event_check('TEST','2026-11-25',NOW,3,calendar())['passed']


def fixture():
    master=[dict(tradingsymbol=s,name='OTHER',expiry='2026-12-01',strike=k,instrument_token=t,instrument_type='CE')
            for s,k,t in [('SHORT',100,1),('HEDGE',110,2)]]
    positions=[dict(tradingsymbol=s,exchange='NFO',product='NRML',quantity=q,average_price=p)
               for s,q,p in [('SHORT',-10,6),('HEDGE',10,3)]]
    allocations=[{**p,'account_id':'A','strategy_id':'pair','allocation_id':str(i),'fill_ids':[str(i)]}
                 for i,p in enumerate(positions)]
    return dict(account='A',symbol='TEST',positions=positions,allocations=allocations,orders=[],master=master,sector_map={'TEST':'IT','OTHER':'BANK'})


def test_allocated_protected_other_sector_passes():
    r=portfolio_check(**fixture());assert r['passed'],r
    assert r['allocated_quantity']==20


@pytest.mark.parametrize('change',['duplicate','missing','cross_account','net_mismatch','sector','pending'])
def test_allocation_and_concentration_fail_closed(change):
    args=fixture()
    if change=='duplicate':args['allocations'].append(dict(args['allocations'][1]))
    if change=='missing':args['allocations']=[]
    if change=='cross_account':args['allocations'][0]['account_id']='B'
    if change=='net_mismatch':args['positions'][1]['quantity']=5
    if change=='sector':args['sector_map']['OTHER']='IT'
    if change=='pending':args['orders']=[dict(tradingsymbol='HEDGE',transaction_type='SELL',status='OPEN',product='NRML')]
    assert not portfolio_check(**args)['passed']


def test_read_allocations_does_not_create_db(tmp_path):
    path=tmp_path/'absent.sqlite'
    assert read_allocations(path,'A')==[] and not path.exists()
