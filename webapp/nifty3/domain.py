"""Listed-instrument selection and strict NIFTY 3.0 preview policy."""
from datetime import date, datetime, timezone
import math
from app_time import to_ist, is_quote_fresh
from nifty_options_engine.ticket import build_ticket, depth_limit

DEFAULTS=dict(min_dte=20,portfolio_loss_cap=60000.,min_net_credit=2000.,max_loss_per_lot=10000.,strategy='IRON_CONDOR',expiry='',lots=1,otm_points=500.,min_otm_pct=2.,
    hedge_width=300.,profit_target=1200.,loss_trigger=2450.,scaling='PER_SETUP',
    execution_mode='PAPER',holding_mode='INTRADAY',entries_enabled=True,
    analytics_rate_pct=6.,analytics_rate_date='',directional_stress_budget=5000.,iv_stress_budget=3000.,
    strike_selection='TREND_ADJUSTED',adjustment_factor=.10)


def configuration(raw=None, now=None):
    raw=raw or {}
    if set(raw)-set(DEFAULTS):raise ValueError('Unknown NIFTY-Research setting')
    c={**DEFAULTS,**raw}
    if c['strike_selection'] not in {'FIXED_OTM','TREND_ADJUSTED','VOLATILITY_ADAPTIVE'}:raise ValueError('Invalid strike selection mode')
    if isinstance(c['adjustment_factor'],bool) or float(c['adjustment_factor']) not in {.05,.10,.15}:raise ValueError('Choose 5%, 10% or 15% adjustment factor')
    c['adjustment_factor']=float(c['adjustment_factor'])
    if c['strike_selection']=='VOLATILITY_ADAPTIVE' and c['execution_mode']=='LIVE':raise ValueError('VOLATILITY_ADAPTIVE is PAPER-only until out-of-sample validation')
    # Fixed user-authorized modelling assumptions, not a market rate feed.
    # Refresh the assumption date in IST; never rewrite market quote timestamps.
    c.update(analytics_rate_pct=6., analytics_rate_date=to_ist(now or datetime.now(timezone.utc)).date().isoformat(),
             directional_stress_budget=5000., iv_stress_budget=3000.)
    if c['strategy'] not in {'IRON_CONDOR','BULL_PUT_SPREAD','BEAR_CALL_SPREAD'}:raise ValueError('Unsupported strategy')
    if isinstance(c['lots'],bool) or str(c['lots']) not in {'1','2','4','6'}:raise ValueError('Choose 1, 2, 4 or 6 lots')
    c['lots']=int(c['lots'])
    for k in ('otm_points','min_otm_pct','hedge_width','profit_target','loss_trigger','portfolio_loss_cap','min_net_credit','max_loss_per_lot'):
        if isinstance(c[k],bool):raise ValueError('Invalid '+k)
        c[k]=float(c[k])
        if not math.isfinite(c[k]) or c[k]<=0:raise ValueError('Positive finite '+k+' required')
    if isinstance(c['min_dte'],bool) or float(c['min_dte'])!=int(float(c['min_dte'])) or not 20<=int(float(c['min_dte']))<=45:raise ValueError('Minimum DTE must be an integer from 20 to 45')
    c['min_dte']=int(float(c['min_dte']))
    if c['otm_points']<500 or c['min_otm_pct']<2:raise ValueError('Minimum OTM is both 500 points and 2%')
    if c['scaling'] not in {'PER_SETUP','PER_LOT'}:raise ValueError('Invalid scaling')
    if c['execution_mode'] not in {'PAPER','LIVE'}:raise ValueError('Choose PAPER or LIVE')
    if c['holding_mode']!='INTRADAY':raise ValueError('Only the intraday policy is implemented')
    if not isinstance(c['entries_enabled'],bool):raise ValueError('Invalid entries permission')
    if c['expiry']:date.fromisoformat(c['expiry'])
    return c


def expiries(master,now,min_dte=20):
    grouped={}
    for r in master:
        if r.get('name')!='NIFTY' or r.get('exchange')!='NFO' or r.get('instrument_type') not in {'PE','CE'}:continue
        expiry=str(r.get('expiry') or '')[:10]
        try:dte=(date.fromisoformat(expiry)-to_ist(now).date()).days
        except ValueError:continue
        if dte<0:continue
        grouped.setdefault(expiry,[]).append(r)
    return [dict(expiry=e,dte=(date.fromisoformat(e)-to_ist(now).date()).days,
        lot_sizes=sorted({int(r.get('lot_size') or 0) for r in rows}),contracts=len(rows),
        classification='UNVERIFIED',eligible=min_dte<=(date.fromisoformat(e)-to_ist(now).date()).days<=45)
        for e,rows in sorted(grouped.items())]


def generate(config,master,spot,now,trend=None):
    c=configuration(config,now);spot=float(spot)
    if not math.isfinite(spot) or spot<=0:raise ValueError('Verified positive NIFTY spot required')
    dte=(date.fromisoformat(c['expiry'])-to_ist(now).date()).days
    if not c['min_dte']<=dte<=45:raise ValueError('Expiry must meet configured minimum DTE through 45 calendar days')
    # User-authorized NIFTY3-only floor: closer strikes increase exposure.
    # Larger configured distances still win; shared risk/hedge checks remain.
    distance=max(c['otm_points'],spot*c['min_otm_pct']/100)
    from .trend_selection import adjustment
    trend_shift=adjustment(trend,now)
    expected_move=None
    if c['strike_selection']=='FIXED_OTM':trend_shift.update(PE=0,CE=0,reason='Fixed OTM baseline; no directional adjustment.')
    elif c['strike_selection']=='VOLATILITY_ADAPTIVE' and any(trend_shift[k] for k in ('PE','CE')):
        iv=float((trend or {}).get('atm_iv_pct') or 0)
        if not math.isfinite(iv) or iv<=0:raise ValueError('Verified expiry-specific IV required for adaptive selection')
        expected_move=spot*iv/100*math.sqrt(dte/365)
        # Only exact listed targets are allowed below; the existing universe uses 100-point strikes.
        shift=math.ceil(expected_move*c['adjustment_factor']/100)*100
        for side in ('PE','CE'):
            if trend_shift[side]:trend_shift[side]=shift
        trend_shift['reason']='PAPER research: threatened wing adjusted by listed 100-point increments from the original baseline.'
    sides=['PE','CE'] if c['strategy']=='IRON_CONDOR' else ['PE'] if c['strategy']=='BULL_PUT_SPREAD' else ['CE']
    legs=[];selection=dict(mode=c['execution_mode'],lots=str(c['lots']),expiry=c['expiry'],auto_best=False,include_pe='PE' in sides,include_ce='CE' in sides)
    for side in sides:
        rows=[r for r in master if r.get('name')=='NIFTY' and r.get('exchange')=='NFO' and r.get('instrument_type')==side and str(r.get('expiry'))[:10]==c['expiry'] and float(r.get('strike') or 0)%100==0]
        sign=1 if side=='CE' else -1
        def outward(target):
            options=[r for r in rows if sign*(float(r['strike'])-target)>=0]
            if not options:raise ValueError('No listed outward '+side+' strike for '+str(target))
            return min(options,key=lambda r:sign*float(r['strike']))
        short=outward(spot+sign*distance)
        if trend_shift[side]:
            target=float(short['strike'])+sign*trend_shift[side]
            short=next((r for r in rows if float(r['strike'])==target),None)
            if short is None:raise ValueError('No listed strike for exact 100-point interval trend adjustment; no basket generated')
        hedge=outward(float(short['strike'])+sign*c['hedge_width'])
        for action,row,key in [('BUY',hedge,'hedge_'),('SELL',short,'short_')]:
            if not row.get('instrument_token') or not row.get('lot_size') or not row.get('tick_size'):raise ValueError('Missing instrument metadata')
            selection[key+side.lower()]=row['tradingsymbol']
            legs.append(dict(symbol=row['tradingsymbol'],token=row['instrument_token'],strike=float(row['strike']),option_type=side,side=action,expiry=c['expiry'],lot_size=int(row['lot_size']),quantity=c['lots']*int(row['lot_size']),tick_size=float(row['tick_size'])))
    if len({r['lot_size'] for r in legs})!=1:raise ValueError('Basket lot sizes do not match')
    scale=c['lots'] if c['scaling']=='PER_LOT' else 1
    return dict(config=c,selection=selection,legs=legs,spot=spot,dte=dte,distance=distance,trend_adjustment=trend_shift,expected_move=expected_move,
        target=c['profit_target']*scale,loss_trigger=c['loss_trigger']*scale)


def preview(basket,context,risk_config):
    """Shared entry risk checks plus stricter liquidity/margin/freshness policy.

    No legacy PAPER freshness or advisory margin exemption is applied here.
    No risk settings are increased to permit six lots.
    """
    risk_config=execution_risk_config(risk_config,basket['config'])
    ticket=build_ticket(basket['selection'],context,{**risk_config,'nifty3_research_50_grid':True}
        if basket['config']['strike_selection']=='VOLATILITY_ADAPTIVE' and basket['config']['execution_mode']=='PAPER' else risk_config)
    reasons=[r['name']+': '+r['reason'] for r in ticket['checks'] if r['status']=='BLOCK']
    now=to_ist(context['now']);quotes=context['quotes'];credit=0.;legs=[]
    age_limit=risk_config['nifty3_entry_age']
    closed=context.get('market_session',{}).get('status')=='MARKET_CLOSED'
    indicative=closed;prices_complete=True
    for leg in basket['legs']:
        q=quotes.get('NFO:'+leg['symbol'],{});depth=depth_limit(q,leg['side'],leg['quantity'])
        if not closed and not is_quote_fresh(q,age_limit,now):reasons.append(leg['symbol']+f': quote older than {age_limit} seconds or missing timestamp')
        if depth['shortfall'] or not depth['limit']:reasons.append(leg['symbol']+': insufficient executable depth')
        price=depth['limit']
        basis='QUOTED_DEPTH'
        if closed and not price:
            try:ltp=float(q.get('last_price') or 0)
            except (ValueError,TypeError):ltp=0
            price=ltp if math.isfinite(ltp) and ltp>0 else None
            basis='LAST_TRADED_PRICE_INDICATIVE'
        if price:credit+=(1 if leg['side']=='SELL' else -1)*price*leg['quantity']
        else:prices_complete=False
        legs.append({**leg,'limit':depth['limit'],'valuation_price':price,'price_basis':basis,'ltp':q.get('last_price'),'depth_quantity':depth['displayed_quantity'],'quote_timestamp':str(q.get('timestamp') or '')})
    widths=[]
    for side in ('PE','CE'):
        pair=[r for r in legs if r['option_type']==side]
        if pair:widths.append(abs(pair[0]['strike']-pair[1]['strike']))
    exposure=max(widths)*legs[0]['quantity'];costs=ticket.get('estimated_fees')
    if costs is None or not math.isfinite(float(costs)):reasons.append('Estimated charges unavailable');costs=None
    net=credit-costs if costs is not None and prices_complete else None
    maximum=max(0,exposure-credit+costs) if costs is not None and prices_complete else None
    if net is None or net<basket['config'].get('min_net_credit',2000):reasons.append('Net executable credit after costs is below configured minimum')
    if maximum is None or maximum/basket['config']['lots']>basket['config'].get('max_loss_per_lot',10000):reasons.append('Maximum loss per lot exceeds configured limit')
    from .capital import assess
    capital=assess(context.get('margin'),maximum,context.get('broker_available_margin'),context.get('broker_available_funds'))
    reasons.extend(capital['reasons'])
    if credit<=0 or credit/exposure<.08:reasons.append('Minimum executable credit/width ratio is 8%')
    if net is None or net<basket['target']:reasons.append('Target exceeds attainable estimated net profit')
    if not context.get('margin') or not context.get('funds') or context['margin']>context['funds']:reasons.append('Verified basket margin must fit available funds')
    if not context.get('market_session',{}).get('new_entries_allowed'):reasons.append('Exchange session does not permit new entries')
    if not basket['config']['entries_enabled']:reasons.append('New entries disabled')
    # Conservative executable prices can increase loss beyond the LTP-based
    # shared ticket: compare the additional amount with its remaining budget.
    risk=ticket.get('risk') or {}
    cap=float(risk_config['max_total_nifty_defined_loss_inr'])
    current=risk.get('current_defined_max_loss')
    if current is None:reasons.append('Current portfolio risk requires verification')
    elif maximum is None or float(current)+maximum>cap:reasons.append('Full executable basket loss exceeds portfolio cap')
    pop=None;breakevens={}
    try:vix=float(context.get('vix') or 0)
    except (TypeError,ValueError):vix=0
    quantity=legs[0]['quantity']
    if net is not None and 0<net/quantity<min(widths) and math.isfinite(vix) and vix>0:
        from trade_opportunity_engine import terminal_otm_probability
        probabilities=[]
        for side in ('PE','CE'):
            short=next((l for l in legs if l['side']=='SELL' and l['option_type']==side),None)
            if short:
                level=short['strike']+(-1 if side=='PE' else 1)*net/quantity
                breakevens[side]=level
                probabilities.append(terminal_otm_probability(basket['spot'],level,basket['dte'],vix/100,side))
        if all(p is not None for p in probabilities):pop=max(0,min(100,sum(probabilities)-(100 if len(probabilities)==2 else 0)))
    from .direction import suggestion
    direction=suggestion(context.get('dtv'), context.get('market_session'), context['now'])
    from .cmp_entry import terms
    cmp_terms=terms(basket['config'], legs, maximum, exposure, None if current is None else cap-float(current), basket['target'])
    return {**basket,'cmp_terms':cmp_terms,'directional_guidance':direction,'entry_quote_seconds':age_limit,
        'trend_advisory':any(r['name'].startswith('Directional Trend Veto ') and r['status']=='WARNING' for r in ticket['checks']),'legs':legs,'gross_credit':credit if prices_complete else None,'estimated_costs':costs,'net_credit':net,
        'maximum_profit':net,'pop_pct':pop,'breakevens':breakevens,
        'pop_basis':'Expiry-only lognormal estimate using India VIX as a constant volatility proxy, 6.5% rate, net-credit breakevens; not intraday target probability or historical win rate.',
        'valuation_status':'MARKET CLOSED — INDICATIVE LAST AVAILABLE PRICES' if indicative else 'CURRENT QUOTED DEPTH',
        'market_session':context.get('market_session',{}),
        'maximum_loss':maximum,'margin':context.get('margin'),'available_funds':capital['available_funds'],
        'available_margin':capital['available_margin'],'margin_limit':capital['margin_limit'],'capital_check':capital,
        'target_close_debit':credit-basket['target']-costs if costs is not None else None,
        'reasons':list(dict.fromkeys(reasons)),'risk_eligible':not reasons,
        'execution_enabled':basket['config']['execution_mode']=='LIVE' and not reasons,
        'execution_blocker':'LIVE entry requires explicit confirmation and fresh checks. Automated exits and PAPER fill simulator are not activated.'}


def execution_risk_config(base, settings):
    """NIFTY3-only policy passed server-side; other tickets retain legacy OTM."""
    c=configuration(settings)
    return {**base,'max_total_nifty_defined_loss_inr':c['portfolio_loss_cap'],
            'nifty3_otm_points':c['otm_points'],'nifty3_otm_pct':c['min_otm_pct'],
            'nifty3_min_dte':c['min_dte'],
            # LIVE reloads the selected book before margin calculation. A wider
            # window tolerates slower updates but can expose older resting depth.
            'nifty3_entry_age':min(30 if c['execution_mode']=='LIVE' else 15,base.get('max_quote_age_seconds',120))}
