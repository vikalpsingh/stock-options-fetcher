from unittest.mock import Mock
from banknifty.index_spec import PLUS
from banknifty.service import dispatch
from banknifty.ui import render
from test_banknifty import NOW


def test_plus_kite_position_chart():
    page=render([], 'demo', PLUS).decode()
    assert 'id="kiteExpiry"' in page and "api('holdings')" in page
    assert 'id="kiteExpiry"' not in render([], 'demo').decode()


def test_consolidated_manual_positions_by_expiry():
    kite=Mock(spec=['positions','quote'])
    kite.quote.return_value={PLUS.spot:dict(timestamp=NOW,last_price=25010)}
    master=[]
    rows=[]
    def leg(month,strike,kind,qty,price,mtm):
        symbol=f'NIFTY27{month}{strike}{kind}'
        master.append(dict(exchange='NFO',name='NIFTY',tradingsymbol=symbol,
                           expiry='2027-01-25' if month=='JAN' else '2027-02-23',
                           instrument_type=kind,strike=strike))
        rows.append(dict(exchange='NFO',tradingsymbol=symbol,quantity=qty,product='NRML',
                         average_price=price,last_price=price,realised=0,m2m=mtm))
    leg('JAN',24800,'PE',65,20,-50)
    leg('JAN',24900,'PE',-65,40,100)
    leg('JAN',25100,'CE',-65,40,120)
    leg('JAN',25200,'CE',65,20,-60)
    leg('FEB',25000,'CE',-65,40,None)
    rows.extend([dict(rows[0],tradingsymbol='BANKNIFTY27JAN60000PE'),dict(rows[0],quantity=0)])
    kite.positions.return_value={'net':rows}
    def scan():
        return dispatch(None,'demo','holdings',dict(mode='LIVE'),kite,master,{},None,lambda:NOW,desk=PLUS)
    result=scan()
    assert result['spot']==25010 and len(result['rows'])==5
    jan,feb=result['payoffs'].values()
    assert jan['peak']==2600 and jan['loss']==3900 and jan['roots']==[24860,25140]
    assert jan['mtm']==110 and jan['count']==4
    assert 'profit-guide' in jan['svg'] and 'NIFTY expiry settlement' in jan['svg']
    assert feb['loss']=='Unbounded' and feb['mtm'] is None
    kite.quote.side_effect=ValueError()
    rows[0]['m2m']=50
    updated=scan()
    assert not updated.get('spot') and updated['payoffs']['2027-01-25']['mtm']==210
    kite.positions.return_value={'net':[]}
    assert scan()['payoffs']=={}
