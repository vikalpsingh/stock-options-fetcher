from types import SimpleNamespace
from agentic_dhan_trade_adapter import TradeAgentAdapter


def test_scan_and_review_keep_explicit_profile_client():
    client=object();seen=[]
    def scan(account,watch,kite_client):
        seen.append((account,kite_client));return {'rows':[dict(symbol='TEST',contract='TEST100PE',side='SELL',eligible=True),dict(symbol='OTHER',contract='OTHER100PE',side='BUY',eligible=True)]}
    def load(state):
        assert state.kite_profile=='Profile A' and state._agent_kite_client is client
    def review(state):
        load(state)
        return dict(symbol='TEST',short_symbol=state.trade_contract_symbol),[dict(status='PASS')]
    adapter=TradeAgentAdapter('Profile A',client,SimpleNamespace,scan,lambda _:[],load,review,
        lambda state,record:state._agent_kite_client,lambda _:125)
    rows=adapter.candidates()
    assert len(rows)==1
    preview,checks=adapter.review(rows[0])
    assert preview['estimated_fees']==125
    assert seen==[('Profile A',client)]
    assert adapter.renew_short({'preview':preview}) is client
