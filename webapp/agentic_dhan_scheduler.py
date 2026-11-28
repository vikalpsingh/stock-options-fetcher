"""One-minute PAPER exit monitor for registered AgenticDhan executions only."""
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from app_time import to_ist
from agentic_dhan import evaluate_position, amount
from execution_pair_analytics import pair_pnl
from pair_exit_review import executable_exit_limit, save_exit_review, exit_stage
from trade_pair_exit import prepare_pair_exit
from trade_protected_execution import submit_basket_exit, basket_remaining


def cmp_review(record, broker, now):
    keys=['NFO:'+leg['payload']['tradingsymbol'] for leg in record['legs']]
    quotes=broker.get_quote(keys)
    master={r['tradingsymbol']:r for r in broker.get_instruments('NFO')}
    prices={}; conservative=deepcopy(quotes)
    for leg in record['legs']:
        qty=basket_remaining(record,leg)
        if qty<=0:continue
        p=leg['payload'];symbol=p['tradingsymbol'];side='BUY' if p['transaction_type']=='SELL' else 'SELL'
        q=quotes.get('NFO:'+symbol,{})
        tick=amount(master.get(symbol,{}).get('tick_size'))
        executable_exit_limit(q,side,qty,float(tick),now)
        ltp=amount(q.get('last_price'))
        if ltp<=0:raise PermissionError('Fresh positive CMP required.')
        price=float((ltp/tick).to_integral_value(rounding=ROUND_CEILING if side=='BUY' else ROUND_FLOOR)*tick)
        prices[symbol]=price
        # Never overstate attainable profit when LTP is less favorable than depth.
        levels=conservative['NFO:'+symbol]['depth']['sell' if side=='BUY' else 'buy']
        for level in levels:
            level['price']=max(level['price'],price) if side=='BUY' else min(level['price'],price)
    # Different remaining leg quantities are expected after short buyback.
    # Entry/reconciliation states establish ownership; realized short P&L must
    # remain included while the standalone long awaits its target check.
    mark=pair_pnl(record,conservative,now)
    return prices,dict(verified=not mark['reasons'],fresh=mark['estimated_total_net_pnl'] is not None,
                      estimated_total_net_pnl=mark['estimated_total_net_pnl'])


def monitor_account(agents, executions, account, broker_factory, now, session_open, trading_dates):
    now=to_ist(now)
    config=agents.config(account)
    if not config.get('monitor_enabled') or not config.get('profile_enabled'):
        return {'status':'STOPPED'}
    if not (9,10)<=(now.hour,now.minute)<=(15,40) or not session_open:
        return {'status':'OUTSIDE_SESSION'}
    owned=[p for p in agents.positions(account,'PAPER') if p['state']!='CLOSED']
    if not owned:return {'status':'NO_OPEN_POSITIONS'}
    token=agents.claim_monitor(account,now.strftime('%Y-%m-%dT%H:%M'))
    if not token:return {'status':'BUSY_OR_ALREADY_CHECKED'}
    results=[]
    try:
        broker=broker_factory(account)
        if broker.paper_trading is not True or getattr(broker,'dry_run',False):
            raise PermissionError('Agent monitor is PAPER-only; LIVE adapter rejected.')
        for position in owned:
            if not agents.config(account).get('monitor_enabled'):break
            saved=executions.get(account,position['execution_id'])
            if saved.get('kind')!='TRADE_PAIR':
                from trade_protected_execution import reconcile_execution
                saved=reconcile_execution(executions,account,saved['id'],broker)
                agents.sync_position(account,saved)
            if saved.get('kind')!='TRADE_PAIR' and saved['state'] not in {'OPEN','SPREAD_ACTIVE'}:
                results.append(dict(execution_id=saved['id'],action='ENTRY_PENDING'))
                continue
            record=prepare_pair_exit(executions,account,position['execution_id'],broker)
            agents.sync_position(account,record)
            if record['state']=='CLOSED':
                results.append(dict(execution_id=record['id'],action='CLOSED'));continue
            # No adoption of failed/incomplete entries or manual recovery positions.
            if record['state'] in {'RECONCILIATION_REQUIRED','HEDGE_PENDING','HEDGE_PARTIAL','HEDGE_FILLED','RECOVERY_READY'}:
                results.append(dict(execution_id=record['id'],action='REVIEW_REQUIRED'));continue
            prices,mark=cmp_review(record,broker,now)
            decision=evaluate_position(dict(position,state='ACTIVE'),mark,now,trading_dates,True,settings=agents.config(account))
            # Once a loss/time exit is durably initiated, finish reducing exposure
            # even if prices recover between short and hedge fills.
            if record.get('agent_exit_reason') in {'INTRADAY_CAPITAL_LOSS_LIMIT','MAX_HOLDING_TRADING_DAYS'} and mark['verified'] and mark['fresh']:
                decision.update(action='CLOSE_PAIR',reason=record['agent_exit_reason'])
            results.append(dict(execution_id=record['id'],**decision))
            if decision['action']!='CLOSE_PAIR':continue
            if decision['reason'] in {'INTRADAY_CAPITAL_LOSS_LIMIT','MAX_HOLDING_TRADING_DAYS'} and not record.get('agent_exit_reason'):
                record['agent_exit_reason']=decision['reason']
                record=executions.save(record)
            stage=exit_stage(record)
            target='SELL' if stage=='HEDGES' else 'BUY'
            pending=[leg for leg in record.get('exit_legs',[]) if leg['status'] not in {'COMPLETE','CANCELLED','REJECTED','NOT_SUBMITTED'}]
            if pending:
                # A modification timeout must remain unresolved, never blindly repeated.
                for leg in pending:
                    if not agents.config(account).get('monitor_enabled'):break
                    if leg['status'] not in {'OPEN','PENDING','PARTIAL'} or leg.get('agent_modify_state')=='UNKNOWN':
                        raise PermissionError('Pending exit requires reconciliation before repricing.')
                    if leg['payload']['transaction_type']!=target:continue
                    price=prices[leg['payload']['tradingsymbol']]
                    if price==leg['payload']['price']:continue
                    leg['agent_modify_state']='UNKNOWN'
                    record=executions.save(record) # shared CAS prevents simultaneous manual claims
                    broker.modify_order('regular',leg['order_id'],{'price':price,'order_type':'LIMIT'})
                    leg=next(x for x in record['exit_legs'] if x['order_id']==leg['order_id'])
                    leg['payload']['price']=price;leg['agent_modify_state']='CONFIRMED'
                    record=executions.save(record)
                continue
            if not agents.config(account).get('monitor_enabled'):break
            record=save_exit_review(executions,record,prices,now=now)
            def validate(current,stage):
                fresh_prices,fresh_mark=cmp_review(current,broker,now)
                verdict=evaluate_position(dict(position,state='ACTIVE'),fresh_mark,now,trading_dates,True,settings=agents.config(account))
                committed_reduction=current.get('agent_exit_reason') in {'INTRADAY_CAPITAL_LOSS_LIMIT','MAX_HOLDING_TRADING_DAYS'} and fresh_mark['verified'] and fresh_mark['fresh']
                if (verdict['action']!='CLOSE_PAIR' and not committed_reduction) or fresh_prices!=prices:
                    raise PermissionError('Profit/loss target or CMP changed; wait for next check.')
            record=submit_basket_exit(executions,account,record['id'],broker,validate,prices,
                                     acknowledged=True,close_hedges=stage=='HEDGES')
            agents.sync_position(account,record)
        status='CHECKED'
    except Exception as exc:
        status='REVIEW_REQUIRED'
        results.append(dict(error=type(exc).__name__)) # never persist broker exception text
    agents.finish_monitor(account,token,status,results)
    return dict(status=status,results=results)
