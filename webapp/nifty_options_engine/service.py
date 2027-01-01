"""Connect NIFTY tickets/ledger to the shared durable execution service."""
from copy import deepcopy
from observability.usage_tracker import tracked
from app_time import to_ist, is_quote_fresh

from .ledger import NiftyStrategyRepository
from .reconciliation import allocate_nifty_positions
from .risk_validator import calculate_nifty_portfolio_risk
from .ticket import build_ticket, number, quote_values, nearby_spread_candidates
from trade_protected_execution import ProtectedExecutionRepository, basket_remaining


@tracked("nifty_options_engine.service:load_market_context", boundary="load_market_context")
def load_market_context(kite, account, db_path, selection, config, now, instruments,
                        live_ack_enabled=False, cache=None, mmi=None, quote_clock=None, *, exit_only=False, nifty3_entry=False):
    """Read broker data using the existing session; never submits orders."""
    from collections import defaultdict
    from datetime import datetime
    from monthly_risk_control import MonthlyRiskRepository
    from pnl_service import PnlRepository, snapshot_from_kite_positions

    now = to_ist(now)
    ledger = NiftyStrategyRepository(db_path)
    ledger.ensure_schema()
    master = {row["tradingsymbol"]: row for row in instruments if row.get("name") == "NIFTY"}
    raw_positions = list((kite.positions() or {}).get("net") or [])
    positions_refreshed_at = datetime.now(now.tzinfo).isoformat()
    mode = selection.get("mode", "PAPER")
    session_fingerprint = None
    if mode == "LIVE":
        import hashlib
        user_id = str((kite.profile() or {}).get("user_id") or "")
        if not user_id:
            raise PermissionError("Kite account identity could not be verified.")
        session_fingerprint = hashlib.sha256(user_id.encode()).hexdigest()
    allocations = ledger.position_allocations(account, mode)
    broker_positions = []
    for row in raw_positions:
        symbol = str(row.get('tradingsymbol') or '')
        if not symbol.startswith('NIFTY') or not row.get('quantity'):
            continue
        instrument = master.get(symbol) or {}
        broker_positions.append({**row, 'account_id':account, 'strike':instrument.get('strike'),
            'expiry':str(instrument.get('expiry') or '')[:10], 'option_type':instrument.get('instrument_type'),
            'lot_size':instrument.get('lot_size'), 'instrument_token':instrument.get('instrument_token')})
    broker_orders = [{**row, 'account_id':account} for row in kite.orders()
                     if str(row.get('tradingsymbol') or '').startswith('NIFTY')]
    if nifty3_entry:
        # Exclude similarly named cash instruments (e.g. NIFTY ETFs).
        # Keep other NFO exposure in the portfolio risk calculation.
        broker_orders = [o for o in broker_orders if o.get('exchange') in (None, '', 'NFO')]
    if exit_only:
        # NIFTY 3.0 manual exit. No entry optimizer, directional scan or entry margin preview.
        if mode != "LIVE" or not live_ack_enabled or not session_fingerprint:
            raise PermissionError("Kite LIVE exit permission and verified identity required.")
        from .market_session import get_nse_market_session
        symbols = {selection.get(k) for k in ("short_pe", "hedge_pe", "short_ce", "hedge_ce") if selection.get(k)}
        if not symbols or not symbols.issubset(master):
            raise PermissionError("Verify the basket against the current NIFTY instrument master.")
        quotes = kite.quote(["NFO:" + s for s in sorted(symbols)])
        at = quote_clock() if quote_clock else now
        return dict(now=at, instruments=instruments, quotes=quotes, positions=broker_positions,
                    orders=broker_orders, allocations=allocations, session_fingerprint=session_fingerprint,
                    live_ack_enabled=True, market_open=get_nse_market_session(at)["regular_session_open"])
    if mode == 'PAPER':
        totals = defaultdict(int)
        for row in allocations:
            totals[row['tradingsymbol']] += row['quantity']
        positions = [{**next(row for row in allocations if row['tradingsymbol']==symbol),
                      'quantity':quantity,'strategy_id':''} for symbol,quantity in totals.items() if quantity]
        orders = []
    else:
        positions, orders = broker_positions, broker_orders
    symbols = {str(selection.get(key) or "") for key in ("short_pe", "hedge_pe", "short_ce", "hedge_ce")}
    symbols.update(row["tradingsymbol"] for row in positions + broker_positions)
    for pairs in nearby_spread_candidates(selection, instruments, config['default_hedge_width_points']).values():
        for pair in pairs:
            symbols.update(row['tradingsymbol'] for row in pair)
    from .optimizer import candidate_quote_keys
    # Fetch spot first so quote acquisition and optimizer use the same OTM universe.
    anchor_quote = kite.quote(["NSE:NIFTY 50"]).get("NSE:NIFTY 50") or {}
    symbols.update(key.removeprefix("NFO:") for key in candidate_quote_keys(selection, instruments,
        config['default_hedge_width_points'], spot=anchor_quote.get('last_price'), now=now))
    keys = ["NFO:" + symbol for symbol in symbols if symbol] + ["NSE:NIFTY 50", "NSE:INDIA VIX"]
    quotes = kite.quote(keys)
    spot_quote = quotes.get("NSE:NIFTY 50") or {}
    from .market_session import get_nse_market_session
    if quote_clock is not None:
        # NIFTY 3 and NIFTY 2 balance reviews. Compare broker timestamps to receipt, not request start.
        from app_time import is_quote_fresh
        now = quote_clock()
        selected = ['NSE:NIFTY 50'] + ['NFO:'+selection[k] for k in
            ('short_pe','hedge_pe','short_ce','hedge_ce') if selection.get(k)]
        if nifty3_entry:
            from nifty3.spot import receipt_time
            now = receipt_time(quotes, selected, quote_clock)
        elif get_nse_market_session(now).get('regular_session_open') and any(
                not is_quote_fresh(quotes.get(key) or {},15,now) for key in selected):
            latest = kite.quote(selected)
            now = quote_clock()
            quotes.update({key: latest.get(key) or {} for key in selected})
            spot_quote = quotes['NSE:NIFTY 50']
    market_session = get_nse_market_session(now)
    market_open = market_session['regular_session_open']
    # Reuse the existing monthly ledger and its actual-position P&L snapshot.
    pnl = PnlRepository(db_path)
    daily = snapshot_from_kite_positions(raw_positions, account_id=account, trade_date=now.date())
    pnl.upsert_daily_records(daily, audit_event="NIFTY_V2_RISK_REFRESH")
    pnl.upsert_account_daily_summary(daily, account_id=account, trade_date=now.date(), source="ACCOUNT_DAILY")
    monthly = MonthlyRiskRepository(db_path).latest_snapshot(account, now.date())
    # Margin-service failure cannot veto order submission under the user's
    # broker-authoritative margin policy. Do not log SDK exception messages.
    funds = None
    broker_available_margin = broker_available_funds = None
    try:
        equity = (kite.margins() or {}).get('equity') or {}
        available = equity.get('available') or {}
        if equity.get('enabled') is True:
            broker_available_margin = number(equity.get('net'))
            broker_available_funds = number(available.get('live_balance'))
        funds = number(available.get('live_balance'))
        if funds is None:
            funds = number(available.get('cash'))
    except Exception:
        pass
    context = dict(now=now, instruments=instruments, quotes=quotes, positions=positions,
                   broker_positions=broker_positions, broker_orders=broker_orders,
                   positions_refreshed_at=positions_refreshed_at,
                   broker_allocations=ledger.position_allocations(account, "LIVE"),
                   allocations=allocations, orders=orders, monthly=monthly, margin=None, funds=funds,
                   broker_available_margin=broker_available_margin, broker_available_funds=broker_available_funds,
                   spot=spot_quote.get("last_price"), vix=(quotes.get("NSE:INDIA VIX") or {}).get("last_price"),
                   spot_timestamp=str(spot_quote.get("timestamp") or ""), market_open=market_open, market_session=market_session,
                   live_ack_enabled=live_ack_enabled, session_fingerprint=session_fingerprint)
    from .directional_market import load_directional_context
    context["dtv"] = load_directional_context(kite, account, now, instruments, spot_quote, config, cache, mmi, market_session=market_session)
    if nifty3_entry and quote_clock and market_open:
        # Refresh just the reviewed contracts after slow history and ledger reads.
        latest = kite.quote(selected)
        now = receipt_time(latest, selected, quote_clock)
        quotes.update({key: latest.get(key) or {} for key in selected})
        spot_quote = quotes['NSE:NIFTY 50']
        session = get_nse_market_session(now)
        context.update(now=now, spot=spot_quote.get('last_price'), spot_timestamp=str(spot_quote.get('timestamp') or ''),
                       market_session=session, market_open=session['regular_session_open'])
    draft = build_ticket(selection, context, config)
    payloads = draft["order_payloads"]
    if payloads and all(row["price"] > 0 and row["quantity"] > 0 for row in payloads):
        try:
            margin = kite.basket_order_margins(payloads)
            amounts = [number((margin.get(key) or {}).get('total')) for key in ('initial','final')]
            context['margin'] = max(amounts) if all(value is not None and value > 0 for value in amounts) else None
        except Exception:
            context['margin'] = None
    if quote_clock is not None:
        context['now'] = quote_clock()
        context['market_session'] = get_nse_market_session(context['now'])
        context['market_open'] = context['market_session']['regular_session_open']
    return context


def persist_review(db_path, account, ticket):
    if not ticket["eligible"]:
        raise PermissionError("Resolve every blocking check before starting review.")
    repo = ProtectedExecutionRepository(db_path)
    record = repo.create_basket_review(account, ticket, ticket["mode"])
    ledger = NiftyStrategyRepository(db_path)
    ledger.ensure_schema()
    strategy = ledger.create_strategy(account, record["id"], ticket["strategy_type"],
                                      ticket["legs"], ticket["mode"])
    record["strategy_id"] = strategy
    # Persist group/pair membership before any broker submission. Capital remains
    # unverified until complete fills and a separately verified capital snapshot.
    from smart_closer_repository import SmartCloserRepository
    closer = SmartCloserRepository(db_path)
    closer.ensure_schema()
    closer.register(account, strategy, ticket["mode"])
    return repo.save(record)


def sync_execution_fills(db_path, record):
    ledger = NiftyStrategyRepository(db_path)
    ledger.ensure_schema()
    for purpose, legs in (("ENTRY", record["legs"]), ("EXIT", record.get("exit_legs", []))):
        for leg in legs:
            if not leg["order_id"]:
                continue
            ledger.register_order(record["account_id"], record["strategy_id"],
                                  leg["payload"]["tradingsymbol"], leg["order_id"], purpose)
            for raw in leg.get("trades", []):
                ledger.record_fill(record["account_id"], {
                    **raw, "price": raw.get("average_price") or raw.get("price"),
                    "filled_at": raw.get("fill_timestamp"), "fees": raw.get("fees"),
                })


@tracked("nifty_options_engine.service:approve_entry", boundary="approve_entry")
def approve_entry(record, context, config):
    """Reprice whole final basket, using actual hedge cost after BUY fills."""
    context = deepcopy(context)
    allocations = context.get("allocations") or []
    allocation = allocate_nifty_positions(context["positions"], allocations)
    if allocation["block_new_entries"]:
        raise PermissionError("Position allocations differ from fresh broker quantities.")
    own = [row for row in allocations if row["strategy_id"] == record["strategy_id"]]
    for position in context["positions"]:
        used = sum(row["quantity"] for row in own if row["tradingsymbol"] == position["tradingsymbol"]
                   and row.get("product", "NRML") == position.get("product", "NRML"))
        position["quantity"] -= used
    context["positions"] = [row for row in context["positions"] if row["quantity"]]
    context["allocations"] = [row for row in allocations if row["strategy_id"] != record["strategy_id"]]
    own_ids = {leg["order_id"] for leg in record["legs"] if leg["order_id"]}
    context["orders"] = [row for row in context["orders"] if str(row.get("order_id")) not in own_ids]
    fresh = build_ticket(record["preview"]["selection"], context, config)
    if not fresh["eligible"]:
        raise PermissionError("Fresh checks blocked entry: " + "; ".join(
            row["name"] for row in fresh["checks"] if row["status"] == "BLOCK"))
    saved = record["preview"]["order_payloads"]
    if [(row["tradingsymbol"], row["quantity"]) for row in fresh["order_payloads"]] != [
            (row["tradingsymbol"], row["quantity"]) for row in saved]:
        raise PermissionError("Contract/quantity changed. Build a new review.")
    worst = deepcopy(fresh["legs"])
    for row, payload, execution in zip(worst, saved, record["legs"]):
        filled = execution["filled"]
        quantity = payload["quantity"]
        # A partial fill is not the cost of the entire order. The remainder
        # remains constrained by its saved LIMIT, including resumed condors.
        price = (execution["average"] * filled + payload["price"] * (quantity - filled)) / quantity
        # Reviewed LTP limits may rest away from the current bid/ask; this is
        # intentional. Never silently reprice a reviewed order or assume it filled.
        # NIFTY3 accepts resting LIMITs. A worse book delays fills but cannot
        # worsen a fixed LIMIT fill. Keep actual fills and all fresh ticket checks.
        fixed = (record.get('origin')=='NIFTY3' and record.get('fixed_entry_limits') is True
                 and payload.get('order_type')=='LIMIT' and execution['payload']==payload)
        if payload['transaction_type']=='BUY':
            row['ask'] = price if fixed or filled==quantity else max(price,row['ask'])
        else:
            row['bid'] = price if fixed or filled==quantity else min(price,row['bid'])
    risk = calculate_nifty_portfolio_risk(
        context["positions"], {"legs": worst}, config={**config, "estimated_execution_costs_inr": fresh["estimated_fees"]},
        strategy_allocations=context["allocations"], pending_orders=context["orders"])
    if (risk["risk_status"] != "PASS" or risk["new_strategy_max_loss"] is None
            or risk["new_strategy_max_loss"] + fresh["estimated_fees"] > record["preview"]["max_loss"]):
        raise PermissionError("Actual hedge cost or refreshed portfolio exceeds the reviewed risk.")
    return risk


@tracked("nifty_options_engine.service:approve_exit", boundary="approve_exit")
def approve_exit(record, context, close_hedges=False):
    """Only actual reducing quantities; never infer safety from an 'exit' label."""
    orphan_cleanup = not any(leg["filled"] for leg in record["legs"]
                             if leg["payload"]["transaction_type"] == "SELL")
    if record["mode"] == "LIVE" and not context.get("market_open"):
        raise PermissionError("Exchange session is closed.")
    if record["mode"] == "LIVE":
        allocation = allocate_nifty_positions(context["positions"], context.get("allocations") or [])
        if allocation["block_new_entries"]:
            raise PermissionError("Reconcile strategy ownership before submitting an automated exit.")
        if close_hedges or orphan_cleanup:
            from .reconciliation import reconcile_nifty_positions
            if reconcile_nifty_positions(context.get("allocations") or [])["block_new_entries"]:
                raise PermissionError("Resolve uncovered shorts before disposing of protective hedges.")
    original_shorts = {leg["payload"]["tradingsymbol"] for leg in record["legs"]
                       if leg["payload"]["transaction_type"] == "SELL"}
    if close_hedges and any(row["tradingsymbol"] in original_shorts and row["quantity"] < 0
                           for row in context["positions"]):
        raise PermissionError("A short position remains open. Keep the protective hedge.")
    prices = {}
    for leg in record["legs"]:
        payload = leg["payload"]
        symbol = payload["tradingsymbol"]
        target = payload["transaction_type"] == ("BUY" if close_hedges or orphan_cleanup else "SELL")
        if not leg["filled"]:
            continue
        if not target:
            continue
        remaining = basket_remaining(record, leg)
        if remaining <= 0:
            continue
        quote = context["quotes"].get("NFO:" + symbol) or {}
        master = next((row for row in context['instruments'] if row['tradingsymbol'] == symbol), {})
        from pair_exit_review import executable_exit_limit
        price = executable_exit_limit(quote, 'SELL' if payload['transaction_type']=='BUY' else 'BUY',
                                      remaining, master.get('tick_size'), context['now'])
        prices[symbol] = price
        if record["mode"] == "LIVE":
            owned = sum(row["quantity"] for row in context.get("allocations") or []
                        if row.get("strategy_id") == record["strategy_id"]
                        and row.get("tradingsymbol") == symbol and row.get("product") == "NRML")
            direction = 1 if payload["transaction_type"] == "BUY" else -1
            if direction * owned < remaining:
                raise PermissionError("Exit exceeds this strategy's remaining allocated fills.")
        fresh = is_quote_fresh(quote, 120, context['now'])
        qty = sum(row["quantity"] for row in context["positions"] if row["tradingsymbol"] == symbol
                  and row.get("product") == "NRML")
        sign = 1 if payload["transaction_type"] == "BUY" else -1
        pending = any(row.get("tradingsymbol") == symbol and row.get("status") not in
                      {"COMPLETE", "CANCELLED", "REJECTED"} for row in context["orders"])
        if not fresh or not price or sign * qty < remaining or pending:
            raise PermissionError("Exit needs fresh prices, available position quantity and no conflicting open order.")
    return prices


def live_snapshot_gate(snapshot, lots=2, maximum_lots=2, strategy_type=None):
    """Retain the existing NIFTY vetoes; missing evaluations never mean PASS."""
    no_trade = snapshot.get('no_trade_decision') or {}
    quality = snapshot.get('data_quality') or {}
    confidence = snapshot.get('confidence_score') or {}
    reasons = []
    # Operator-facing categories only. Never echo provider errors or account data.
    issues = []
    if snapshot.get('error'):
        issues.append('Risk calculation failed. Refresh NIFTY market data')
        reasons.append('Existing NIFTY risk evaluation failed')
    if no_trade.get('allowed') is not True or no_trade.get('no_trade') is not False:
        issues.append('Check the NIFTY no-trade decision for events, regime or monthly loss limits')
        reasons.extend(no_trade.get('reasons') or ['Regime/event/monthly evaluation unavailable or blocked'])
    if quality.get('status') != 'GOOD' or quality.get('live_order_enabled') is not True:
        reasons.append('Existing NIFTY data quality is not GOOD')
    if confidence.get('action') not in {'FULL_SIZE', 'HALF_SIZE'} or confidence.get('hard_blocks'):
        issues.append('Check NIFTY confidence and its hard blocks')
        reasons.extend(confidence.get('hard_blocks') or ['Existing NIFTY confidence gate blocked'])
    multiplier = number(confidence.get('position_size_multiplier'))
    if multiplier is None or lots > int(maximum_lots * min(1, max(0, multiplier))):
        reasons.append('Requested lots exceed the existing confidence sizing allowance')
    suggestion = snapshot.get('suggestion') or {}
    if suggestion.get('allowed') is not True:
        issues.append('Check NIFTY allocation and strategy eligibility')
        reasons.append(str(suggestion.get('skip_reason') or 'Existing NIFTY allocation/layer/strategy gate blocked'))
    if strategy_type and suggestion.get('selected_strategy') != strategy_type:
        reasons.append('Selected structure differs from the existing NIFTY strategy approval')
    return {'allowed': not reasons, 'review_issues': issues, 'reason': '; '.join(str(x) for x in reasons) or 'Existing NIFTY live risk checks passed.'}
