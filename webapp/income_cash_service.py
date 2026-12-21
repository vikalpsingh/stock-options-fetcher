"""On-demand read adapter for INCOME. All external dependencies injected."""
from datetime import datetime
from income_cash_policy import *
from income_cash_repository import Repository

def evaluate(kite,profile,path,instruments,nse,analytics,now,ai=None):
    repo=Repository(path);config,watch,sources=repo.settings(profile);watch={s:a for s,a in watch.items() if s!='NUVAMA'};master=stock_master(instruments,nse)
    errors=[]
    import hashlib
    identity=str(kite.profile().get('user_id') or '')
    if not identity:raise PermissionError('Kite account identity unavailable')
    broker_identity=hashlib.sha256(identity.encode()).hexdigest()
    def read(label,fn):
        try:return fn()
        except Exception as exc:errors.append(label+' unavailable ('+type(exc).__name__+')');return None
    positions=read('Positions',lambda:kite.positions()['net']);orders=read('Orders',kite.orders);margins=read('Funds',kite.margins)
    cash=cash_state(margins,positions,orders,master,config)
    reconciled=repo.reconcile_pending(broker_identity,orders,positions)
    spots=read('Stock quotes',lambda:kite.quote(['NSE:'+s for s in watch])) or {}
    chosen=[];blocked=[]
    for stock,approval in watch.items():
        contracts=[m for m in master.values() if m['name']==stock and (date.fromisoformat(str(m['expiry'])[:10])-now.date()).days>=25]
        if not contracts:blocked.append(dict(symbol=stock,reasons=['No listed put with at least 25 calendar DTE']));continue
        expiry=min(str(m['expiry'])[:10] for m in contracts)
        try:limit=dec(spots['NSE:'+stock]['last_price'])*Decimal('.92')
        except (KeyError,ValueError):blocked.append(dict(symbol=stock,reasons=['Fresh stock CMP unavailable']));continue
        same=[m for m in contracts if str(m['expiry'])[:10]==expiry and dec(m['strike'])<=limit]
        # Bounded nearest qualifying strike search, never fallback to a different expiry.
        chosen.extend(sorted(same,key=lambda m:dec(m['strike']),reverse=True)[:5])
        if not same:blocked.append(dict(symbol=stock,reasons=['No >=8% OTM put in selected exact expiry']))
    quotes=read('Option quotes',lambda:kite.quote(['NFO:'+m['tradingsymbol'] for m in chosen])) or {} if chosen else {}
    candidates=[]
    for m in chosen:
        evidence=read('Analytics '+m['name'],lambda:analytics(m['tradingsymbol'])) or {}
        # Legacy analytics do not certify fundamentals/events/stabilization. Missing
        # evidence stays blocked, not promoted by OI support or absent delta=0.
        r=assess(m,quotes.get('NFO:'+m['tradingsymbol'],{}),spots.get('NSE:'+m['name'],{}),watch[m['name']],evidence,now,config)
        if m['name'] in cash['blocked']:r['reasons'].append('Existing or working short PE on underlying');r['eligible']=False
        candidates.append(r)
    shortlist,funded=plan(candidates,cash,config)
    # Broker margin is independent from full delivery cash.
    for r in shortlist:
        payload=dict(exchange='NFO',tradingsymbol=r['contract'],transaction_type='SELL',variety='regular',product='NRML',order_type='LIMIT',quantity=r['lot'],price=float(r['bid']))
        margin=read('Margin '+r['symbol'],lambda:kite.basket_order_margins([payload]))
        required=(margin or {}).get('initial',{}).get('total')
        r['required_margin']=required
        if required is None or cash.get('margin') is None or dec(required)>dec(cash['margin']):
            r['fundable']=False;r['funding_reason']='Broker margin unavailable or shortfall'
    margin_used=Decimal(0)
    for r in funded:
        if r['fundable']:
            margin_used+=dec(r['required_margin'])
            if margin_used>dec(cash['margin']) or not reconciled:
                r['fundable']=False;r['funding_reason']='Combined margin exhausted or previous submission requires reconciliation'
    funded=[r for r in funded if r['fundable']]
    # One exact contract per stock for GPT research. Missing facts remain explicit;
    # these rows never acquire execution eligibility from an LLM response.
    research={}
    for r in sorted(candidates,key=lambda r:(len(r['reasons']),-float(r.get('yield_pct',0)))):
        if r.get('bid') is not None and r['symbol'] not in {x['symbol'] for x in shortlist}:
            research.setdefault(r['symbol'],r)
    research_pool=list(research.values())
    notes=[];ai_status='AI not requested or no quoted candidates'
    if ai and (shortlist or research_pool):
        from income_cash_ai import review
        notes,ai_status=review(shortlist+research_pool,ai)
    note_order={n['id']:i for i,n in enumerate(notes)}
    shortlist.sort(key=lambda r:note_order.get(r['id'],len(note_order)))
    research_pool.sort(key=lambda r:note_order.get(r['id'],len(note_order)))
    research_cards=research_pool[:max(0,5-len(shortlist))]
    data=dict(profile=profile,broker_identity=broker_identity,at=now.isoformat(),cash=cash,config=config,watch=watch,sources=sources,shortlist=shortlist,funded=funded,blocked=blocked+[r for r in candidates if not r['eligible']],errors=errors,notes=notes,ai_status=ai_status,research=research_cards,ai_requested=bool(ai),
              gaps='Legacy analytics do not provide dated ownership/valuation, lender-specific fundamentals, verified support reclaim or holding-period event coverage. These required facts block eligibility when unavailable. Dated official NIFTY 100 discovery is available on demand and fails closed without publication metadata.')
    repo.snapshot(profile,data)
    return data

def order_snapshot(data,candidate_id):
    r=next((r for r in data['funded'] if r['id']==candidate_id),None)
    if not r:raise PermissionError('Candidate is not currently eligible and simultaneously cash-funded; evaluate again')
    # Recheck independently of cached eligibility: another expiry or pending SELL
    # on the same stock must never permit a second INCOME entry.
    if r['symbol'] in data.get('cash',{}).get('blocked',[]):
        raise PermissionError('A PE SELL position or working SELL order already exists for this stock')
    return dict(underlying=r['symbol'],symbol=r['contract'],strike=float(r['strike']),expiry=r['expiry'],quantity=r['lot'],ltp=float(r['bid']),limit_price=float(r['bid']),markup_percent=0,assignment_value=float(r['assignment']),max_profit=float(r['net']),maximum_loss=float(r['maximum_loss']),premium_yield_percent=float(r['yield_pct']),active_sell_summary='Fresh positions and working orders checked. Full delivery cash reserved; reviewed LIMIT at bid.',candidate_id=r['id'])


def recent_review(snapshot,now):
    """Display cache only. Execution never uses this freshness allowance."""
    try:
        age=(now-datetime.fromisoformat(snapshot['at'])).total_seconds()
        return snapshot.get('ai_requested') is True and 0<=age<=300
    except (TypeError,ValueError,KeyError):return False


def review_selected(kite,profile,path,instruments,nse,candidate_id,now,*,reserved_key=None):
    """Manual review of one displayed contract; never rerank or call GPT/analytics.

    Research evidence is advisory in this explicitly acknowledged manual flow.
    Reuse cash allocation, liquidity policy and the durable pending-order guard.
    """
    import hashlib
    repo=Repository(path)
    saved=repo.snapshot(profile) or {}
    row=next((r for r in saved.get('shortlist',[])+saved.get('research',[]) if r['id']==candidate_id),None)
    if not row:raise PermissionError('Displayed contract unavailable; refresh INCOME cards')
    identity=str(kite.profile().get('user_id') or '')
    if not identity:raise PermissionError('Kite account identity unavailable')
    broker_identity=hashlib.sha256(identity.encode()).hexdigest()
    if saved.get('broker_identity')!=broker_identity:raise PermissionError('Broker account changed; reload cards')
    config,watch,_=repo.settings(profile)
    master=stock_master(instruments,nse);m=master.get(row['contract'])
    if not m or m.get('instrument_token')!=row.get('token') or m['name']!=row['symbol']:
        raise PermissionError('Selected instrument changed or is no longer listed')
    quotes=kite.quote(['NFO:'+m['tradingsymbol'],'NSE:'+m['name']])
    r=assess(m,quotes.get('NFO:'+m['tradingsymbol'],{}),quotes.get('NSE:'+m['name'],{}),watch.get(m['name'],{}),{'sector':row.get('sector','UNKNOWN')},now,config,manual_review=True)
    if not r['eligible']:raise PermissionError('; '.join(r['reasons']))
    orders=kite.orders();positions=kite.positions()['net']
    cash=cash_state(kite.margins(),positions,orders,master,config)
    if reserved_key:
        from ce_reservation import pending_record
        intent = pending_record(repo,broker_identity)
        if not intent or intent.get('review',{}).get('reservation_key') != reserved_key:
            raise PermissionError('Account reservation changed')
    elif not repo.reconcile_pending(broker_identity,orders,positions):
        raise PermissionError('Previous submission requires reconciliation')
    if r['symbol'] in cash['blocked']:raise PermissionError('PE SELL already open or pending for this stock')
    _,funded=plan([r],cash,config)
    if not funded:raise PermissionError(r.get('funding_reason','Assignment cash unavailable'))
    margin=kite.basket_order_margins([dict(exchange='NFO',tradingsymbol=r['contract'],transaction_type='SELL',variety='regular',product='NRML',order_type='LIMIT',quantity=r['lot'],price=float(r['bid']))])
    required=dec(margin['initial']['total'])
    if required<0 or cash.get('margin') is None or required>dec(cash['margin']):raise PermissionError('Broker margin unavailable or shortfall')
    tick=dec(m['tick_size'])
    if dec(r['bid']) % tick:raise PermissionError('Executable bid is not an exchange tick price')
    data=dict(saved,cash=cash,funded=funded,broker_identity=broker_identity)
    snapshot=order_snapshot(data,candidate_id)
    snapshot['active_sell_summary']='Manual PE SELL review: research signals are advisory. Confirm willingness to own one lot at the strike. Fresh cash, margin and duplicate checks passed.'
    return snapshot,data
