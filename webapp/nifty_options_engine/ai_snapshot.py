"""Compact allowlisted snapshot from the existing page; no new market-data feed."""
import hashlib
import json
from datetime import timedelta
from app_time import to_ist, is_quote_fresh
from .ticket import number, depth_limit, build_ticket
from .readiness import monthly_view


def advisor_candidates(data, kite):
    """Reuse the scanner for 100–500 point wings, only on explicit AI analysis.

    This does not change the parent's selected strikes or normal scanner defaults.
    """
    from .optimizer import candidate_quote_keys, optimize_spreads
    from copy import deepcopy
    result=deepcopy(data);context=result['context'];selection=dict(result['selection'])
    selection.update(quick_pair='',direct_trade='',skip_strategy_validation=False,include_pe=True,include_ce=False)
    keys=set()
    for width in (100,300):
        keys.update(candidate_quote_keys(selection,context['instruments'],width,spot=context.get('spot'),now=context['now']))
    if keys:context['quotes'].update(kite.quote(sorted(keys)))
    tables={'PE':[],'CE':[]};seen=set()
    for width in (100,300):
        optimized=optimize_spreads(selection,context,{**result['config'],'default_hedge_width_points':width})
        for side,rows in optimized['tables'].items():
            for row in rows:
                if not row.get('short') or not row.get('hedge'):continue
                key=(row['short']['tradingsymbol'],row['hedge']['tradingsymbol'])
                if key not in seen:tables[side].append(row);seen.add(key)
    result['optimizer']={'tables':tables}
    return result


def pick(source, names):
    return {key:source.get(key) for key in names.split()}


def build_nifty_ai_snapshot(data, now, ttl=30, margin_estimator=None):
    now=to_ist(now);context=data['context'];cfg=data['config'];selection=data['selection']
    quotes=context['quotes'];dtv=context.get('dtv') or {};risk=data['risk']
    spot_quote=quotes.get('NSE:NIFTY 50') or {};vix_quote=quotes.get('NSE:INDIA VIX') or {}
    vetoes=[]
    # No authoritative event horizon is currently exposed by this dashboard.
    # Display that gap rather than manufacture an event-clearance approval.
    if context.get('event_coverage_verified') is not True:
        vetoes.append('Holding-period event coverage unavailable')
    if not is_quote_fresh(spot_quote,15,now):vetoes.append('NIFTY spot quote stale or missing')
    if not (context.get('market_session') or {}).get('regular_session_open'):vetoes.append('Exchange session closed or unknown')
    if dtv.get('intraday_validation')!='CONFIRMED':vetoes.append('Intraday confirmation unavailable')
    if not monthly_view(context.get('monthly'))['verified'] or (context.get('monthly') or {}).get('hard_locked'):
        vetoes.append('Monthly guard unavailable or locked')
    if risk.get('risk_status')!='PASS':vetoes.append('Portfolio risk/allocation not verified')
    try:
        if not to_ist(__import__('datetime').datetime.fromisoformat(dtv['calculated_at']))<=now<=to_ist(__import__('datetime').datetime.fromisoformat(dtv['valid_until'])):
            vetoes.append('Directional evidence stale')
    except (KeyError,ValueError,TypeError):vetoes.append('Directional evidence unavailable')
    equity=number(context.get('trading_equity'))
    per_trade=number(context.get('max_trade_loss_inr'))
    if equity is None or equity<=0:vetoes.append('Trading equity unavailable for plugin 0.5% risk limit')
    else:per_trade=min(per_trade,equity*.005) if per_trade is not None else equity*.005
    candidates=[];saved={}

    def add(ticket, sides):
        legs=ticket['legs'];blocks=list(vetoes)
        if not ticket['eligible']:blocks.append('Existing ticket checks blocked')
        if any(dtv.get(s.lower()+'_status')!='ALLOW' for s in sides):blocks.append('Directional side not ALLOW')
        if len(legs)!=len(sides)*2:return
        payloads=[]
        for leg in legs:
            quote=quotes.get('NFO:'+leg['tradingsymbol']) or {}
            depth=depth_limit(quote,leg['transaction_type'],leg['quantity'])
            if not is_quote_fresh(quote,15,now) or depth['shortfall'] or not depth['limit']:
                blocks.append('Stale quote or insufficient executable depth')
            book=(quote.get('depth') or {}).get('buy' if leg['transaction_type']=='SELL' else 'sell') or []
            if not book or (number(book[0].get('quantity')) or 0)<leg['quantity']:
                blocks.append('Top-price depth insufficient for quoted candidate economics')
            payload=next((p.copy() for p in ticket['order_payloads'] if p['tradingsymbol']==leg['tradingsymbol']),{})
            payload['price']=depth['limit'];payloads.append(payload)
        margin=None
        if margin_estimator and all(p.get('price') for p in payloads):
            try:
                response=margin_estimator(payloads)
                amounts=[number((response.get(k) or {}).get('total')) for k in ('initial','final')]
                if all(n is not None and n>0 for n in amounts):margin=max(amounts)
            except Exception:pass
        funds=number(context.get('funds'));loss=number(ticket.get('max_loss'));remaining=number(risk.get('risk_remaining'))
        current_loss=number(risk.get('current_defined_max_loss'))
        if margin is None or funds is None or margin>funds:blocks.append('Candidate basket margin unverified or insufficient')
        # Plugin's 60k default remains the more restrictive ceiling unless its methodology changes.
        cap=float(cfg['max_total_nifty_defined_loss_inr'])
        if loss is None or remaining is None or current_loss is None or loss>remaining or current_loss+loss>cap or per_trade is None or loss>per_trade:
            blocks.append('Candidate exceeds verified plugin/account risk budget')
        if any(str(o.get('status','')).upper() not in {'COMPLETE','CANCELLED','REJECTED'} for o in context.get('orders',[])):
            blocks.append('Pending NIFTY order requires reconciliation')
        identity=hashlib.sha256(json.dumps(ticket['selection'],sort_keys=True,default=str).encode()).hexdigest()[:20]
        compact_legs=[pick(leg,'tradingsymbol transaction_type strike quantity lot_size bid ask expiry option_type') for leg in legs]
        candidate=dict(candidate_id=identity,strategy=ticket['strategy_type'],expiry=ticket['expiry'],dte=ticket['dte'],
            lots=int(selection['lots']),legs=compact_legs,credit_inr=ticket['net_credit'],max_profit_inr=ticket['net_max_profit'],
            max_loss_inr=loss,estimated_cost_inr=ticket['estimated_fees'],margin_inr=margin,
            quote_timestamps=[str((quotes.get('NFO:'+l['tradingsymbol']) or {}).get('timestamp') or '') for l in legs],
            eligible=not blocks,risk_vetoes=list(dict.fromkeys(blocks)),short_delta=None,hedge_delta=None,estimated_slippage_inr=None)
        candidates.append(candidate);saved[identity]=ticket['selection']

    tables=(data.get('optimizer') or {}).get('tables') or {}
    top={}
    for side in ('PE','CE'):
        rows=sorted((r for r in tables.get(side,[]) if r.get('ticket') and r.get('short') and r.get('hedge')),
                    key=lambda r:(r.get('eligible',False),r['score']),reverse=True)[:5]
        top[side]=rows
        for row in rows:add(row['ticket'],[side])
    if top['PE'] and top['CE']:
        pe,ce=top['PE'][0]['ticket']['selection'],top['CE'][0]['ticket']['selection']
        combined={**selection,'include_pe':True,'include_ce':True,'quick_pair':'','direct_trade':'',
                  'short_pe':pe['short_pe'],'hedge_pe':pe['hedge_pe'],'short_ce':ce['short_ce'],'hedge_ce':ce['hedge_ce']}
        add(build_ticket(combined,context,cfg,for_execution=False),['PE','CE'])
    snapshot=dict(asof_ist=now.isoformat(),valid_until=(now+timedelta(seconds=ttl)).isoformat(),mode=selection['mode'],
        market=dict(spot=context.get('spot'),spot_timestamp=str(spot_quote.get('timestamp') or ''),ohlc=spot_quote.get('ohlc'),
            vix=context.get('vix'),vix_timestamp=str(vix_quote.get('timestamp') or ''),session=context.get('market_session')),
        sentiment=context.get('mmi') or {'value':None,'signal':dtv.get('mmi_recommendation')},trend=pick(dtv,'adx14 plus_di minus_di er5 er10 rsi14 ema20 ema_slope atr14 atr_pct return_5d market_regime daily_regime ce_status pe_status intraday_validation data_asof calculated_at'),
        intraday=pick(dtv.get('intraday') or {},'vwap gap_pct asof continuation'),
        candles_5m=dtv.get('candles_5m'),candles_15m=dtv.get('candles_15m'),
        daily_candles=dtv.get('daily_candles'),
        risk={**pick(risk,'current_defined_max_loss risk_remaining risk_cap risk_status'),
              'available_margin':context.get('funds'),'trading_equity':equity,'per_trade_risk_limit':per_trade,'monthly':monthly_view(context.get('monthly'))['display_state']},
        positions=[pick(p,'tradingsymbol quantity average_price last_price pnl product expiry strike option_type') for p in context.get('broker_positions',context.get('positions',[]))],
        candidates=candidates,market_news=[],data_quality=['Verified news, event calendar, hourly trend and calibrated POP unavailable'],
        risk_vetoes=vetoes,requested_modes=['INTRADAY','POSITIONAL'])
    import logging
    logging.getLogger(__name__).info('NIFTY_AI candidates pe=%s ce=%s condor=%s',
        sum(c['strategy']=='BULL_PUT_SPREAD' for c in candidates),sum(c['strategy']=='BEAR_CALL_SPREAD' for c in candidates),sum(c['strategy']=='IRON_CONDOR' for c in candidates))
    encoded=json.dumps(snapshot,sort_keys=True,default=str,allow_nan=False)
    snapshot=json.loads(encoded);snapshot['snapshot_id']=hashlib.sha256(encoded.encode()).hexdigest()
    return snapshot,saved
