"""INCOME-only cash-secured PE policy. No broker mutations or runtime I/O on import."""
from decimal import Decimal
from datetime import datetime, date
from zoneinfo import ZoneInfo
import hashlib

IST=ZoneInfo('Asia/Kolkata')
SEEDS='BAJFINANCE,TATACONSUM,PGEL,TITAN,ETERNAL,UNITDSPR,HAVELLS,NAUKRI,PFC,CAMS,CDSL,MAZDOCK,NTPC,WAAREEENER,INFY,BSE,ITC'.split(',')
DEFAULTS=dict(buffer='50000',charges='500',stock_cap_pct='30',sector_cap_pct='50',spread_pct='5',min_oi='1000',min_volume='100',min_yield_pct='0.2')

def dec(v):
    d=Decimal(str(v))
    if not d.is_finite():raise ValueError('Finite number required')
    return d

def symbol(v):return str(v).strip().upper().removeprefix('NSE:')

def fresh(q,now,seconds=120):
    from app_time import get_quote_age_seconds
    age=get_quote_age_seconds(q,now)
    return age is not None and -1<=age<=seconds

def stock_master(instruments,nse):
    equities={r['tradingsymbol'] for r in nse if r.get('exchange')=='NSE' and r.get('instrument_type')=='EQ'}
    return {r['tradingsymbol']:r for r in instruments if r.get('exchange')=='NFO' and r.get('instrument_type')=='PE' and r.get('name') in equities}

def cash_state(margins,positions,orders,master,config):
    """Reserve open shorts plus pending SELL quantity, never filled order quantity twice.

    Conservative cash bound excludes collateral, adhoc credit and intraday sale
    proceeds; it is not the broker's net buying power or a settlement guarantee.
    """
    rows=[];blocked=set();reserve=Decimal(0)
    if positions is None or orders is None or margins is None:
        return dict(cash=None,reserve=None,remaining=None,positions=[],blocked=[],error='Broker cash, positions or orders unavailable')
    try:
        equity=margins['equity'];a=equity['available'];u=equity['utilised']
        if equity.get('enabled') is not True:raise ValueError()
        cash=max(Decimal(0),min(dec(a['cash']),dec(a['opening_balance']),dec(a['live_balance']))-max(Decimal(0),dec(u['holding_sales']))-max(Decimal(0),-dec(u['option_premium'])))
        cash=max(Decimal(0),cash)
        for p in positions:
            m=master.get(p.get('tradingsymbol'))
            if not m and dec(p['quantity'])<0 and p.get('exchange')=='NFO' and str(p.get('tradingsymbol','')).endswith('PE') and not str(p['tradingsymbol']).startswith(('NIFTY','BANKNIFTY','FINNIFTY','MIDCPNIFTY','NIFTYNXT50')):
                raise ValueError('Short PE metadata unavailable')
            if not m or dec(p['quantity'])>=0:continue
            amount=dec(m['strike'])*abs(dec(p['quantity']));reserve+=amount;blocked.add(m['name'])
            rows.append(dict(p,expiry=str(m['expiry']),strike=str(m['strike']),delivery=str(amount),underlying=m['name']))
        for o in orders:
            m=master.get(o.get('tradingsymbol'))
            if not m and o.get('exchange')=='NFO' and o.get('transaction_type')=='SELL' and o.get('status') not in {'COMPLETE','CANCELLED','REJECTED'} and str(o.get('tradingsymbol','')).endswith('PE') and not str(o['tradingsymbol']).startswith(('NIFTY','BANKNIFTY','FINNIFTY','MIDCPNIFTY','NIFTYNXT50')):
                raise ValueError('Pending PE metadata unavailable')
            if not m or o.get('transaction_type')!='SELL' or o.get('status') in {'COMPLETE','CANCELLED','REJECTED'}:continue
            pending=dec(o['quantity'])-dec(o['filled_quantity'])
            if pending<0:raise ValueError()
            # Conservatively reserve every pending sell even if it may close a long.
            reserve+=dec(m['strike'])*pending
            if pending:blocked.add(m['name'])
        remaining=cash-reserve-dec(config['buffer'])
        return dict(cash=str(cash),reserve=str(reserve),remaining=str(max(Decimal(0),remaining)),shortfall=str(max(Decimal(0),-remaining)),positions=rows,blocked=sorted(blocked),margin=str(equity['net']),error='')
    except (KeyError,ValueError,TypeError,ArithmeticError):
        return dict(cash=None,reserve=None,remaining=None,positions=rows,blocked=sorted(blocked),error='Cash/obligation data incomplete; funding UNKNOWN')

def assess(m,q,spot,approval,evidence,now,config,*,manual_review=False):
    """Require dated independently verified facts; no missing-value defaults to pass."""
    reasons=[];r=dict(symbol=m['name'],contract=m['tradingsymbol'],expiry=str(m['expiry'])[:10],lot=m['lot_size'],strike=str(m['strike']),token=m.get('instrument_token'),tick=str(m.get('tick_size')),sector=evidence.get('sector','UNKNOWN'))
    r['id']=hashlib.sha256((r['contract']+'|'+str(r['token'])).encode()).hexdigest()[:24]
    try:
        dte=(date.fromisoformat(r['expiry'])-now.astimezone(IST).date()).days;r['dte']=dte
        if dte<25:reasons.append('Minimum 25 calendar DTE')
        if not manual_review and not approval.get('approved'):reasons.append('Ownership approval required')
        if not fresh(q,now) or not fresh(spot,now):reasons.append('Fresh spot and option quotes required')
        bidrow=q.get('depth',{}).get('buy',[]);askrow=q.get('depth',{}).get('sell',[])
        bid=dec(bidrow[0]['price']);ask=dec(askrow[0]['price']);cmp=dec(spot['last_price']);strike=dec(m['strike']);qty=int(m['lot_size'])
        if bid<=0 or ask<bid or cmp<=0 or qty<=0 or dec(m['tick_size'])<=0:raise ValueError()
        otm=(cmp-strike)/cmp*100;spread=(ask-bid)/bid*100
        if otm<8:reasons.append('Minimum 8% OTM')
        if spread>dec(config['spread_pct']) or int(bidrow[0]['quantity'])<qty:reasons.append('Spread or one-lot bid depth fails')
        if dec(q.get('oi',0))<dec(config['min_oi']) or dec(q.get('volume',0))<dec(config['min_volume']):reasons.append('OI/volume below floor')
        if approval.get('ceiling') and strike>dec(approval['ceiling']):reasons.append('Above approved purchase ceiling')
        # Explicit INCOME manual card review does not rerun research eligibility.
        # Cash, contract, liquidity and purchase-ceiling checks above still apply.
        if not manual_review:
            if not evidence.get('source') or not fresh({'timestamp':evidence.get('timestamp')},now):reasons.append('Dated verified analytics unavailable')
            if evidence.get('contract')!=r['contract']:reasons.append('Analytics contract identity mismatch')
            if evidence.get('delta') is None or abs(dec(evidence['delta']))>Decimal('.20'):reasons.append('Verified |delta| <=0.20 required')
            if evidence.get('support') is None or strike>=dec(evidence['support']) or evidence.get('stabilization_confirmed') is not True or evidence.get('breakdown') is not False:reasons.append('Confirmed support/reclaim required; breakdown blocked')
            for name in ('ownership_quality_verified','valuation_verified','fundamentals_healthy','events_clear','fno_allowed'):
                if evidence.get(name) is not True:reasons.append(name.replace('_',' '))
            # Conservative v1 research policy; dated financial observations are separate
            # from the fresh option/technical snapshot. Lenders never use industrial leverage.
            try:
                financial_age=(now.date()-date.fromisoformat(str(evidence['fundamentals_asof'])[:10])).days
                if not 0<=financial_age<=180:raise ValueError()
                if dec(evidence['growth_pct'])<=0 or dec(evidence['profit'])<=0:raise ValueError()
                if evidence.get('financial_type')=='LENDER':
                    if dec(evidence['gnpa_pct'])>3 or dec(evidence['nnpa_pct'])>1 or dec(evidence['capital_adequacy_pct'])<15 or dec(evidence['credit_cost_pct'])>2:raise ValueError()
                elif evidence.get('financial_type')=='INDUSTRIAL':
                    if dec(evidence['operating_cash_flow'])<=0 or dec(evidence['debt_equity'])>Decimal('1.5'):raise ValueError()
                else:raise ValueError()
            except (KeyError,ValueError,TypeError,ArithmeticError):reasons.append('Dated growth/profitability and sector-specific financial health unverified or failed')
            if not fresh({'timestamp':evidence.get('events_checked_at')},now,86400):reasons.append('Fresh event verification required')
            if str(evidence.get('events_through',''))<r['expiry']:reasons.append('Event coverage must include holding period')
            if r['sector']=='UNKNOWN':reasons.append('Verified sector missing')
        assignment=strike*qty;net=bid*qty-dec(config['charges']);yield_pct=net/assignment*100
        if yield_pct<dec(config['min_yield_pct']):reasons.append('Net bid yield below floor')
        r.update(cmp=str(cmp),bid=str(bid),ask=str(ask),delta=evidence.get('delta'),otm=str(otm),assignment=str(assignment),net=str(net),effective_entry=str(strike-net/qty),yield_pct=str(yield_pct),timestamp=str(q.get('timestamp')),scenario20=str(net-max(Decimal(0),strike-cmp*Decimal('.8'))*qty),scenario35=str(net-max(Decimal(0),strike-cmp*Decimal('.65'))*qty),maximum_loss=str(assignment-net))
        r['rank']=[float(evidence.get('ownership_score',0)),float(evidence.get('valuation_score',0)),float(evidence.get('stabilization_score',0)),-float(spread),float(yield_pct),int(25<=dte<=45)]
    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError):reasons.append('Contract, executable prices or verified analytics incomplete')
    r['verified_facts']={k:evidence[k] for k in ('source','fundamentals_asof','financial_type','growth_pct','debt_equity','gnpa_pct','nnpa_pct','capital_adequacy_pct','credit_cost_pct','events_checked_at','events_through','support','stabilization_confirmed') if k in evidence}
    r['reasons']=reasons;r['eligible']=not reasons
    return r

def plan(candidates,cash,config,*,idea_limit=None):
    ordered=sorted((r for r in candidates if r['eligible']),key=lambda r:r['rank'],reverse=True)
    distinct={}
    for r in ordered:distinct.setdefault(r['symbol'],r)
    shortlist=list(distinct.values())[:5];funded=[];used=Decimal(0);sectors={}
    # OPT-NCOME can skip unfundable strikes and continue to the next stock.
    chosen=set()
    for r in (ordered if idea_limit else shortlist):
        if idea_limit and len(funded)>=idea_limit:break
        if r['symbol'] in chosen:continue
        r['fundable']=False
        if cash['remaining'] is None:r['funding_reason']='Cash UNKNOWN';continue
        amount=dec(r['assignment'])+dec(config['charges']);base=dec(cash['cash']);sector=r['sector']
        if r['symbol'] in cash['blocked']:r['funding_reason']='Existing/working short PE';continue
        existing_stock=sum(dec(p['delivery']) for p in cash['positions'] if p['underlying']==r['symbol'])
        if amount+used>dec(cash['remaining']):r['funding_reason']='Alternative: simultaneous cash exhausted';continue
        if amount+existing_stock>base*dec(config['stock_cap_pct'])/100:r['funding_reason']='Stock concentration cap';continue
        # Existing exposure has no verified sector mapping in v1: reserve all against each sector.
        if amount+sectors.get(sector,Decimal(0))+dec(cash['reserve'])>base*dec(config['sector_cap_pct'])/100:r['funding_reason']='Sector concentration cap';continue
        chosen.add(r['symbol'])
        r['fundable']=True;used+=amount;sectors[sector]=sectors.get(sector,Decimal(0))+amount;funded.append(r)
    return (funded if idea_limit else shortlist),funded
