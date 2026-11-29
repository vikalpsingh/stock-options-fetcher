"""Frozen-candidate preflight, not an adaptive LIVE activation override."""
from datetime import datetime
from math import isfinite
from .delta_search import BANDS,WIDTHS


def validate_candidate(basket,context,readiness):
    """Revalidate reviewed contracts rather than generating a new fixed basket.

    Works for initial and resumed entry. Does not mutate selections or quantities.
    Model evidence must describe the exact selected instrument/expiry/quantity.
    """
    selection=basket['selection'];legs=basket['legs'];cfg=basket['config'];now=context['now']
    regime=readiness.get('confirmed_regime') or {}
    bands=BANDS.get(regime.get('market_regime'))
    if not regime.get('entry_allowed') or not bands:
        raise PermissionError('Adaptive entry requires a verified sideways or mild regime')
    try:
        if not datetime.fromisoformat(regime['calculated_at'])<=now<=datetime.fromisoformat(regime['valid_until']):
            raise ValueError()
    except (KeyError,TypeError,ValueError):
        raise PermissionError('Adaptive regime confirmation expired')
    if len(legs)!=4 or len({l['symbol'] for l in legs})!=4:
        raise PermissionError('Exactly four distinct reviewed contracts required')
    master={r['tradingsymbol']:r for r in context['instruments']}
    greeks={r['symbol']:r for r in (readiness.get('analytics') or {}).get('legs',[])}
    spot=float(context['spot']);widths=[];sizes=set()
    for kind in ('PE','CE'):
        pair={l['side']:l for l in legs if l['option_type']==kind}
        if set(pair)!={'BUY','SELL'}:raise PermissionError('Each side requires one short and one hedge')
        short=pair['SELL'];hedge=pair['BUY']
        if not (hedge['strike']<short['strike']<spot if kind=='PE' else spot<short['strike']<hedge['strike']):
            raise PermissionError('Adaptive protective strike ordering changed')
        width=abs(short['strike']-hedge['strike']);widths.append(width)
        if width not in WIDTHS:raise PermissionError('Adaptive hedge width is not approved')
        if abs(short['strike']-spot)<max(cfg['otm_points'],spot*cfg['min_otm_pct']/100):
            raise PermissionError('Reviewed short no longer meets configured OTM distance')
        for leg in pair.values():
            key=('short_' if leg['side']=='SELL' else 'hedge_')+kind.lower()
            m=master.get(leg['symbol']) or {};g=greeks.get(leg['symbol']) or {}
            if (selection.get(key)!=leg['symbol'] or str(m.get('expiry'))[:10]!=cfg['expiry']
                    or m.get('name')!='NIFTY' or m.get('exchange')!='NFO' or m.get('instrument_type')!=kind
                    or m.get('strike')!=leg['strike'] or m.get('instrument_token')!=leg['token']
                    or not m.get('lot_size') or leg['quantity']!=cfg['lots']*m['lot_size']):
                raise PermissionError('Reviewed contract identity or lot quantity changed')
            sizes.add(m['lot_size'])
            if (g.get('quantity')!=leg['quantity'] or g.get('side')!=leg['side']
                    or g.get('expiry')!=cfg['expiry'] or g.get('strike')!=leg['strike']):
                raise PermissionError('Greeks do not match the exact reviewed candidate')
            a=g.get('analytics') or {}
            try:
                age=(now-datetime.fromisoformat(a['asof'])).total_seconds()
                if a['quality']!='LIVE' or not 0<=age<=15:raise ValueError()
                if not all(isfinite(float(a[k])) for k in ('forward_delta','gamma','theta_per_day','vega_per_pp','iv_pct')) or a['iv_pct']<=0:raise ValueError()
            except (KeyError,TypeError,ValueError):raise PermissionError('Fresh complete Greeks required for every leg')
            if leg['side']=='SELL' and not bands[kind][0]<=abs(a['forward_delta'])<=bands[kind][1]:
                raise PermissionError('Reviewed short delta moved outside the regime band')
    if len(sizes)!=1 or len(set(widths))!=1:raise PermissionError('Matched quantities and symmetric wings required')
    return True
