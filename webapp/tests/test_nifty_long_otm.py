from datetime import timedelta
from test_nifty_ticket_service import market
from nifty_options_engine.ticket import build_ticket
from nifty_options_engine.page import page_data
from nifty_options_engine.service import persist_review
from trade_protected_execution import ProtectedExecutionRepository


def test_long_dated_distance_boundary(market):
    selection,context,config=market
    context['spot']=23299
    ticket=build_ticket(selection,context,config)
    assert any(c['name']=='Minimum long-dated OTM distance' and c['status']=='BLOCK' for c in ticket['checks'])
    context['spot']=23300
    assert build_ticket(selection,context,config)['eligible']


def test_page_read_preserves_saved_review(tmp_path,market):
    selection,context,config=market
    path=tmp_path/'test.db'
    record=persist_review(path,'A',build_ticket(selection,context,config))
    page_data('A',path,config,lambda _:context,{})
    assert ProtectedExecutionRepository(path).get('A',record['id'])['state']=='REVIEW'
