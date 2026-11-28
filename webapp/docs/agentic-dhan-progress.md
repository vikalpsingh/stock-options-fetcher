# AgenticDhan implementation checkpoint — 2026-11-14

## User decisions
- Use existing TRADE / Kite account, despite AgenticDhan display name.
- 1% net return on deployed capital on trading day 1; 2% total days 2–5.
- Keep holding past day 5 if loss below 5%, rather than unconditional liquidation.
- Capital amount not supplied; required field in setup. LIVE disabled.
- Current policy extends the 2% target after day 5. At/after 15:15 IST, loss of 5% or worse requests paired close. Existing emergency controls must remain independent.

## Delivered foundation (NOT an operational trading agent)
- agentic_dhan.py: deterministic eligible-pair ranking by net-profit/capital, positive verified capital, attainable day-1 target; trading-date-aware 1%/2% policy and 15:15 loss exit decision. No broker methods.
- agentic_dhan_repository.py: SQLite config, execution links, durable uniquely keyed intents and audit metadata. Account/PAPER/LIVE isolation. Entry fills remain in existing TRADE execution ledger; no duplicate fill database.
- agentic_dhan_ui.py: compact setup page, required capital field, explicit non-operational Start button, clear mandate and disabled LIVE status.
- app.py: authenticated /agentic-dhan GET and /agentic-dhan/save POST, Profile Tab Configuration option, nav mapping. Enable AgenticDhan in profile tabs, or visit /agentic-dhan directly. No scheduler activation.
- tests/test_agentic_dhan.py: 10 passing isolated tests for target boundaries, trading-day age, loss trigger, eligibility/capital, restart/dedup race, account/mode separation, invalid capital, safe page rendering.
- app.py compile verified without importing it. Runtime DB/settings not changed by tooling.

## Next stages required (do not claim finished)
1. Integrate scan_best_trade_candidates / fresh build_trade_review with real protected pair objects. Current policy expects adapter-normalized flags; do not trust browser flags. Rank by capital-efficient achievable net profit, retain all TRADE risk checks.
2. Register durable execution intent and frozen basket capital; connect existing start_execution and confirm_short hedge-fill verification under account-scoped scheduler locks.
3. Integrate daily 10:00 and every-minute monitoring into existing scheduler without a second process or overlapping/manual exits. Define one active pair/account and daily entry dedup policy explicitly.
4. Reuse execution_pair_analytics.pair_pnl for verified net group liquidation P&L, then trade_pair_exit/pair_exit_review durable short-first close. Preserve shared symbol locks and scheduler ownership. No blind retry or simultaneous hedge removal.
5. Add user Start/Stop acknowledgement and operational worker readiness. Start currently intentionally unavailable; saved capital never starts orders.
6. Daily/weekly/monthly actual fill/fee reports with separate unrealised marks, exactly-once monthly posting; unresolved fees UNKNOWN.
7. Mock end-to-end PAPER workflow, partial fill/timeout/restart, multiple workers, no eligible pair, holiday/no quote, stop while positions remain, and full paired close. Only then enable PAPER Start; LIVE needs explicit user activation and verified order permission.

No real orders placed, modified or cancelled. No production settings changed. No deployment or automation created.

## Step 2 — PAPER execution handoff (2026-11-14)
- Added agentic_dhan_execution.py: fresh server-review candidate adapter, cost-adjusted attainable profit/capital ranking, 10:00–15:15 entry window, required saved capital and explicit mandate acknowledgement.
- Calls existing TRADE start_execution / reconcile_execution / confirm_short; no alternative broker placement implementation. Strictly rejects LIVE and dry-run adapters at this integration boundary.
- AgentRepository.reserve_entry uses BEGIN IMMEDIATE to atomically reserve one unresolved entry per account, including across trading dates. Entry intent and shared execution record precede broker submission. Orphan intent is RECONCILIATION_REQUIRED, never automatically resent.
- Restart can restore metadata linking to the existing execution by request key. Short submission still requires full hedge fills and freshly renewed approval through the shared validator/CAS path.
- Not activated in UI/scheduler. Callbacks are dependency-injected server review boundaries; application scan/build_trade_review binding and worker still remain. Do not describe the agent as operational.
- New tests: PAPER lifecycle, restart, one SELL only, failed fresh approval, LIVE/no-ack rejection, ambiguous submission without retry, orphan/cross-day intent ownership and invalid review evidence.
- Validation: 36 passed, 1 existing regression failed across tests/test_agentic_dhan.py, tests/test_agentic_dhan_execution.py and tests/test_protected_execution.py. All 16 AgenticDhan tests passed. Existing test_app_renewed_approval_isolated_from_app_import[margin] expects insufficient local margin to raise, whereas current approve_protected_short explicitly treats local margin as advisory. Neither that function nor its test was changed in this milestone. Keep this policy/test mismatch visible; do not silently reinstate or remove risk rules here.
- Both changed handoff modules compiled. Tests used mocked brokers/temp databases; app.py was AST-inspected only, not imported. No live orders.
- Next component: bind the actual TRADE scan/review adapter in app, then add scheduler/manual shared ownership and PAPER worker. Start stays unavailable until that integration and paired exit recovery are tested.

## Profile setup and uniform header — 2026-11-15
- AgenticDhan now reuses the existing NIFTY/Income Desk header markup with an explicit active-tab argument (NIFTY default unchanged), profile-filtered navigation and responsive 10/5/3-column tabs.
- Capital editing moved into Kite Setup. Profile-specific enable checkbox and capital are saved through the existing Save Kite Setup action; switching profile restores that profile's values in JavaScript.
- Enabling adds AgenticDhan to that profile's visible tabs. Feature permission (profile_enabled) is separate from worker activation (enabled remains false). PAPER handoff now enforces profile permission server-side.
- Agent page shows saved capital/status read-only and links to Kite Setup. Legacy /agentic-dhan/save no longer mutates configuration.
- 19 focused AgenticDhan tests passed; profile-switch JS and app.py syntax checked without importing app runtime. No browser visual check, deployment, runtime-data mutation by tooling, or LIVE orders.
- Start still disabled: remaining scheduler/actual scan integration and reporting work from earlier checkpoint is unchanged.

## Closing monitor — 2026-11-15
Implemented PAPER-only Start/Stop on AgenticDhan with explicit simulated closing mandate. Existing scheduler loop invokes the monitor (master switch respected); durable per-account minute claim and non-expiring running token prevent overlap. Runs only during confirmed exchange sessions inside 09:10–15:40 IST, and only if registered AgenticDhan PAPER executions remain open. No automatic entries introduced.

- agentic_dhan_scheduler.py uses existing prepare_pair_exit, pair_pnl and submit_basket_exit. Short BUY first, confirmed short fills before hedge SELL. Each stage checks combined realized + estimated unrealized net return against frozen capital and 1%/2% policy, or existing 15:15/-5% rule.
- CMP LIMIT from fresh last_price rounded to instrument tick. Full executable depth is validated; P&L uses the less favorable of depth and CMP to avoid optimistic triggers. LIMIT orders may remain unfilled; never converted to MARKET.
- Pending current-stage orders are modified, not duplicated, when CMP changes AND target still qualifies. Durable UNKNOWN modification state precedes broker call; timeout blocks further modification until reconciliation. No protective hedge sale with an outstanding short.
- Profit below target: no new order/reprice. An already pending order is not automatically cancelled and may still fill. UI discloses this and Stop semantics.
- Agent positions synchronized to shared execution state; completed intent released only when shared ledger is CLOSED. Full reporting/actual charges remain separate unfinished work.
- UI shows monitor status/last results, refreshes by GET every minute while enabled. Profile-specific broker client, paper_trading=True. LIVE adapters rejected, no env/profile mutation.
- Existing global scheduler is sequential; slow other jobs can delay polling. Minute keys prevent duplicate scans, not a hard real-time SLA.
- A process crash while owning a monitor token fails closed (RUNNING retained); manual reconciliation/recovery is required before restarting this account's monitor. No unsafe lease expiry takeover implemented.

Validation: 26 focused tests passed across AgenticDhan policy/entry/monitor and existing paired exit test. Includes short-first complete close, stop, stale data, session limits, persistent lock, unchanged-target reprice, target drop, unknown modification timeout, LIVE rejection. No live broker calls or app import; temporary databases only. Runtime data preserved. No deployment.

Remaining: operational automatic entry binding, LIVE activation/repricing authorization and cross-worker integration, interrupted-worker recovery UI, detailed daily/weekly/monthly reporting and visual browser validation. Start PAPER monitor is available; it does not start new entry automation.

## Configurable automatic-trading policy milestone — 2026-11-15
Latest user instructions supersede prior carry-after-day-5 behavior: user explicitly chose CLOSE at 15:00 on the final configured trading day, regardless of P&L. Loss threshold applies intraday, not only at 15:00. Target basis remains frozen allocated capital.

Implemented:
- agentic_dhan_config.py validates day-1/later targets, 5% or 10% loss limit, 1–60 whole trading days. Kite Setup displays and saves these per profile; JavaScript restores them on profile change.
- choose_pair now ranks maximum net profit first, capital efficiency only as tie-break. Candidate must be able to reach configured day-one target.
- evaluate_position uses configurable targets, immediate loss threshold and final-day 15:00 liquidation.
- Monitor latches loss/time exit intent before submission so recovered P&L cannot strand the hedge or abort a committed risk-reducing close. Profit-taking still checks combined net return at each stage.
- Profile-bound TradeAgentAdapter and opt-in Kite client injection in scan_best_trade_candidates/load_trade_terminal_state/build_trade_review. Existing interactive callers retain default behavior. Adapter remains PAPER; callback tests verify client/account identity.

Validation: 34 focused AgenticDhan tests pass, Python compilation and Kite Setup JS syntax pass. No live calls, app.py import or runtime data mutations. No deployment.

NOT YET LIVE-READY:
- TradeAgentAdapter is not yet bound into scheduled 10:00 entry activation. Requires production cost estimator (missing estimates must never become zero), authorization snapshots and lifecycle/recovery integration.
- Existing LIVE rejection remains deliberately intact; no automatic new-entry worker has been enabled. UI remains explicit about PAPER-only monitoring and unavailable auto-entry.
- LIVE shared manual/scheduler pending-order ownership, server activation acknowledgement, reconciliation after ambiguous modifications, and restart recovery UI still need end-to-end mocked checks.
- Completion must include a fully connected scan -> fresh review -> hedge BUY -> confirmed fills -> renewed SELL approval -> monitor -> short close -> hedge close -> actual P&L flow. Current changes do not constitute that completion.

## 10:00 scheduled PAPER entry connected — 2026-11-16
- Added agentic_dhan_entry_worker.py and connected it from the existing app scheduler. Top-page START/STOP scheduler controls govern both entry and exit monitoring; separate existing monitor controls remain available.
- Start requires profile enablement, positive saved capital and explicit PAPER entry/exit mandate. No code or test activates LIVE. Start before 10:00; starting at/after 10:00 waits for next trading day. First available tick 10:00–10:04 may scan (existing scheduler polling tolerance); a scan exceeding 10:05 is blocked from submitting. No hours-late catch-up.
- One persisted scan claim per account/day, no rescan or duplicate orders on refresh/restart. No new pair while another AgenticDhan execution remains unresolved/open. Interrupted scan without execution requires review, never blind retry.
- Real application TRADE scan/Step 4 review connected through profile-bound client. Only eligible SELL candidates are considered, converted to protected spreads and ranked by max net profit. All server checks retained. Revalidates contracts, CMP LIMIT payloads and frozen capital immediately before hedge submission; stop during scan prevents BUY.
- Existing start_execution submits only BUY. Later ticks reconcile fills and call existing confirm_short with fresh approve_protected_short, respecting Stop before SELL. Entry state SPREAD_ACTIVE is handed to existing paired-exit monitor only after verified completion.
- Corrected request-key recovery from stored entry-date metadata (the shared execution JSON does not contain request_key). Closed agent intent is released using that durable ownership key.
- Added positive estimated round-trip cost reserve in Kite Setup (default INR 500), explicitly an estimate, not broker-confirmed charges. Used in net-profit selection and estimated liquidation P&L. Actual costs can differ; final reporting must retain unknown actual fees where missing.
- UI reports last scan status and monitor status, top START/STOP, PAPER labeling and late-start behavior. Saving settings still does not start the scheduler.

Validation: full focused AgenticDhan group 39 passed. After additional capital revalidation and SELL-only source filtering, 6 affected entry/adapter tests passed. Python and profile-switch JavaScript syntax checks passed, no app.py import. Mocked brokers and temporary databases only. No live orders or runtime settings changed by tools; no deployment.

Remaining LIVE readiness: explicit server/account activation and acknowledgement, durable shared manual/scheduler locks across LIVE modify/close paths, ambiguous-modification reconciliation/restart recovery controls, full real-account identity and charge validation, and daily/weekly/monthly actual P&L reports. Current scheduled end-to-end flow is PAPER only. Existing sequential scheduler can be delayed by other jobs; it is not a hard real-time 10:00:00 guarantee.


## Superseded fixed entry — Smart Entry dry-run milestone, 2026-11-16
The fixed 10:00 submission described above is removed. See [agentic-smart-entry-progress.md](agentic-smart-entry-progress.md) for current scope, 71 passing focused tests, remaining risk/closing integration and rollback cautions. Feature disabled by default; no automatic Smart Entry orders.

Smart Entry step 1A completed: typed contract/depth/order/capital/monthly-budget evidence wired to the bound adapter. See agentic-smart-entry-progress.md. Event/correlation and closing gates remain blocked; no new order activation.
