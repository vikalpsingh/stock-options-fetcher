from datetime import datetime, timezone
from unittest.mock import Mock

from banknifty.status import holdings
from banknifty.index_spec import BANK,PLUS


def test_inventory_scope_and_missing_reference():
    now=datetime.now(timezone.utc)
    kite=Mock(spec=['positions','quote'])
    kite.quote.side_effect=ValueError('reference offline')
    def position(symbol,qty):
        return dict(tradingsymbol=symbol,exchange='NFO',quantity=qty,product='NRML',
                    average_price=100,last_price=95,pnl=150,private_field='omit')
    kite.positions.return_value={'net':[position('BANKNIFTY27JAN50000PE',-30),
        position('BANKNIFTY27JAN49800PE',0),position('NIFTY27JAN24000CE',60),
        position('BANKNIFTY27JANFUT',30)]}
    master=[dict(exchange='NFO',name='BANKNIFTY',tradingsymbol='BANKNIFTY27JAN50000PE',
                 expiry='2027-01-25',instrument_type='PE',strike=50000)]
    data=holdings(kite,master,lambda:now)
    assert 'nifty_change' not in data and 'private_field' not in str(data)
    assert {(p['kind'],p['qty']) for p in data['rows']}=={('PE',-30),(None,30)}
    kite.quote.assert_called_once_with(sorted([PLUS.spot,BANK.spot,'NFO:BANKNIFTY27JAN50000PE','NFO:BANKNIFTY27JANFUT']))


def test_expiry_display_isolated_and_conservative():
    import json
    from banknifty.position_display import add_payoffs
    def leg(kind,strike,q,avg,date='2027-01-25'):
        return dict(kind=kind,strike=strike,qty=q,average=avg,ltp=avg,previous=avg+1,expiry=date,
                    symbol=f'BANKNIFTY{date}{strike}{kind}',product='NRML',realised=0)
    rows=[leg('PE',49000,30,100),leg('PE',50000,-60,250),
          leg('CE',53000,30,100),leg('CE',55000,-30,100,'2027-02-23')]
    result=dict(asof='2026-12-22T14:31:00+05:30',spot=51500,rows=rows)
    add_payoffs(result)
    jan,feb=result['payoffs'].values()
    assert (jan['uncovered'],jan['excess'])==(30,30)
    assert jan['roots']==[49850] and jan['loss']==1521000
    assert jan['scenarios'][3]['pnl']==jan['credit']==9000
    assert jan['peak']=='Unbounded' and feb['loss']=='Unbounded'
    assert jan['plateau']==(50000,53000,9000)
    assert 'profit-guide' in jan['svg'] and 'profit-guide' in feb['svg']
    assert 'plateau' not in feb and feb['peak']==3000
    assert 'BANKNIFTY expiry settlement' in jan['svg'] and 'day-change' in rows[0]['day']
    json.dumps(result,allow_nan=False)
    rows[1]['average']=None
    add_payoffs(result)
    assert list(result['payoffs'])==['2027-02-23']


def test_external_expiry_close(tmp_path,monkeypatch):
    import pytest
    from datetime import timedelta
    from banknifty.setup import digest
    from banknifty.status import manual_pair
    from test_nifty_manual_position_close import Kite,NOW
    from nifty_options_engine.manual_position_close import dispatch
    kite=Kite()
    kite.get_gtts=lambda:[]
    kite.pos[1]['quantity']=130
    coord=Mock(identity=digest('mock'))
    coord.permit.return_value=coord.identity
    coord.repo.active.return_value=[]
    monkeypatch.setattr('nifty_options_engine.market_session.get_nse_market_session',lambda now:{'regular_session_open':True})
    master=[dict(name='BANKNIFTY',tradingsymbol=s,exchange='NFO',instrument_type='CE',
                 strike=k,expiry='2026-12-29',tick_size=.05,lot_size=65) for s,k in [('SHORT',50000),('LONG',50500)]]
    db=tmp_path/'external.db'
    payload=dict(expiry='2026-12-29',symbols=['SHORT','LONG'])
    def call(stage,data,sec=11):
        return manual_pair(db,'A','pair-'+stage,data,kite,master,lambda:NOW+timedelta(seconds=sec),coord)
    with pytest.raises(ValueError,match='expiry'):call('review',dict(payload,expiry='2026-12-30'))
    coord.repo.active.return_value=[dict(legs=[dict(payload=dict(tradingsymbol='SHORT'))])]
    with pytest.raises(ValueError,match='journal'):call('review',payload)
    coord.repo.active.return_value=[]
    review=call('review',payload)
    body=dict(id=review['id'],confirmed=True)
    with pytest.raises(PermissionError,match='another index'):dispatch(db,'A','submit',body,kite,master,NOW,True)
    with pytest.raises(PermissionError,match='seconds'):call('submit',body)
    assert not kite.book
    call('submit',body,22)
    assert [o['transaction_type'] for o in kite.book]==['BUY']
    kite.fill('1',65)
    call('status',body,23)
    assert len(kite.book)==1
    kite.fill('1')
    call('status',body,24)
    assert [o['transaction_type'] for o in kite.book]==['BUY','SELL']
    kite.fill('2')
    kite.pos[1]['quantity']=0
    assert call('status',body,25)['state']=='CLOSED'


def test_expiry_exit_scope_and_fill_sequence(tmp_path,monkeypatch):
    import pytest
    from datetime import timedelta
    from banknifty.setup import digest
    from banknifty.status import manual_pair
    from test_nifty_manual_position_close import Kite,NOW
    kite=Kite()
    kite.get_gtts=lambda:[]
    coord=Mock(identity=digest('mock'))
    coord.permit.return_value=coord.identity
    coord.repo.active.return_value=[]
    monkeypatch.setattr('nifty_options_engine.market_session.get_nse_market_session',lambda now:{'regular_session_open':True})
    expiry='2026-12-29'
    names=['BANKNIFTY'+suffix for suffix in ['51000CE','49000PE','50000CE','48000PE','NEXTCE']]
    master=[dict(name='BANKNIFTY',tradingsymbol=s,exchange='NFO',instrument_type=s[-2:],
                 strike=50000,expiry=expiry if i<4 else '2027-01-25',tick_size=.05,lot_size=30)
            for i,s in enumerate(names)]
    kite.pos=[dict(exchange='NFO',tradingsymbol=s,product='NRML',quantity=q)
              for s,q in zip(names,[30,-60,-30,30,30])]
    def call(action,data,sec=11):
        return manual_pair(tmp_path/'expiry.db','A','pair-'+action,data,kite,master,
                           lambda:NOW+timedelta(seconds=sec),coord)
    payload=dict(scope='expiry',expiry=expiry,symbols=names[:4])
    with pytest.raises(ValueError,match='expiry'):call('review',dict(payload,symbols=names))
    with pytest.raises((ValueError,PermissionError)):call('review',dict(payload,symbols=names[1:4]))
    review=call('review',payload)
    body=dict(id=review['id'],confirmed=True)
    assert not kite.book
    kite.pos[1]['quantity']=-30
    with pytest.raises(ValueError,match='changed'):call('submit',body,22)
    assert not kite.book and call('status',body,22)['state']=='REVIEW'
    kite.pos[1]['quantity']=-60
    call('submit',body,22)
    call('status',body,23)
    assert len(kite.book)==1
    for i,side in enumerate(['BUY','BUY','SELL','SELL']):
        order=kite.book[i]
        assert order['transaction_type']==side and order['tradingsymbol'] in names[:4]
        kite.fill(str(i+1))
        next(p for p in kite.pos if p['tradingsymbol']==order['tradingsymbol'])['quantity']=0
        result=call('status',body,24+i)
    assert result['state']=='CLOSED' and kite.pos[-1]['quantity']==30
