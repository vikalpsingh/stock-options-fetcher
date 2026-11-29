"""Read-only research diagnostics from realised fill-ledger results.

Net realised P&L already includes fees and actual execution slippage. Never
subtract either a second time. No synthetic returns or trading approval.
"""
from collections import defaultdict
from datetime import datetime
from math import isfinite
from statistics import mean
from nifty_options_engine.analytics import strategy_performance
from nifty_options_engine.ledger import NiftyStrategyRepository
from trade_protected_execution import ProtectedExecutionRepository


SEGMENTS=('strategy_version','holding_mode','market_regime','entry_hour','expiry_dte',
          'short_delta_band','hedge_width','credit_efficiency_band','vix_band','day_of_week','exit_reason')


def number(value):
    if isinstance(value,bool):return None
    try:return float(value) if isfinite(float(value)) else None
    except (TypeError,ValueError):return None


def baseline(target=1200,stop=2450,cost=300):
    if any(number(v) is None for v in (target,stop,cost)) or min(target,stop)<=0 or cost<0:
        raise ValueError('Positive target/stop and nonnegative costs required')
    return dict(target=target,stop=stop,illustrative_cost=cost,
                breakeven_before_costs_pct=100*stop/(target+stop),
                breakeven_after_costs_pct=100*(stop+cost)/(target+stop),
                basis='Illustrative target/stop arithmetic, not measured historical performance')


def summary(rows):
    net=[r['net'] for r in rows];wins=[x for x in net if x>0];losses=[x for x in net if x<0]
    gross_wins=[r['gross'] for r in rows if r['gross']>0];gross_losses=[-r['gross'] for r in rows if r['gross']<0]
    costs=[r['fees'] for r in rows];equity=peak=drawdown=0;streak=longest=0
    for pnl in net:
        equity+=pnl;peak=max(peak,equity);drawdown=max(drawdown,peak-equity)
        streak=streak+1 if pnl<0 else 0;longest=max(longest,streak)
    def avg(key):
        values=[number(r.get(key)) for r in rows]
        return mean(values) if values and all(v is not None for v in values) else None
    denominator=(mean(gross_wins)+mean(gross_losses)) if gross_wins and gross_losses else None
    return dict(total_trades=len(rows),winning_trades=len(wins),losing_trades=len(losses),
        flat_trades=sum(x==0 for x in net),win_rate_pct=100*len(wins)/len(net) if net else None,
        average_net_win=mean(wins) if wins else None,average_net_loss=mean(losses) if losses else None,
        average_gross_win=mean(gross_wins) if gross_wins else None,average_gross_loss=mean(gross_losses) if gross_losses else None,
        largest_net_win=max(wins) if wins else None,largest_net_loss=min(losses) if losses else None,
        gross_profit=sum(gross_wins) if rows else None,gross_loss=sum(gross_losses) if rows else None,
        charges=sum(costs) if rows else None,net_pnl=sum(net) if net else None,
        net_expectancy=mean(net) if net else None,profit_factor=sum(wins)/abs(sum(losses)) if losses else None,
        maximum_drawdown_inr=drawdown if net else None,drawdown_basis='Closed-trade equity; intratrade drawdown unavailable',
        maximum_consecutive_losses=longest if net else None,
        breakeven_win_rate_pct=100*(mean(gross_losses)+mean(costs))/denominator if denominator else None,
        average_holding_calendar_days=avg('holding_days'),average_mae=avg('mae'),average_mfe=avg('mfe'),
        average_trade_return_on_margin_pct=avg('margin_return_pct'),
        average_trade_return_on_capital_pct=avg('capital_return_pct'),
        estimated_slippage= sum(r['slippage'] for r in rows) if rows and all(r.get('slippage') is not None for r in rows) else None)


def report(raw_rows):
    seen={};excluded=defaultdict(int);rows=[]
    for raw in raw_rows:
        key=raw['strategy_id']
        if key in seen:
            if seen[key]!=raw:raise ValueError('Conflicting duplicate strategy result')
            continue
        seen[key]=raw
        if raw.get('status') not in {'FULLY_CLOSED','CLOSED_INCOMPLETE_ENTRY'}:
            excluded['not_fully_closed']+=1;continue
        gross,fees,net=map(number,(raw.get('realised_gross'),raw.get('fees'),raw.get('realised_net')))
        if None in (gross,fees,net) or fees<0:
            excluded['unknown_charges_or_pnl']+=1;continue
        if abs(gross-fees-net)>.01:
            excluded['cost_reconciliation_mismatch']+=1;continue
        try:
            opened=datetime.fromisoformat(raw['entry_date']);closed=datetime.fromisoformat(raw['exit_date'])
            if closed<opened:raise ValueError()
        except (TypeError,ValueError,KeyError):
            excluded['invalid_dates']+=1;continue
        r={**raw,'net':net,'gross':gross,'fees':fees,'holding_days':(closed-opened).total_seconds()/86400,
           'month':closed.strftime('%Y-%m'),'year':str(closed.year),
           'day_of_week':opened.strftime('%A'),'entry_hour':raw.get('entry_hour','UNKNOWN'),
           'slippage':number(raw.get('estimated_slippage'))}
        for source,key in [('verified_initial_margin','margin_return_pct'),('verified_allocated_capital','capital_return_pct')]:
            capital=number(raw.get(source));r[key]=100*net/capital if capital and capital>0 else None
        rows.append(r)
    rows.sort(key=lambda r:(r['exit_date'],r['strategy_id']))
    segments={}
    for field in (*SEGMENTS,'month','year'):
        grouped=defaultdict(list)
        for row in rows:grouped[str(row.get(field) if row.get(field) is not None else 'UNKNOWN')].append(row)
        segments[field]={key:summary(group) for key,group in grouped.items()}
    return dict(status='NO_VALIDATED_STRATEGY',summary=summary(rows),segments=segments,
        excluded=dict(excluded),submitted_records=len(seen),baseline=baseline(),
        limitations=['Actual fills only; not a historical option-chain replay.',
            'Unrecorded regime, MAE/MFE, slippage and verified capital remain UNKNOWN.',
            'Associations by segment do not prove causes. No out-of-sample validation or LIVE approval.'])


def account_report(path,account,mode):
    if mode not in {'LIVE','PAPER'}:raise ValueError('Choose PAPER or LIVE')
    executions=ProtectedExecutionRepository(path)
    owners={r['strategy_id']:r for r in executions.recent_baskets(account)
            if r.get('origin')=='NIFTY3' and r.get('mode')==mode and r.get('strategy_id')}
    ledger=NiftyStrategyRepository(path);ledger.ensure_schema();results=[]
    for strategy in ledger.strategies(account,mode):
        if strategy['strategy_id'] not in owners:continue
        owner=owners[strategy['strategy_id']];row=strategy_performance(strategy)
        metadata=owner.get('research_metadata') or {}
        row.update({key:metadata.get(key,'UNKNOWN') for key in SEGMENTS})
        row['exit_reason']=(owner.get('basket_close_intent') or {}).get('reason','UNKNOWN')
        results.append(row)
    return dict(account_mode=mode,**report(results))
