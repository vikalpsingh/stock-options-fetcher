"""Pure event-horizon and account-allocation checks for Smart Entry research.

No relationship inference, broker orders, or modifications to shared risk engines.
Evidence providers must certify coverage explicitly; an empty lookup is unknown.
"""
from collections import defaultdict
from datetime import date, timedelta
from app_time import to_ist
from agentic_dhan_smart_entry import fresh, number
from nifty_options_engine.market_session import get_nse_market_session
from nifty_options_engine.reconciliation import allocate_nifty_positions, reconcile_nifty_positions


def read_allocations(path, account):
    """Reuse existing fill-ledger allocation logic over a read-only connection."""
    import sqlite3
    from pathlib import Path
    from nifty_options_engine.ledger import NiftyStrategyRepository
    class ReadOnlyLedger(NiftyStrategyRepository):
        def connect(self):
            db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
            db.row_factory=sqlite3.Row
            return db
    try:return ReadOnlyLedger(path).position_allocations(account,'LIVE')
    except sqlite3.Error:return []


def sector_mapping():
    from sector_income import SECTOR_INCOME_UNIVERSE
    memberships=defaultdict(set)
    for sector,symbols in SECTOR_INCOME_UNIVERSE.items():
        for symbol in symbols:memberships[symbol].add(sector)
    return {symbol:next(iter(values)) for symbol,values in memberships.items() if len(values)==1}


def portfolio_scope_check(symbol, evidence, now, sector_map):
    """Require explicit full account coverage; never net quantities across accounts."""
    result = dict(passed=False, reason='All-account exposure coverage unverified', accounts={})
    try:
        required = evidence['required_accounts']
        snapshots = evidence['snapshots']
        if (evidence.get('coverage_verified') is not True or not required
                or not isinstance(required, list) or not isinstance(snapshots, list)
                or not all(isinstance(a, str) and a for a in required)
                or len(set(required)) != len(required)):
            return result
        accounts = [s['account_id'] for s in snapshots]
        if len(set(accounts)) != len(accounts) or set(accounts) != set(required):
            return result
        for snapshot in snapshots:
            account = snapshot['account_id']
            if snapshot.get('mode') != 'LIVE' or not fresh(snapshot.get('asof'), now, 60):
                return result
            checked = portfolio_check(account, symbol, snapshot['positions'],
                                      snapshot['allocations'], snapshot['orders'],
                                      snapshot['instruments'], sector_map)
            result['accounts'][account] = checked
            if not checked['passed']:
                result['reason'] = 'Account exposure/allocation requires review'
                return result
        result.update(passed=True, reason='All configured accounts independently reconciled; no sector overlap')
    except (KeyError, TypeError, ValueError):
        pass
    return result


def holding_end(now, days, session=get_nse_market_session):
    now=to_ist(now)
    if isinstance(days,bool) or not 1<=days<=5 or int(days)!=days:
        raise ValueError('Holding period must be 1–5 trading days')
    count=0
    for offset in range(30):
        probe=now.replace(hour=14,minute=30,second=0,microsecond=0)+timedelta(days=offset)
        info=session(probe)
        if info.get('status')=='SESSION_UNKNOWN':raise ValueError('Unknown exchange schedule')
        if info.get('open_time'):
            count+=1
            if count==days:return probe.date()
    raise ValueError('Holding horizon cannot be verified')


def event_check(symbol, expiry, now, days, evidence, session=get_nse_market_session):
    """Require full calendar-day coverage, including intervening nights/weekends."""
    result=dict(passed=False,reason='Event coverage unverified',holding_end=None)
    try:
        end=holding_end(now,days,session);start=to_ist(now).date()
        result['holding_end']=end.isoformat()
        if date.fromisoformat(str(expiry)[:10])<=end:
            result['reason']='Expiry/settlement occurs within the planned holding horizon';return result
        valid=evidence.get('symbol')==symbol and evidence.get('verified') is True and bool(evidence.get('source'))
        valid &= fresh(evidence.get('asof'),now,3600)
        valid &= date.fromisoformat(evidence['coverage_start'])<=start and date.fromisoformat(evidence['coverage_end'])>=end
        valid &= {'EARNINGS','RESTRICTED'}<=set(evidence.get('covered_types') or [])
        if not valid:return result
        events=evidence.get('events')
        if not isinstance(events,list):return result
        for event in events:
            if event.get('type') not in {'EARNINGS','RESTRICTED'}:continue
            # Uncertain timing of a relevant event is not evidence of safety.
            event_date=date.fromisoformat(event['date'])
            if start<=event_date<=end:
                result['reason']='Relevant event inside holding horizon: '+event['type'];return result
        result.update(passed=True,reason='Verified earnings/restricted-event coverage through planned exit')
    except (KeyError,ValueError,TypeError):pass
    return result


def portfolio_check(account, symbol, positions, allocations, orders, master, sector_map):
    """Conservative correlation policy: no same-underlying/sector overlap.

    Uses shared allocation reconciliation. Each underlying is separately checked
    for hedge coverage: identical strikes in different stocks cannot offset.
    This initial policy blocks overlapping sectors rather than estimating a
    correlation coefficient or silently assuming an unknown sector is unrelated.
    """
    result=dict(passed=False,reason='Portfolio/allocation evidence unverified',allocated_quantity=0)
    try:
        if not all(isinstance(v,list) for v in (positions,allocations,orders,master)):return result
        if any(r.get('account_id',account)!=account for r in positions+orders+allocations):
            result['reason']='Cross-account evidence rejected';return result
        instruments=defaultdict(list)
        for row in master:instruments[row.get('tradingsymbol')].append(row)
        enriched=[];underlyings=set()
        for row in positions:
            qty=number(row['quantity'])
            if not qty:continue
            if qty!=int(qty):return result
            # Equity/futures and other exchanges require an explicit exposure policy.
            matches=instruments[row['tradingsymbol']]
            if row.get('exchange')!='NFO' or len(matches)!=1:return result
            contract=matches[0]
            if contract.get('instrument_type') not in {'CE','PE'} or not contract.get('name'):return result
            underlyings.add(contract['name'])
            enriched.append({**row,**{k:contract[k] for k in ('expiry','strike','instrument_token')},
                             'option_type':contract['instrument_type'],'account_id':account,'underlying':contract['name']})
        owned_orders=[{**o,'account_id':account} for o in orders]
        reconciled=allocate_nifty_positions(enriched,allocations,owned_orders)
        if reconciled['block_new_entries']:
            result['reason']='Allocation or pending-order conflict: '+', '.join(reconciled['errors']);return result
        groups=defaultdict(list)
        for leg in reconciled['positions']:
            if not leg.get('strategy_id'):
                result['reason']='Unallocated broker quantity requires reconciliation';return result
            groups[leg['underlying']].append(leg)
        for legs in groups.values():
            if reconcile_nifty_positions(legs)['block_new_entries']:
                result['reason']='Missing or insufficient strategy-owned protection';return result
        candidate_sector=sector_map.get(symbol)
        if not candidate_sector or any(not sector_map.get(s) for s in underlyings):return result
        overlap=symbol in underlyings or any(sector_map[s]==candidate_sector for s in underlyings)
        result.update(passed=not overlap,reason='Same underlying/sector exposure blocks initial automation' if overlap else 'Allocated positions reconciled; no same-sector exposure',
                      allocated_quantity=sum(abs(number(r['quantity'])) for r in reconciled['positions']))
    except (KeyError,ValueError,TypeError):pass
    return result
