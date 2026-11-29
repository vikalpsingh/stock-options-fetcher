"""PAPER research candidate search. Quotes and Greeks are never invented."""
from copy import deepcopy
from datetime import datetime,time
from itertools import product
from math import sqrt,isfinite
from .market_analytics import midpoint,IST
from .options_analytics import analytics
from nifty_options_engine.ticket import depth_limit

WIDTHS=(100,150,200,250,300)
BANDS={'SIDEWAYS':{'PE':(.15,.20),'CE':(.15,.20)},
       'MILD_BULLISH':{'PE':(.15,.20),'CE':(.10,.15)},
       'MILD_BEARISH':{'PE':(.10,.15),'CE':(.15,.20)}}


def candidates(rows,spot,expected_move,regime,lots,costs,min_distance):
    """Symmetric listed wings, actual units; no quantity reduction or shifting twice."""
    if regime not in BANDS:return []
    if not all(isfinite(x) and x>0 for x in (spot,expected_move,lots,min_distance)) or costs is None or not isfinite(costs) or costs<0:
        return []
    pairs={'PE':[],'CE':[]}
    for kind in pairs:
        lo,hi=BANDS[regime][kind];direction=-1 if kind=='PE' else 1
        for short in rows:
            if short['option_type']!=kind or not lo<=abs(short['analytics']['forward_delta'])<=hi:continue
            if direction*(short['strike']-spot)<max(min_distance,.75*expected_move):continue
            for width in WIDTHS:
                for hedge in rows:
                    if hedge['option_type']!=kind or hedge['expiry']!=short['expiry'] or hedge['lot_size']!=short['lot_size']:continue
                    if hedge['strike']!=short['strike']+direction*width:continue
                    if short['sell_limit'] is None or hedge['buy_limit'] is None:continue
                    pairs[kind].append((short,hedge,width))
    found=[]
    for pe,ce in product(pairs['PE'],pairs['CE']):
        ps,ph,pw=pe;cs,ch,cw=ce
        if pw!=cw or ps['expiry']!=cs['expiry'] or ps['lot_size']!=cs['lot_size']:continue
        quantity=lots*ps['lot_size']
        credit=(ps['sell_limit']+cs['sell_limit']-ph['buy_limit']-ch['buy_limit'])*quantity
        if credit<=0 or credit>=pw*quantity:continue  # Invalid executable spread economics.
        net=credit-costs;loss=max(0,pw*quantity-credit+costs)
        efficiency=100*credit/(pw*quantity)
        if net<=0 or efficiency<25 or loss/lots>10000 or loss>25000:continue
        legs=[dict(l,side=side,quantity=quantity) for l,side in ((ph,'BUY'),(ps,'SELL'),(ch,'BUY'),(cs,'SELL'))]
        delta=sum((1 if l['side']=='BUY' else -1)*l['analytics']['forward_delta'] for l in legs)
        # Research ranking prioritizes neutrality then loss; not highest premium.
        found.append(dict(legs=legs,width=pw,net_credit=net,maximum_loss=loss,
            credit_efficiency_pct=efficiency,normalized_delta=delta,
            lower_breakeven=ps['strike']-net/quantity,upper_breakeven=cs['strike']+net/quantity,
            ranking=(abs(delta),loss,-efficiency,ps['symbol'],cs['symbol'])))
    return sorted(found,key=lambda r:r['ranking'])


def search(kite,master,basket,readiness,now):
    cfg=basket['config'];regime=readiness.get('confirmed_regime') or {}
    iv=(readiness.get('analytics') or {}).get('expiry_iv') or {}
    failure=lambda reason:dict(candidates=[],reasons=[reason],execution_permitted=False)
    if cfg['execution_mode']!='PAPER':return failure('Dynamic candidate search is PAPER-only')
    if cfg['strategy']!='IRON_CONDOR':return failure('Dynamic candidate search currently supports iron condors only')
    if not regime.get('entry_allowed') or regime.get('market_regime') not in BANDS:return failure('Verified sideways or mild regime required')
    try:
        at=datetime.fromisoformat(iv['asof']);forward=iv['forward']['price']
        if iv['quality']!='LIVE' or not 0<=(now-at).total_seconds()<=15:return failure('Fresh expiry IV required')
        years=(datetime.combine(datetime.fromisoformat(cfg['expiry']).date(),time(15,30),IST)-at).total_seconds()/(365*86400)
        expected=basket['spot']*iv['atm_iv']/100*sqrt(years)
    except (KeyError,TypeError,ValueError):return failure('Invalid expiry forward or IV')
    instruments=[r for r in master if r.get('name')=='NIFTY' and r.get('exchange')=='NFO' and str(r.get('expiry'))[:10]==cfg['expiry'] and r.get('instrument_type') in {'PE','CE'}
                 and 0<abs(float(r['strike'])-basket['spot'])<=max(3*expected,basket['distance'])+300]
    quotes={}
    for offset in range(0,len(instruments),100):
        quotes.update(kite.quote(['NFO:'+r['tradingsymbol'] for r in instruments[offset:offset+100]]))
    rows=[];invalid=0
    for instrument in instruments:
        try:
            q=quotes['NFO:'+instrument['tradingsymbol']];b,a,qt,_=midpoint(q,now,True)
            if abs((qt-at).total_seconds())>2 or (a-b)/((a+b)/2)>.10:raise ValueError('Spread/time mismatch')
            size=int(instrument['lot_size']);qty=cfg['lots']*size
            if size<=0 or not instrument.get('instrument_token') or not instrument.get('tick_size'):raise ValueError('Invalid metadata')
            g=analytics(forward,float(instrument['strike']),years,float(iv['rate_pct'])/100,b,a,instrument['instrument_type'])
            buy=depth_limit(q,'BUY',qty);sell=depth_limit(q,'SELL',qty)
            rows.append(dict(symbol=instrument['tradingsymbol'],strike=float(instrument['strike']),option_type=instrument['instrument_type'],
                expiry=cfg['expiry'],lot_size=size,token=instrument['instrument_token'],tick_size=instrument['tick_size'],analytics=g,
                buy_limit=buy['limit'] if not buy['shortfall'] else None,sell_limit=sell['limit'] if not sell['shortfall'] else None))
        except (KeyError,ValueError,TypeError,IndexError):invalid+=1
    ranked=candidates(rows,basket['spot'],expected,regime['market_regime'],cfg['lots'],basket.get('estimated_costs'),basket['distance'])
    return dict(candidates=ranked[:12],expected_move=expected,invalid_contracts=invalid,
                reasons=[] if ranked else ['NO TRADE: no listed delta/OTM/width/credit/loss combination passes'],
                execution_permitted=False,ranking_basis='Research: delta neutrality, then maximum loss, then credit efficiency. Historical expectancy unavailable.')


def basket_from_candidate(original,candidate):
    result=deepcopy(original);result['legs']=deepcopy(candidate['legs'])
    for leg in result['legs']:
        key=('short_' if leg['side']=='SELL' else 'hedge_')+leg['option_type'].lower()
        result['selection'][key]=leg['symbol']
    result['selected_dynamic_width']=candidate['width']
    return result
