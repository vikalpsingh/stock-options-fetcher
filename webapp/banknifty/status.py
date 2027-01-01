"""BANKNIFTY inventory and explicitly reviewed external exits."""
from .market import require, finite, get_quote_age_seconds
from .index_spec import PLUS
import logging

LOG=logging.getLogger(__name__)


def manual_pair(path,account,action,body,kite,instruments,clock,coord):
    """External spreads or complete single-expiry exits. Never adopt journal legs."""
    from nifty_options_engine.manual_position_close import dispatch
    from nifty_options_engine.market_session import get_nse_market_session
    from .engine import liquidation
    from .setup import digest
    require(action in ('pair-review','pair-submit','pair-status'),'Invalid pair close action.')
    if action=='pair-review':
        symbols=body.get('symbols')
        scope=body.get('scope','pair')
        require(scope in ('pair','expiry') and isinstance(symbols,list) and symbols
                and (scope=='expiry' or len(symbols)==2) and all(isinstance(s,str) for s in symbols),
                'Choose a protected pair or all options for one expiry.')
        require(body.get('expiry') and all(any(i.get('tradingsymbol')==s and i.get('name')=='BANKNIFTY'
                and str(i.get('expiry'))[:10]==body['expiry'] for i in instruments) for s in symbols),
                'Select a single listed BANKNIFTY expiry.')
    def guard(legs,master,positions,user,scope):
        require(digest(user)==coord.identity==coord.permit(False),'Kite profile changed.')
        require(get_nse_market_session(clock())['regular_session_open'],'Regular trading session is closed.')
        names={l['symbol'] for l in legs}
        require(all(s in master and master[s].get('exchange')=='NFO' for s in names),'Refresh BANKNIFTY instruments.')
        require(all(str(master[l['symbol']]['expiry'])[:10]==l['expiry'] and
                    master[l['symbol']]['instrument_type']==l['kind'] and
                    master[l['symbol']]['tick_size']==l['tick'] and
                    master[l['symbol']]['lot_size']>0 and l['quantity']%master[l['symbol']]['lot_size']==0
                    for l in legs),'Contract details changed. Review again.')
        expiry=legs[0]['expiry']
        require(expiry>=clock().date().isoformat() and all(l['expiry']==expiry and l['product']=='NRML' for l in legs),
                'Choose NRML positions for one unexpired date.')
        if scope=='expiry':
            # Compare the entire remaining book at every submission, including after short fills.
            expected={l['symbol']:l['original'] for l in legs if l['status']=='NOT_SUBMITTED'}
            actual=[p for p in positions if p.get('exchange')=='NFO' and p['tradingsymbol'] in master
                    and str(master[p['tradingsymbol']]['expiry'])[:10]==expiry]
            require(len(actual)==len(expected) and all(p['product']=='NRML' and
                    expected.get(p['tradingsymbol'])==p['quantity'] for p in actual),
                    'Expiry positions changed or incomplete. Reconcile all contracts before continuing.')
        else:
            short,hedge=sorted(legs,key=lambda x:x['original'])
            require(short['original']<0 and short['original']==-hedge['original'] and short['kind']==hedge['kind'] and
                    (master[hedge['symbol']]['strike']-master[short['symbol']]['strike'])*(1 if short['kind']=='CE' else -1)>0,
                    'Choose an equal-quantity NRML credit spread with matching expiry and type.')
        require(not any(l['payload']['tradingsymbol'] in names for r in coord.repo.active() for l in r['legs']),
                'Managed contracts must use the journal pair close.')
        for p in positions:
            if p['tradingsymbol'].startswith('BANKNIFTY') and p['quantity']<0:
                require(p['tradingsymbol'] in master,'Unresolved BANKNIFTY short. Verify hedge allocation.')
        for o in kite.orders():
            if o.get('status') in ('COMPLETE','REJECTED','CANCELLED'):continue
            symbol=o['tradingsymbol']
            require(symbol not in names and not (symbol.startswith('BANKNIFTY') and o['transaction_type']=='SELL'),
                    'Reconcile outstanding BANKNIFTY orders before closing.')
        for t in kite.get_gtts():
            if t['status']=='active':
                require(not any(o['tradingsymbol'] in names for o in t['orders']),'Reconcile conflicting Kite GTT.')
        quotes=kite.quote(['NFO:'+s for s in names])
        for l in legs:
            if l['filled']==l['quantity']:continue
            matches=[p for p in positions if p['tradingsymbol']==l['symbol']]
            require(len(matches)==1 and matches[0]['quantity']==l['original'] and matches[0]['product']==l['product'],
                    'Position or product changed. Reconcile before proceeding.')
            require(liquidation(quotes.get('NFO:'+l['symbol'],{}),l['original'],clock()) is not None,
                    'Fresh executable depth required for '+l['symbol'])
        LOG.info('BANKNIFTY manual close validated scope=%s stage=%s legs=%d',scope,action,len(legs))
    result=dispatch(path,account,action.removeprefix('pair-'),body,kite,instruments,clock(),True,bank_guard=guard)
    LOG.info('BANKNIFTY manual pair close stage=%s state=%s',action,result['state'])
    return result


def exposure(rows, baskets):
    """Read-only reconciliation. Never transfer hedge ownership between baskets."""
    from collections import defaultdict
    from trade_protected_execution import basket_remaining
    allocations=defaultdict(list)
    for basket in baskets:
        for leg in basket['legs']:
            q=basket_remaining(basket,leg)
            if q:
                payload=leg['payload']
                allocations[payload['tradingsymbol']].append((basket['id'],q if payload['transaction_type']=='BUY' else -q))
    groups=defaultdict(list)
    for row in rows:
        groups[row['expiry'],row['product'],row['kind']].append(row)
    reports=[]
    for (expiry,product,kind),legs in groups.items():
        if not expiry or kind not in ('CE','PE') or not all(l['strike'] for l in legs):
            reports.append(dict(expiry=expiry,summary='Unverified contract metadata'))
            continue
        # Sweep from the far wing inward. Each protective unit is spent at most once.
        free=unmatched=0
        residual=[]
        for leg in sorted(legs,key=lambda l:l['strike'],reverse=kind=='CE'):
            q=leg['qty']
            if q>0:
                free+=q
            else:
                unmatched+=max(0,-q-free)
                free=max(0,free+q)
            known=allocations[leg['symbol']] if product=='NRML' else []
            if sum(v for _,v in known)!=q or any(v*q<0 for _,v in known):
                residual.append(leg['symbol'])
        net=max(0,-sum(l['qty'] for l in legs))
        tail=('Unbounded call-side upside' if net else 'Bounded call-side tail') if kind=='CE' else 'Finite put-side downside'
        reports.append(dict(expiry=expiry,unmatched=unmatched,net_short=net,
            summary=f'{product} {kind} · Missing farther-OTM protection {unmatched} · Net short {net} · {tail} · '+
            ('Ownership unresolved for '+', '.join(residual) if residual else 'Quantities match LIVE ledger')))
    return reports


def holdings(kite, master, clock, *, nifty=False):
    name='NIFTY' if nifty else 'BANKNIFTY'
    contracts={i['tradingsymbol']:i for i in master if i.get('exchange')=='NFO' and i.get('name')==name}
    rows=[]
    for p in kite.positions()['net']:
        symbol=p['tradingsymbol']
        if p.get('exchange')!='NFO' or not p['quantity']:
            continue
        contract=contracts.get(symbol)
        if nifty:
            if not contract and not (symbol.startswith('NIFTY') and symbol[5:6].isdigit() and symbol.endswith(('CE','PE'))):
                continue
            if contract and contract.get('instrument_type')=='FUT':
                continue
        if not contract and not symbol.startswith('BANKNIFTY'):
            continue
        contract=contract or {}
        require(isinstance(p['quantity'],int),'Invalid broker quantity')
        rows.append(dict(symbol=symbol,product=p.get('product'),qty=p['quantity'],lot=contract.get('lot_size'),
                         kind=contract.get('instrument_type'),strike=finite(contract.get('strike')),
                         expiry=str(contract.get('expiry') or '')[:10],average=finite(p.get('average_price')),
                         ltp=finite(p.get('last_price')),pnl=finite(p.get('pnl')),mtm=finite(p.get('m2m')),realised=finite(p.get('realised'))))
    from nifty_options_engine.market_session import get_nse_market_session
    now=clock()
    result=dict(rows=sorted(rows,key=lambda r:(r['expiry'],r['symbol'])),asof=now.isoformat(),
                session=get_nse_market_session(now)['status'])
    if nifty:
        from .market import quotes
        from .position_display import add_payoffs
        try:
            quote=quotes(kite,[PLUS.spot]).get(PLUS.spot,{})
            age=get_quote_age_seconds(quote,clock())
            price=finite(quote.get('last_price'))
            if price and price>0 and age is not None and -1<=age<=15:
                result['spot']=price
        except Exception:
            LOG.warning('NIFTY position CMP unavailable')
        add_payoffs(result,nifty=True)
        return result
    if rows:
        try:
            orders=kite.orders()
            result['pending']=[dict(symbol=o['tradingsymbol'],side=o['transaction_type'],
                quantity=o.get('pending_quantity'),price=finite(o.get('price')),status=o['status'])
                for o in orders if o.get('exchange')=='NFO' and o['tradingsymbol'].startswith('BANKNIFTY')
                and o['status'] not in ('COMPLETE','CANCELLED','REJECTED')]
        except Exception:
            result['pending']=None
    # The comparison index must never block inventory or feed the bank risk engine.
    try:
        from .index_spec import BANK
        from .market import quotes
        book=quotes(kite,[PLUS.spot,BANK.spot]+['NFO:'+r['symbol'] for r in rows])
        now=clock()
        bank=book.get(BANK.spot,{})
        age=get_quote_age_seconds(bank,now)
        result['spot']=finite(bank.get('last_price')) if age is not None and -1<=age<=15 else None
        for r in rows:
            quote=book.get('NFO:'+r['symbol'],{})
            r['age']=get_quote_age_seconds(quote,now)
            r['previous']=finite((quote.get('ohlc') or {}).get('close'))
        q=book[PLUS.spot]
        spot,close=finite(q['last_price']),finite(q['ohlc']['close'])
        age=get_quote_age_seconds(q,clock())
        if spot and close and min(spot,close)>0 and age is not None and -1<=age<=15:
            result['nifty_change']=100*(spot/close-1)
    except Exception:
        pass
    from .position_display import add_payoffs
    add_payoffs(result)
    return result
