"""Read-only desk projections, with no broker or application startup."""
from banknifty.status import exposure


def test_rule_score_never_redistributes_missing_or_overrides_hard_limits():
    from banknifty.edge import assess
    candidate=dict(side='BOTH',stage_cap=10000,stage_loss=10001,ratio=2,aligned=True,
                   eligible=True,blocks=[],liquid=True,credit=1000,profit=950,
                   legs=[dict(bid=100,ask=101)],condor=dict(history=dict(touch=0,aligned=True)))
    market=dict(quality='LIVE',iv=15,regime='SIDEWAYS',
                frames=dict(day=dict(bars=[dict(close=100)]*21)),
                desk_signal=dict(decision=dict(primary='SELL_IRON_CONDOR'),breadth=dict(up=50,down=50)))
    score=assess(candidate,market,{})
    assert score['coverage']==82.5 and score['points']['Events and gaps'] is None
    assert score['label']=='NO TRADE' and score['total']>=80
    assert assess(dict(candidate,stage_loss=9000),market,{})['label']=='Strong'
    assert assess(candidate,{}, {})['total']==7.5+20
    assert assess(candidate,market,dict(bank_edge_thresholds=[91,70,80])) is None


def option(strike, qty, kind='CE', expiry='2027-01-25'):
    return dict(symbol=f'{strike}{kind}', expiry=expiry, product='NRML',
                kind=kind, strike=strike, qty=qty)


def test_inner_long_bounds_call_tail_but_is_not_an_outward_hedge():
    rows=[option(100,30),option(110,-30),option(120,-30),option(130,30)]
    result,=exposure(rows,[])
    assert result['net_short']==0 and result['unmatched']==30
    assert 'Ownership unresolved' in result['summary']


def test_expiry_and_side_are_separate():
    rows=[option(100,-60),option(110,30),option(120,30,expiry='2027-02-23'),option(90,-30,'PE')]
    ce,later,pe=exposure(rows,[])
    assert 'Unbounded' in ce['summary'] and ce['net_short']==30
    assert later['unmatched']==0
    assert 'Finite' in pe['summary'] and pe['net_short']==30


def test_shared_contract_partial_exits_count_only_remaining_fills():
    def basket(key,filled,closed):
        payload=dict(tradingsymbol='100CE',transaction_type='BUY')
        return dict(id=key,legs=[dict(filled=filled,payload=payload)],
                    exit_legs=[dict(filled=closed,payload=dict(payload,transaction_type='SELL'))])
    active=[basket('a',60,30),basket('b',30,0)]
    assert 'match LIVE ledger' in exposure([option(100,60)],active)[0]['summary']
    assert 'unresolved' in exposure([option(100,30)],active)[0]['summary']

