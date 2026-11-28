"""Read-only Smart Entry risk evidence; never converts manual warnings to approval.

Hedge PASS means a planned NEW purchase, not permission to submit a short.
Existing hedge holdings are not reused/reserved here. Actual fill allocation is
still mandatory in the protected execution service before any short submission.
"""
from datetime import date
from agentic_dhan_smart_entry import number, fresh
from trade_hedged_order_builder import protective_contracts


def read_agent_monthly_snapshot(path, account, now):
    """Read existing ledger only; never create/recompute a risk snapshot here."""
    import sqlite3
    from pathlib import Path
    try:
        with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
            db.row_factory=sqlite3.Row
            row=db.execute('SELECT * FROM monthly_risk_ledger WHERE account_id=? AND month_key=?',
                           (account,now.strftime('%Y-%m'))).fetchone()
        return dict(row) if row else {}
    except sqlite3.Error:
        return {}


def evaluate(account, preview, *, instruments, quotes, orders, config, monthly, now):
    gates={key:False for key in ('contracts','hedge','capital','margin','liquidity',
                                  'slippage','max_loss','pending_orders','account_loss_budget')}
    reasons={key:'Missing or invalid verified evidence' for key in gates}
    result=dict(gates=gates,gate_reasons=reasons,risk_asof=now.isoformat())
    def mark(key,ok,reason):
        gates[key]=bool(ok);reasons[key]=reason
    try:
        short=preview['short_symbol'];hedge=preview['hedge_symbol']
        matches=lambda symbol:[i for i in instruments if i.get('exchange')=='NFO' and i.get('tradingsymbol')==symbol]
        shorts,longs=matches(short),matches(hedge)
        if len(shorts)!=1 or len(longs)!=1:raise ValueError('Ambiguous instrument')
        s,h=shorts[0],longs[0]
        qty=number(preview['quantity']);lot=number(s['lot_size'])
        valid=qty>0 and qty==int(qty) and lot>0 and lot==int(lot) and qty%lot==0
        valid=valid and bool(s.get('name')) and s['name']==preview['symbol']
        valid=valid and all(number(i['instrument_token'])>0 and number(i['tick_size'])>0 for i in (s,h))
        valid=valid and str(s['expiry'])[:10]==str(preview['expiry'])[:10] and date.fromisoformat(str(s['expiry'])[:10])>now.date()
        valid=valid and any(i['tradingsymbol']==hedge for i in protective_contracts(s,[h]))
        payloads=preview['order_payloads']
        valid=valid and len(payloads)==2
        valid=valid and all(p.get('exchange')=='NFO' and p.get('product')=='NRML' and p.get('order_type')=='LIMIT'
            and number(p.get('quantity'))==qty for p in payloads)
        valid=valid and [(p['tradingsymbol'],p['transaction_type']) for p in payloads]==[(hedge,'BUY'),(short,'SELL')]
        mark('contracts',valid,'Instrument master, expiry, lot and ordered payload identity '+('verified' if valid else 'mismatch'))
        mark('hedge',valid,'New same-expiry hedge purchase planned; short still requires actual hedge fills')
        if not valid:return result
        terminal={'COMPLETE','CANCELLED','REJECTED'}
        if not isinstance(orders,list):raise ValueError('Order snapshot unavailable')
        conflict=any(o.get('tradingsymbol') in {short,hedge} and str(o.get('status','')).upper() not in terminal for o in orders)
        mark('pending_orders',not conflict,'Both-leg orders checked; unknown/nonterminal status blocks regardless of side or product')
        fees=number(preview['estimated_fees'])
        if fees<0:raise ValueError('Invalid charges')
        prices={};liquid=True;bounded=True
        for symbol,instrument,book_side,payload in ((hedge,h,'sell',payloads[0]),(short,s,'buy',payloads[1])):
            q=quotes.get('NFO:'+symbol) or {}
            if not fresh(q.get('timestamp'),now,15):raise ValueError('Stale quote')
            bid=number(q['depth']['buy'][0]['price']);ask=number(q['depth']['sell'][0]['price'])
            if not 0<bid<=ask:raise ValueError('Crossed or invalid book')
            # Conservative initial automation limits: <=2% spread, <=1% sweep
            # from best price; full selected quantity required. Manual unchanged.
            liquid &= (ask-bid)/((ask+bid)/2)<=.02
            best=ask if book_side=='sell' else bid;remaining=qty;value=0.;worst=best
            levels=q['depth'][book_side]
            previous=best
            for level in levels:
                price=number(level['price']);size=number(level['quantity'])
                if size<0 or size!=int(size) or price<=0:raise ValueError('Invalid depth')
                if (book_side=='sell' and price<previous) or (book_side=='buy' and price>previous):raise ValueError('Unsorted book')
                previous=price
                take=min(remaining,size);value+=take*price;remaining-=take
                if take:worst=price
                if remaining==0:break
            liquid &= remaining==0
            limit=number(payload['price']);tick=number(instrument['tick_size'])
            bounded &= limit>0 and abs(limit/tick-round(limit/tick))<1e-6
            bounded &= abs(worst-best)/best<=.01 and abs(limit-best)/best<=.01
            bounded &= limit>=worst if book_side=='sell' else limit<=worst
            prices[symbol]=value/qty if remaining==0 else None
        mark('liquidity',liquid,'Fresh two-sided depth must cover full quantity; maximum spread 2%')
        mark('slippage',bounded and liquid,'Tick-valid LIMIT must cover executable depth within 1% of best price')
        if not liquid or not bounded:return result
        credit=(prices[short]-prices[hedge])*qty-fees
        loss=abs(number(s['strike'])-number(h['strike']))*qty-(prices[short]-prices[hedge])*qty+fees
        result.update(potential_net_credit=credit,max_loss=loss)
        mark('max_loss',credit>0 and loss>0 and preview.get('eligible') is True,'Executable spread economics including cost reserve; existing TRADE eligibility required')
        initial=number(preview['initial_margin']);final=number(preview['final_margin'])
        required=max(initial,final);funds=number(preview['available_funds']);cap=number(config['capital_limit'])
        result['required_margin']=required
        mark('margin',min(initial,final)>0 and required<=funds,'Conservatively require max(initial, final) basket margin within broker funds')
        mark('capital',required>0 and required<=cap,'Required margin must fit configured AgenticDhan capital')
        valid_month=monthly.get('account_id')==account and monthly.get('month_key')==now.strftime('%Y-%m')
        # Amber/orange sizing needs its own explicit policy approval; do not
        # translate "not locked" into permission for normal-size automation.
        valid_month &= monthly.get('hard_locked') in (False,0) and monthly.get('risk_state')=='GREEN'
        valid_month &= fresh(monthly.get('updated_at'),now,300)
        source=str(monthly.get('data_status',''))
        valid_month &= source.endswith('POSITION_SNAPSHOT:'+now.date().isoformat()) and source.split('|')[0] in {'CLOSED_TRADE_LEDGER','BOOKED_PNL_LEDGER'}
        budget=number(monthly['remaining_loss_budget'])
        mark('account_loss_budget',valid_month and loss>0 and loss<=budget,'Current account/month snapshot, no hard lock, loss including fees within remaining budget')
    except (KeyError,TypeError,ValueError,IndexError):
        # Keep only individually verified gates; downstream gates remain blocked.
        result['risk_error']='Incomplete or invalid risk snapshot; no approval inferred'
    return result
