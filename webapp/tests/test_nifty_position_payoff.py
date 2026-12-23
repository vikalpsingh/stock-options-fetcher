from datetime import datetime, timezone
from math import inf
import pytest
from nifty_options_engine.position_payoff import analyze, groups
from nifty_options_engine.reconciliation import reconcile_nifty_hedge_allocations
from nifty_options_engine.payoff_panel import panels


def legs(width=100,put=65,call=65):
    raw=[dict(account_id='A',expiry='2027-01-05',strike=k,quantity=q,average_price=p,
              option_type=t,tradingsymbol=f'NIFTY{k}{t}',lot_size=65,product='NRML')
         for k,q,p,t in [(24900,put,10,'PE'),(25000,-65,30,'PE'),
                         (25200,-65,30,'CE'),(25200+width,call,10,'CE')]]
    return reconcile_nifty_hedge_allocations(raw,[])['positions']


@pytest.mark.parametrize('rows,kind',[
    (legs(),'BALANCED IRON CONDOR'),(legs(200),'ASYMMETRIC IRON CONDOR'),
    (legs(put=30),'PARTIALLY HEDGED'),(legs(call=130),'ASYMMETRIC IRON CONDOR'),
    (legs()[:2],'BULL PUT SPREAD'),(legs()[2:],'BEAR CALL SPREAD')])
def test_chart_vertices(rows,kind):
    d=analyze(rows,25100)
    assert d['strategy']==kind
    assert {r['strike'] for r in rows}|set(d['roots']) <= set(dict(d['points']))
    for x,y in d['points']:
        assert y==pytest.approx(sum(r['quantity']*((max(x-r['strike'],0) if r['option_type']=='CE'
            else max(r['strike']-x,0))-r['average_price']) for r in rows),abs=1e-7)
    for k in d['roots']:
        assert dict(d['points'])[k]==pytest.approx(0)


def test_extrema_and_tails():
    d=analyze(legs(),25100)
    assert (d['peak'],d['loss'],d['zones'],d['roots'])==(2600,3900,[(25000,25200)],[24960,25240])
    partial=analyze(legs(put=30),25100)
    assert partial['uncovered']==35 and partial['coverage']==pytest.approx(9500/130)
    assert partial['loss']==65*25000-30*24900-partial['credit']
    excess=analyze(legs(call=130),25100)
    assert excess['peak']==inf and not excess['zones'] and excess['excess']==65
    assert len(excess['roots'])==3
    assert analyze(legs(call=30),25100)['loss']==inf


def test_groups_missing_prices_and_crossing():
    rows=legs()
    rows[0]['realised']=100
    assert analyze(rows,25100)['peak']==2700
    assert len(groups(rows+[dict(rows[0],account_id='B'),dict(rows[1],expiry='2027-01-12')]))==3
    ctx=dict(now=datetime.now(timezone.utc),quotes={},spot=24960)
    html=panels(rows,ctx,{'max_loss_per_lot':1000})
    for text in ['within 0.5%', 'beyond 25000 PE','stale','per-lot loss','localStorage']:
        assert text.lower() in html.lower()
    rows[0]['average_price']=None
    html=panels(rows,ctx,{})
    full, wings = html.split('</details>',1)
    assert '<svg ' not in full and 'Entry premium' in full
    pe,ce = wings.split('</template>',1)
    assert '<svg ' not in pe and 'Entry premium' in pe
    assert '<svg ' in ce and 'BEAR CALL SPREAD' in ce


def test_selection_payoffs_and_settlement_ticks():
    html=panels(legs(),dict(now=datetime.now(timezone.utc),quotes={},spot=25100),{})
    full,pe,ce=html.split('<template')[:3]
    for view,values,prices in [
        (full,['2,600.00','3,900.00','24,960.00','25,240.00'],['24,900','25,000','25,200','25,300']),
        (pe,['1,300.00','5,200.00','24,980.00'],['24,900','25,000']),
        (ce,['1,300.00','5,200.00','25,220.00'],['25,200','25,300'])]:
        assert all(v in view for v in values)
        assert view.count('class="pf-strike"')==len(prices)
        assert all('>'+k+'</text>' in view for k in prices)
        assert 'Markets can move in any direction.' in view
        assert 'Follow the market without bias.' in view
        assert '>B ' in view and '>S ' in view


def test_dense_payoff_keeps_one_row_and_scales_hover_axis():
    from xml.etree import ElementTree
    import json
    from nifty_options_engine.payoff_chart import chart
    rows = [dict(legs()[0], strike=24000+i*50) for i in range(20)]
    html = chart(analyze(rows, 26000), rows, 26000, wide=True)
    svg = ElementTree.fromstring(html[html.index('<svg'):html.index('</svg>')+6])
    ticks = svg.findall('text[@class="pf-strike"]')
    assert len(ticks) == len(rows)
    assert len({tick.get('y') for tick in ticks}) == 1
    centers = [float(tick.get('x')) for tick in ticks]
    assert all(b-a >= 47.99 for a,b in zip(centers, centers[1:]))
    width = int(svg.get('viewBox').split()[2])
    assert width > 820 and json.loads(svg.get('data-payoff'))['axisWidth'] == width-140

def test_all_manual_subsets():
    from itertools import combinations
    from nifty_options_engine.payoff_selection import selected_view, snapshot
    from nifty_options_engine.payoff_panel import cash, fmt
    rows=legs()
    now=datetime.now(timezone.utc)
    for i,r in enumerate(rows):
        r['pnl']=10*(i+1)
    for size in range(1,5):
        for subset in combinations(rows,size):
            data=snapshot(subset,dict(quotes={},spot=25100))
            html=selected_view(data,'A',now,{})
            model=analyze(reconcile_nifty_hedge_allocations(list(subset),[])['positions'],25100)
            assert 'P&amp;L '+cash(sum(r['pnl'] for r in subset)) in html
            assert 'Max loss<b>'+cash(model['loss']) in html
            assert 'Max profit<b>'+cash(max(0,model['peak'])) in html
            assert all(fmt(k) in html for k in model['roots'])
            assert html.count('class="pf-strike"')==size
    with pytest.raises(ValueError):
        selected_view(dict(data,legs=[rows[0],dict(rows[1],expiry='2027-02-01')]),'A',now,{})


def test_volatility_and_protection_priority():
    from nifty_options_engine.payoff_selection import balance
    now=datetime(2026,12,18,5,tzinfo=timezone.utc)
    ctx=dict(now=now,quotes={k:dict(timestamp=now) for k in ('NSE:NIFTY 50','NSE:INDIA VIX')})
    rows=legs()[:2]
    def advice(vix,selection):
        return balance(selection,analyze(selection,26000),dict(ctx,vix=vix),26000)
    assert 'BUY 27,100 CE' in advice(12,rows)
    assert 'inside the volatility range' in advice(30,rows)
    assert 'Priority' in advice(30,legs(put=30))
    assert 'Refresh' in advice(None,rows)
    ctx['quotes']['NSE:INDIA VIX']={}
    assert 'Refresh' in advice(12,rows)
