# NIFTY Income 2.0 — implementation checkpoint

Updated 2026-10-21. Full user requirements: `docs/nifty-income-v2-request.txt`.
This is an in-progress implementation, NOT production-ready acceptance.

## Constraints

- Preserve all pre-existing uncommitted changes, especially TRADE protected execution.
- Never place, cancel or modify live broker orders in tests.
- Do not import `app.py` in tests: it initializes local runtime state.
- Test pure functions, AST-extracted app functions, mocks and temporary SQLite databases.
- Do not edit runtime `app_settings.json`, `vikalp_income.db`, credentials or exports.
- Run focused tests by phase, not the entire repository suite.
- User authorized continued work after usage resets. Hourly chat heartbeat:
  `continue-nifty-income-2-0`. Disable when all acceptance criteria pass.

## Phase 1: architecture inspected

Frontend is server-rendered HTML/CSS/vanilla JavaScript in Python `app.py`
(`BaseHTTPRequestHandler`, `ThreadingHTTPServer`); do not follow the unrelated
Next.js travel-site README.

| Area | Existing implementation / reuse |
|---|---|
| NIFTY dashboard/routes | `render_nifty_income_panel`, `/nifty-income/*` in app.py |
| NIFTY ticket | `nifty_income_manual_pair_snapshot`, `build_selected_nifty_execution_candidate`, pair review JS/countdown |
| Position actions | `nifty_position_action_candidate_snapshot`, `place_nifty_position_action_order` |
| NIFTY order placement | `execute_nifty_orders` in app.py; currently unsafe acceptance-only BUY gating |
| TRADE protected execution | `trade_protected_execution.py`, SQLite CAS/idempotency, BUY-first, explicit confirm-SELL and reconciliation |
| Kite session/data | `kite_orders.kite_client()`, cached Kite functions; ttl_seconds=0 for fresh checks |
| Existing risk | `risk_engine.py`, `monthly_risk_control.py`, `nifty_options_engine/risk_validator.py`, app risk wrappers |
| Strategies/quotes | `nifty_tactical.py`, `nifty_grow.py`, `nifty_options_engine/workflow.py` |
| SQLite | APP_DB_PATH in app.py; repository classes use additive CREATE TABLE IF NOT EXISTS |
| P&L/import | `pnl_service.py`, `kite_pnl_importer.py`, existing P&L routes |
| Exit jobs | `run_nifty_income_time_exit_job`, `run_nifty_weekly_pair_exit_monitor`, `position_close_scheduler_loop` |
| Scheduling | existing app loop, `kite_pair_scheduler.py`, `nifty_options_engine/scheduler.py` |

Dependency sequence: reconciliation/master metadata → shared portfolio payoff →
verified quote ticket → durable hedge-first executions → fill/strategy ledger →
attributed fees/imports → safe exit/hedge cleanup → monthly analytics → UI consolidation.

## Phase 2: implemented foundation

- `nifty_options_engine/reconciliation.py`: pure normalized position reconciliation,
  same account/recorded strategy/expiry/type/direction, quantity allocated only once.
  Missing ownership/metadata is blocked, not guessed from compatible symbols.
- Canonical `calculate_nifty_portfolio_risk` added to existing risk_validator.py.
  Exact piecewise-linear option expiry payoff at zero and strike breakpoints, with
  call-tail detection. Same account/expiry netting; different expiry losses added.
  Actual fill average cost for current positions; bid/ask for proposed orders.
  Conservative execution-cost argument; hard ceiling of 60000.
- Current and projected risk wrappers in app.py now use canonical service.
  Unknown exposure has None risk/budget, FAIL entry gate, explicit UNKNOWN /
  UNCAPPED labels in server HTML and ticket JavaScript.
- Portfolio read failure now blocks pair review instead of treating positions as empty.
- NIFTY position metadata now obtained from NFO master instead of inferred monthly expiry.
- Existing hedge-integrity workflow uses same reconciliation; partial hedge blocks entries.
- Position-action risk gate no longer converts unknown risk to zero or permits
  SELL_AGAINST_LONG to override the portfolio cap. BUY-only repair remains available.
- `allocate_nifty_positions` now validates recorded allocations against broker net
  positions, rejects duplicate fill/allocation IDs, wrong instrument identity,
  over-allocation, missing broker positions and pending hedge disposal. Shared-symbol
  broker MTM is apportioned by quantity. Canonical risk accepts optional allocation
  and pending-order inputs.
- `nifty_options_engine/ledger.py` adds `NiftyStrategyRepository` with idempotent
  strategy creation, immutable account/order ownership, duplicate-safe confirmed
  fill ingestion and remaining-position allocations. Unknown order fills remain
  UNMATCHED; no inferred ownership. PAPER/LIVE records are segregated.
- `nifty_option_positions` now fetches fresh positions and attaches LIVE ledger
  allocations after enriching from NFO master. Allocations use actual fill costs.
- Additive schema (not executed on runtime DB during tests):
  `nifty_strategies`, `nifty_strategy_legs`, `nifty_order_events`, `nifty_fills`.
- Legacy `calculate_nifty_defined_risk` now delegates to `strategy_risk_summary`
  in the existing canonical risk module. It uses actual leg quantity/expiry and
  executable quote prices, not the historical default lot arguments, invented
  hedge legs or LTP. `validate_nifty_strategy` also incorporates canonical risk.

### Remaining Phase 2 integration work (do first)

- Existing pre-ledger broker positions intentionally show unresolved/unhedged until
  actual allocations exist. Add user-reviewed assignment/import from verified
  order/fill IDs; do NOT guess ownership from compatible symbols.
- Ledger API and allocation reconciliation exist; connect execution order/fill
  ingestion and the reviewed assignment UI. Pass fresh pending orders from app
  callers to canonical risk (service has support, callers not all wired yet).
- Lifecycle groups PARTIAL_SPREAD, SHORT_CLOSED_HEDGE_OPEN, FULLY_CLOSED need ledger
  evidence, not guesses; current group output is conservative.
- Manual pair scalar risk (`calculate_nifty_manual_pair_risk`) and Grow helpers
  still have separate arithmetic. Finish replacing their computations with
  canonical adapters; keep broker margin separate from maximum loss.
  Cockpit packed candidate previews lack explicit hedge quote legs; they now fail
  closed until expanded from verified master/quotes.
- Estimated execution costs default to zero until fee settings are wired.
- Verify repair geometry and quantities with new AST tests before extending actions.
- Independent regime/monthly guards remain. Wire authoritative monthly ledger
  data into entry approval rather than trusting client warnings.

## Phase 3 next: urgent execution work

The unsafe legacy `execute_nifty_orders` entry path now rejects every new SELL
batch before broker access, including naked overrides. PAPER/DRY_RUN now return
previews without broker access. The final durable NIFTY path is not connected yet;
LIVE NIFTY entries intentionally remain disabled at this boundary. Existing
BUY-only repairs and exits retain their separate paths.

`income_v2_config` adds requested defaults and validates settings; hard cap <=60000,
review >=10s, master lot sizes, monthly guard and hedge requirements cannot be
disabled by ordinary settings. Merged into existing `nifty_income_config`.
Settings form and saving new v2 fields remain to implement.

Existing exit batches still use a reason string to identify exits; replace with
actual risk-reduction validation against fresh positions and pending orders.
Do not claim completed hedge-first safety for NIFTY yet. Reuse/extend the durable TRADE
execution service (currently two-leg only) for condors and NIFTY; do not create
another broker service. Persist intentions, order IDs, fills, retries/idempotency.
Block naked overrides under v2. Defaults SUGGESTION_ONLY, live_enabled=false.
SERVER must validate review nonce/countdown, monthly guard, fresh quotes,
master lot size, positions/orders and canonical aggregate risk before each SELL.
TEST/PAPER must never reach live adapters.

## Phases 4–7 pending

The four core ownership tables above exist; full P&L/import/analytics UI remains.
Reuse existing P&L repositories; add the remaining requested strategy-level tables
non-destructively. Do not infer October month net profit from the three winners.
Implement complete-spread exit/hedge cleanup and actual-fill accounting before
monthly statistics/scaling recommendations. Consolidate UI into four sections,
retaining critical risk warnings outside Advanced Details.

## Verification and local startup

Focused check command (does not import app or call brokers):

    python -m pytest tests/test_nifty_portfolio_risk_v2.py tests/test_nifty_workflow.py -q -p no:cacheprovider

Results:
- Risk foundation/workflow: 32 passed.
- Ownership/allocation repository: 12 passed using
  `python -m pytest tests/test_nifty_strategy_allocations.py -q -p no:cacheprovider --basetemp=tmp/nifty-v2-allocation-tests`.
- Initial combined test attempt had 12 fixture errors because pytest could not
  create sandbox temporary directories; the workspace-local retry passed.
- Syntax check passed for app.py, reconciliation.py, ledger.py, risk_validator.py,
  workflow.py before the latest execution-boundary/config changes.
- Execution-boundary/config tests: 12 passed in 17.60s.
- Final milestone command:
  `python -m pytest tests/test_nifty_portfolio_risk_v2.py tests/test_nifty_strategy_allocations.py tests/test_nifty_v2_execution_boundary.py tests/test_nifty_workflow.py -q -p no:cacheprovider --basetemp=tmp/nifty-v2-milestone-check`
  **58 passed in 33.13s**. Includes new canonical legacy-summary tests.
- A final small repair-risk fix preserves missing/invalid candidate loss as unknown
  instead of zero; affected AST wrapper test passed separately (1 passed in 15.94s).
- `git diff --check` passed (only repository line-ending warnings).

Syntax verification must use compile(source, ..., "exec") or AST, without importing
app or writing bytecode.

Local entry point: `python app.py`; defaults http://127.0.0.1:8765.
Do not start the full application during testing until scheduler/live flags are
isolated: startup launches the position-close scheduler. PAPER verification
currently means pure/mocked tests, not clicking legacy NIFTY live GO.

## Files changed for this milestone

Existing: `app.py`, `nifty_options_engine/config.py`,
`nifty_options_engine/risk_validator.py`, `nifty_options_engine/workflow.py`,
`tests/test_nifty_workflow.py`.

New: `nifty_options_engine/reconciliation.py`, `nifty_options_engine/ledger.py`,
`tests/test_nifty_portfolio_risk_v2.py`, `tests/test_nifty_strategy_allocations.py`,
`tests/test_nifty_v2_execution_boundary.py`, and this progress/request documentation.

Other modified/untracked TRADE files and runtime files predate this NIFTY work;
preserve them. No commits or deployment performed.

## 2026-10-21 continuation: basket recovery milestone

Inspected existing changes and resumed the unfinished shared basket executor;
all pre-existing runtime and unrelated modifications were preserved.

Work already present but NOT yet fully validated or wired into app.py:
- trade_protected_execution.py basket REVIEW/countdown, durable BUY intents,
  reconciliation, renewed approval per SELL, short-first staged exits.
- nifty_options_engine/ticket.py executable quote/master/portfolio/monthly/margin checks.
- nifty_options_engine/service.py market context, saved reviews, fill-ledger syncing,
  fresh entry and reducing-exit approval.
- nifty_options_engine/analytics.py actual-fill strategy/monthly calculations.
- ledger.py strategy history reader and config.py quote/cost defaults.
These modules are unfinished integration work, not a completed user-facing tab.

This milestone:
- Fixed interrupted iron-condor SELL continuation. After reconciliation confirms
  all hedges filled, only NOT_SUBMITTED short legs may resume, each with renewed
  server approval. Previously submitted legs are never retried; unresolved
  submissions remain blocked. Existing compare-and-swap persistence is retained.
- Added tests/test_nifty_basket_execution.py, using temporary SQLite and in-memory
  brokers only. PAPER lifecycle includes short close followed by hedge close.
- Seven focused basket tests passed (0.68s): countdown/ack/BUY-only persistence,
  condor resumed approval without duplicate SELL, unknown submission blocking,
  two-stage exits, symbol reservations, accepted unfilled and partial hedge blocks.
  Command: python -m pytest tests/test_nifty_basket_execution.py -q -p no:cacheprovider --basetemp=tmp/nifty-basket-fill-check

Next incomplete work (do not rebuild foundation):
1. Extend basket recovery for terminal rejected/partially filled entries and exits;
   validate structure and ownership before allowing cleanup. Never blindly retry.
2. Test service fresh risk approval, ticket guards, fill sync and analytics using
   temporary databases/mocked market data, without importing app.py.
3. Add requested separate Nifty 2.0 tab, saved review/countdown/explicit GO,
   execution reconciliation and renewed SELL acceptance, visible risk/analytics.
   Apply existing account/profile, TEST mode, live acknowledgement and risk guards.
4. Historical imports/fee reconciliation, profit-capture/exit scheduler lifecycle,
   complete monthly charts and scaling evidence remain unfinished.
LIVE entries remain blocked at the legacy NIFTY boundary. No live broker orders
were placed, modified or cancelled; runtime databases/settings were not edited.

Compatibility validation for the basket recovery milestone:
- tests/test_nifty_basket_execution.py (initial five cases) plus
  tests/test_protected_execution.py: 26 passed in 181.69s. Existing TRADE checks
  include concurrency, missing/disposed hedges, fill identity and AST-extracted
  renewed approval. No app import or live client calls.
- The final seven-case basket file passed separately as recorded above.
- Syntax compilation passed for trade_protected_execution.py and NIFTY ticket,
  service, analytics, ledger and config. Syntax alone does not validate their
  unfinished integration; further targeted service/analytics tests are required.

## 2026-10-21 continuation: ticket and entry-service validation

Inspected checkpoint/request and git status; preserved existing modifications.
- Added tests/test_nifty_ticket_service.py using synthetic master/quotes and
  temporary SQLite. No app.py import or broker client/network use.
- Found and fixed ticket max-loss display omitting estimated execution costs.
  Canonical portfolio cap already includes these costs. The ticket now displays
  strategy payoff loss plus estimated costs, and approve_entry compares the
  refreshed cost-inclusive loss to the same reviewed amount.
- Added server-side checks for enabled=false and allowed_strategies settings.
- Verified fresh quote/depth/margin/monthly/LIVE gates, master quantity, executable
  credit, durable duplicate-safe PAPER fill sync, PAPER/LIVE ledger separation,
  actual hedge-cost reapproval and monthly lock changes after review.
- Initial focused run: 1 failed, 7 passed; failure exposed the cost-display issue.
  After fixes and additional guards: 18 passed in 0.94s across ticket/service and
  basket tests. Command:
  python -m pytest tests/test_nifty_ticket_service.py tests/test_nifty_basket_execution.py -q -p no:cacheprovider --basetemp=tmp/nifty-ticket-settings-check

Still incomplete: terminal partial/rejected cleanup, broader exit ownership
validation, analytics fixtures and fee/import reconciliation, app routes/separate
Nifty 2.0 tab with explicit review/GO and renewed SELL approval, scheduler lifecycle.
The market-context adapter and service/UI integration still require isolated tests;
the above is not end-to-end app acceptance. No runtime DB/settings were edited.

## 2026-10-21 milestone: separate Nifty 2.0 tab and PAPER execution window

Implemented in existing app; no replacement server:
- app.py adds Nifty 2.0 profile-aware tab/navigation, authenticated GET /nifty-2
  and POST /nifty-2/{preview,review,start,reconcile,confirm-sell,close-shorts,close-hedges}.
- New nifty_options_engine/page.py orchestrates existing ticket, durable executor,
  risk, ledger and analytics services. Only saved server-side reviews authorize
  execution; client prices/account/credentials cannot override the saved record.
- New nifty_options_engine/ui.py renders four sections: market/risk, ticket,
  execution window, monthly analytics. PE/CE/condor; expiry/current master lots;
  default two lots and nearest 300-point cover; mode; explicit checks; credit,
  costs/net max profit/cost-inclusive max loss/portfolio risk/margin; review
  countdown and acknowledgement; per-leg orders/fills; separate short/hedge exits.
- Profile-specific client is bound to saved Kite credentials for current data.
  NIFTY permission checked before market access; execution POST bypasses legacy
  form-to-environment mutation. TEST-mode check retained.
- PAPER uses the existing KiteBrokerAdapter with paper_trading=True; no live
  client is constructed for order submission. LIVE is explicitly preview-only
  at an unoverrideable server boundary pending remaining live integration checks.
- Analytics uses saved strategy fills only, identifies PAPER zero simulated fees,
  displays unknown charges/marks honestly, gross/net/open MTM, completed spreads,
  win/loss statistics, hedge costs, strategy table and daily realised table.
  POP is explicitly unavailable pending a validated model; no invented probability.

Validation:
- New tests/test_nifty_page.py executes saved-review -> countdown -> BUY ->
  reconciliation -> renewed SELL -> reconciliation -> short exit -> hedge exit
  -> CLOSED, checks ledger/P&L, account ownership, explicit ack, LIVE block before
  adapter creation, HTML escaping and real market-context adapter with synthetic
  Kite responses and temporary repositories.
- 22 focused tests passed in 2.45s across test_nifty_page.py,
  test_nifty_ticket_service.py and test_nifty_basket_execution.py:
  python -m pytest tests/test_nifty_page.py tests/test_nifty_ticket_service.py tests/test_nifty_basket_execution.py -q -p no:cacheprovider --basetemp=tmp/nifty-window-final
- app/page/UI syntax verified without app import; git diff --check passed with
  existing line-ending warnings. No full suite or application scheduler startup.
- No live orders placed/modified/cancelled, no runtime settings/DB edits in tests.

Access after restarting the existing app: /nifty-2 (default localhost port 8765),
Nifty 2.0 tab beside Nifty Income. Enable Nifty Income for the selected profile in
Kite Setup and connect current Kite data. Use PAPER; Refresh preview, Save order
review, wait countdown, acknowledge, GO (BUY only), Reconcile, acknowledge SELL,
Reconcile. Explicit exits close shorts before hedge disposal.

Remaining acceptance work (do not describe overall NIFTY 2.0 as complete):
- LIVE entry regime/event/monthly-source validation and profile/session identity
  end-to-end checks; retain hard live-preview block until those are implemented.
- Recovery for terminal partial/rejected orders and robust exit ownership checks.
- Reviewed historical imports/fee attribution, automated profit/time/emergency
  exit lifecycle, full charts/scaling evidence and configurable settings UI.
- Browser visual verification has not been performed. Tests cover rendering and
  isolated controller lifecycle, not full running-server/browser acceptance.

## 2026-10-21 milestone: Nifty Income guarded market execution

Supersedes the prior LIVE-preview-only checkpoint; the default remains LIVE off.
Human requested the execution page be Nifty Income and support market placement.

- Renamed the new execution tab/page Nifty Income. GET /nifty-income and /nifty-2
  open it; old dashboard preserved at /nifty-income/legacy as Nifty Income Legacy.
- Added explicit LIVE permission form using existing NIFTY config persistence.
  No runtime setting was changed by development/tests. Existing Kite Setup
  KITE_CONFIRM_LIVE_ORDER=YES is also mandatory for submissions.
- Replaced rollout-only blocker with server-side LIVE gates. Every real submission
  requires typed PLACE LIVE ORDERS plus acknowledgement. Persisted review,
  configured countdown, verified BUY fills, fresh risk/quotes/margin/monthly
  checks, account ownership and symbol reservation remain mandatory.
- Broker client is bound to saved selected-profile credentials. Account identity
  from Kite profile() is hashed and bound to the review; changed account blocks
  both submission and reconciliation. Existing KiteBrokerAdapter is reused with
  the bound client/account, retaining its monthly pre-order risk check.
- Existing fresh NIFTY no-trade/regime/event, data-quality, confidence sizing,
  allocation/layer and strategy-selection vetoes are retained through
  live_snapshot_gate. Missing results fail closed. Requested lots must obey
  FULL_SIZE/HALF_SIZE allowance, and structure must match existing approval.
  Quotes are age-checked after the potentially lengthy legacy risk refresh.
- LIVE execution action logs contain only action/mode/state/generated execution
  ID, never broker credentials, tokens or personal account details.
- Fixed partial-fill risk pricing: actual filled quantity plus saved LIMIT for
  remaining quantity, rather than assigning partial average to the entire leg.
- Strengthened LIVE exit checks: exact remaining strategy ownership and broker
  quantity, no conflicting orders, and no uncovered shorts before hedge disposal.
  Unresolved ownership/partial rejection remains blocked for manual reconciliation;
  this release does not blindly retry, modify or cancel broker orders.
- UI labels LIVE real orders, provides typed confirmation for entry/SELL/exits,
  and retains PAPER workflow. Orders remain LIMIT, not unpriced MARKET orders.

Validation: 35 focused tests passed across tests/test_nifty_live_execution.py,
 test_nifty_page.py, test_nifty_ticket_service.py, test_nifty_basket_execution.py.
New LIVE-flow tests exclusively use an in-memory exchange: accepted/partial
hedges blocked, confirmed fills -> SELL, short-first exit -> hedge exit, renewed
regime/monthly/permission checks, TEST blocking, account changes, missing hedge,
confidence sizing and structure vetoes. No real broker APIs/orders in testing.
Syntax checks and git whitespace checks performed without importing app.py.

Use after restarting app: Nifty Income -> connect selected profile in Kite Setup
-> explicit live acknowledgement -> enable LIVE permission in page -> select
LIVE -> refresh preview -> resolve every block -> save review -> wait countdown
-> acknowledge/type confirmation -> GO (BUY only) -> reconcile actual fills
-> renew acknowledgement/type confirmation -> submit covered SELL -> reconcile.
An order receipt means pending, not filled. Existing NIFTY vetoes may block a
chosen trade; no manual override was introduced.

Outstanding broader NIFTY 2.0 work: reviewed historical imports/fee attribution,
partial/rejected recovery UI, automatic exits/profit capture, full charts/scaling
and running-browser visual acceptance. No actual market execution was tested.

## 2026-10-21 execution recovery verification and guidance

Resumed existing RECOVERY_READY implementation without rebuilding it. Git showed
only runtime settings/database edits at start; preserved these and existing code.
- Verified terminal cancelled/rejected entries can close only their actual fills.
  Partial short cleanup buys back filled short quantity first, then closes hedges.
  Rejected shorts and cancelled partial BUYs allow owned orphan-hedge cleanup.
  Pending partial orders remain blocked; no order cancellation/retry is performed.
- Added explicit state-specific next-step guidance to execution cards, including
  pending/partial/uncertain orders, recovery, staged exits and no-fill closure.
- Repaired corrupted Unicode currency/separator text in the renderer and removed
  stale LIVE preview-only dropdown wording; guarded LIVE behavior is unchanged.
- Added four exchange-stub recovery tests and UI guidance/currency coverage.
  29 focused tests passed in 5.82s:
  python -m pytest tests/test_nifty_live_execution.py tests/test_nifty_basket_execution.py tests/test_nifty_page.py -q -p no:cacheprovider --basetemp=tmp/nifty-recovery-guidance-check
- No app.py import, live broker requests, production-data edits or full test suite.

Remaining: exit-order rejection/partial recovery, historical imports and actual
fee attribution, automated exit/profit capture, full charts/scaling and browser
visual acceptance. Overall NIFTY 2.0 acceptance is still incomplete.

## 2026-10-21 milestone: explicit failed-exit recovery

- Shared basket executor now totals all exit fills per owned entry symbol rather
  than requiring every historical attempt to be COMPLETE. Over-closing blocks
  reconciliation; pending/uncertain exits block both replacement and disposal.
- Terminal failed short exits expose EXIT_RECOVERY_READY. A newly acknowledged
  action revalidates broker/ledger quantities and creates a new uniquely tagged
  order only for the remaining quantity. Prior failed orders/fills are retained.
- Failed hedge exits can be explicitly recovered only after all short quantities
  are verified closed. Every unsent close intent refreshes its executable price.
- approve_exit uses residual owned quantities, retaining account identity,
  market-hours, fresh quote, ownership and conflicting-order checks.
- Execution window exposes the recovery action and explains remaining-quantity
  closure. No automatic retry, modification or cancellation was introduced.

Validation: 32 focused tests passed in 6.38s across test_nifty_live_execution.py,
test_nifty_page.py and test_nifty_basket_execution.py, using temporary SQLite and
in-memory broker stubs. New cases cover cancelled partial short exit (65 remaining
of 130), rejected hedge exit, unique tags, retained historical attempts, duplicate
click prevention, pending partial exit blocking and staged completion to CLOSED.
Command: python -m pytest tests/test_nifty_live_execution.py tests/test_nifty_page.py tests/test_nifty_basket_execution.py -q -p no:cacheprovider --basetemp=tmp/nifty-exit-recovery-final
No live broker API/order access, app.py import, runtime-data edits or full suite.

Remaining broader acceptance: reviewed historical import/fee reconciliation,
automatic profit/time/emergency exits, charts/scaling and browser visual checks.
Uncertain orders still require reconciliation; this workflow never guesses an
unknown submission outcome. Continue the next incomplete phase, not a rebuild.

## 2026-10-21 focused request: EXECUTE popup and daily mode preference

- New protected trade now has EXECUTE. It submits the current selection for the
  existing server review, then opens a native dialog containing that exact saved
  execution's controls. Opening it never places an order. Existing countdown,
  acknowledgements, typed LIVE confirmation, BUY-first/fill verification and
  renewed SELL/exit checks are unchanged. Blocked review shows reasons in dialog.
- Saved executions also have OPEN NIFTY ORDER TICKET. Dialog moves the existing
  form instead of cloning it, preserves one set of order controls, supports Close
  and Escape, and reopens after execution actions. Includes saved credit, profit,
  max loss, costs, margin, projected portfolio loss and detailed review checks.
- Added preferences.py and Save mode for today. Explicitly saves PAPER/LIVE per
  profile in existing app settings with an IST date. Refresh/navigation/restart
  within that date restores the preference; a new IST date defaults to PAPER.
  Saving mode does not grant LIVE permission or waive acknowledgements/risk gates.
- Only two focused tests run (0.41s): dialog/control rendering and preference
  profile isolation/IST-midnight expiry/invalid-mode handling. Changed handler
  and UI syntax checked without importing app.py. No full test suite, application
  startup, live broker call or runtime settings/database edits during development.
  Command: python -m pytest tests/test_nifty_ticket_popup.py -q -p no:cacheprovider --basetemp=tmp/nifty-popup-mode-final
- Browser visual verification not performed. Broader prior acceptance work remains.

## 2026-10-21 loading-error diagnosis
User reported generic Nifty 2.0 data-verification failure with blank profile.
No underlying exception was retained in available logs, so cause remains unknown.
Added safe stage/exception-class/source-location diagnostics (never exception
message, credentials or broker response) and retained profile name on error page.
Token/network/database failures provide specific recovery guidance. One focused
redaction/render test passed in 0.24s; changed handler syntax checked in isolation.
User must restart their app and refresh to expose the diagnostic for the actual
failure. Do not claim the underlying data-loading issue is fixed yet. No live API
calls or runtime-data edits were used to diagnose it.

## 2026-10-21 fix: preferences.py timezone ValueError
User diagnostic identified the exact loading blocker: global app_now() returns a
naive datetime, while daily-mode preference requires timezone-aware time.
Fixed all five clock call sites in send_nifty_v2 to datetime.now(INDIA_TIME_ZONE),
covering mode restore/save, market context, refreshed quote checks and mode label.
Global app_now and unrelated workflows are unchanged. Strict preference validation
is retained, rather than guessing timezone from a naive host clock.
Three focused popup/preference/handler-clock checks passed in 0.54s; handler parsed
in isolation without app import. No live order, broker call or runtime-data edit.
User must restart running app to load this code. This fixes the reported traceback;
other account/data/risk prerequisites still apply to LIVE placement.

## 2026-10-21 focused layout and ticket-detail request
- PE SELL/protective BUY share one desktop row; CE SELL/BUY share a second row.
  Responsive layout stacks on small screens. All four selected contracts show
  Kite LTP, today's absolute/percentage change versus previous close and quote
  timestamp. Missing values stay UNKNOWN. Contract selection refreshes preview;
  manual Refresh obtains a new snapshot. No continuous streaming is claimed.
- EXECUTE retains existing validated review -> popup flow. Popup now includes
  legacy-style expiry, spot, lots/quantity, credit/net gain, margin, estimated
  return on margin, costs/max loss/portfolio loss, PE/CE paired leg summaries
  with executable prices/OI/volume, risk checks, acknowledgement and countdown.
- Refresh ticket details creates a newly validated review/countdown; no order is
  sent by opening or refreshing. BUY fills still gate separately confirmed SELL.
  No naked override or invented POP was copied from the legacy UI.
- Four focused popup/preference/detail tests passed in 0.50s; UI syntax passed.
  No full suite, app import, live broker calls or runtime-data edits. Visual
  browser verification not performed. Existing broader acceptance work remains.

## 2026-10-21 analytics accounting milestone

Inspected request/checkpoint and preserved all current changes/runtime files.
- Added five pure actual-fill analytics tests; no broker/database/app import.
- Fixed partial exits being labelled OPEN_SPREAD with misleading whole-spread
  capture percentage. They now show PARTIALLY_CLOSED and no capture percentage.
- Flat cleanup after incomplete/rejected entry now shows CLOSED_INCOMPLETE_ENTRY,
  with close date, rather than remaining permanently classified as an open partial
  spread. Cleanup realised P&L/fees remain included in monthly cash results, but
  incomplete entries do not inflate completed-spread win rates/scaling samples.
- Worst loss is now unknown when there are no losing completed spreads, instead
  of displaying the smallest positive winner as a loss.
- Verified hedge losses/costs and fees are included, missing charges cannot create
  verified winners, open hedges are not completed spreads, and mixed win/loss
  expectancy/drawdown use complete strategy results.
- Five focused tests passed in 0.23s:
  python -m pytest tests/test_nifty_analytics.py -q -p no:cacheprovider --basetemp=tmp/nifty-analytics-focused

Remaining: historical import/actual fees reconciliation, automated exit/profit
capture integration, full charts/scaling evidence and browser visual acceptance.
Overall NIFTY 2.0 remains incomplete; continuation automation is still needed.

## 2026-10-21 screenshot-aligned execution popup
- Restyled popup to supplied legacy screenshot: centered title, discipline banner,
  Risk heading, cap/new loss/total/remaining/status cards, prominent FAIL reasons,
  PE/CE selection indicators, mandatory BUY hedge and coverage section, teal
  panels and sticky Cancel / Refresh details / Review & Start 10s / GO footer.
- Footer operates original forms rather than duplicating order submission paths.
  Review starts an explicit client countdown, also waits for existing configured
  countdown, and GO still requires server acknowledgement/risk approval. Closing
  dialog clears its timer. Post-entry reconcile/SELL/exit controls remain available.
- Immutable saved selection indicators remain read-only: change contracts on page
  and create a fresh review. No unverified hedge reuse or naked override copied.
- Blocked previews render the same risk header; UNKNOWN/UNCAPPED remains explicit.
- Five focused popup tests passed in 0.47s; syntax checked. No full suite, browser
  visual verification, live broker calls or runtime data edits performed.

## 2026-10-21 lot-selection milestone (latest human update)
- Existing selector now offers 1/2/3/4, default 2; default maximum is 4.
  Explicit saved lower maximum settings remain respected, not silently overwritten.
- Uses existing master lot sizes, selected leg quantities, canonical payoff risk,
  broker margin refresh and immutable ticket selection. Popup labels each leg's lots.
- Added risk-only get_max_safe_lots in existing risk_validator; no duplicate payoff
  calculator. Preview shows projected loss/budget per size, recommendation and cap
  shortfall. Does not increase selected size; all execution guards still apply.
- Parent lot change refreshes preview and closes old unsubmitted different-lot
  reviews with version checks. New review resets countdown. Active orders untouched.
- Eight focused synthetic/PAPER tests passed (0.66s), covering 1-4 lots with changed
  master size, condor width, cap failure, recommendation, stale review invalidation,
  countdown and existing hedge-fill reconciliation. No full suite/live calls/app
  import/runtime edits. Changed modules compile via focused checks/imports.
- Broader attached simplification prompt remains pending: global IST audit,
  quote snapshot lifecycle, liquid alternatives/depth, compact four-row ticket,
  day-change colors, BUY-only opportunity mode and shared cap inclusion, consolidated
  margin/session checks. Original remaining analytics/import/exit work also pending.
- Previous TRADE available-margin human request still pending. Do not bypass funds.
- Full acceptance NOT complete; continuation automation remains needed.

## 2026-10-21 day-change display milestone
- Continued latest attached request without rebuilding lot selection. Added shared
  get_day_change_color / day_change_badge in existing UI module: smooth requested
  red-to-green scale clamped -80..+100, contrasting black/white text, signed values.
- Parent contract quotes and saved popup leg details use the same badge. Tickets
  preserve reviewed LTP/previous-close fields; missing historical fields show N/A.
  Missing/zero previous close is never presented as 0% change. No P&L substitution.
- Five pure focused tests passed in 0.48s; changed Python sources compile. No full
  suite, app import, runtime writes or broker calls; visual browser check pending.
- This milestone covers NIFTY parent and ticket only. Legacy scanner adoption,
  compact four-row popup, timezone/freshness, liquid alternatives, BUY opportunity,
  margin consolidation and earlier analytics/exit/import acceptance remain pending.

## 2026-10-21 position management request — first implementation milestone
- Latest request saved in docs/nifty-position-management-request.txt. Scheduled
  continuation remains PAUSED at user's request; do not restart it automatically.
- Added pure reconcile_nifty_hedge_allocations: persisted fill allocation priority,
  same-account/product/expiry/type/strike matching, quantity consumption once.
  Unlinked matches are suggested/reserved only, not execution/risk authorization.
  195 short / 130 long displays partial coverage, 65 missing, zero free long.
- NIFTY 2.0 has one active-position table with summary, quote day colors, broker
  P&L, quantities, hedge status, responsive core columns and Manage per row.
  Shared order-ticket dialog displays selected position. Linked durable executions
  reuse their existing fill reconciliation and short-first close controls.
- Legacy candidate refresh now checks persisted and suggested hedge reservations,
  fresh pending orders, free long/missing short quantities. Same expiry required
  for sell-against. SELL defaults to BID. Existing max-risk server guard retained.
- Corrected legacy cash-flow-as-profit error: opening cash flows are separate and
  do not produce projected realised P&L; spread credit includes existing hedge cost.
  Removed client-side cap override. No new placement engine or broker paths added.
- Eight focused tests passed in 0.43s; module and full app source compilation passed
  without importing app or running scheduler. No real broker calls/runtime edits.
- NOT COMPLETE: durable user confirmation/import of unlinked hedge allocations;
  contract close/repair/sell-against/roll/profit-order selector and review/GO for
  unlinked broker positions; exact combined repair risk and close P&L previews;
  full grouped strategy analytics and browser verification. Unlinked rows show
  explicit unavailable submission rather than enabling unsafe execution.
- Original broader NIFTY acceptance and earlier TRADE margin work remain pending.

## 2026-10-21 contract borders and close P&L preview
- New protected trade uses contract-specific day CMP versus previous close:
  SELL PE/CE up green/down red; BUY PE/CE up red/down green; unchanged/missing
  previous close neutral. Existing signed day-change badges remain intact.
- Continued unfinished management analytics: shared position_close_preview in
  analytics.py separates closing proceeds/debit from gross estimated closing P&L.
  Long SELL uses bid minus entry cost; short BUY uses entry cost minus ask.
  Estimates cover only free long quantity, retain reserved hedges, flag pending
  orders, require fresh <=120s quote and sufficient quoted depth. No LTP fallback.
- Manage popup shows the preview, its quantity and blockers. It is not a new order
  submission path; existing linked execution controls retain final validation.
- Six focused tests passed in 0.40s; changed sources compiled. No full tests,
  broker calls, app import or runtime data changes. Browser verification pending.
- Remaining management work: persisted confirmation/import, unlinked close/repair/
  roll/sell-against/profit-order workflow and final GO, combined repair-risk preview,
  full grouped analytics. Prior broader acceptance remains incomplete.
- Scheduled tasks remain paused as requested.

## 2026-10-21 execution simplification / quote-time milestone
- Shared app_time.py parses naive Kite exchange timestamps as IST, converts aware
  UTC correctly, uses packet timestamp rather than last-trade time. Adopted by
  NIFTY ticket, service session/exit freshness, and quote display. Full application
  scheduler/storage/time migration is NOT complete; do not globally change naive
  app_now without auditing its consumers.
- Preview/review omits execution-only margin/session blocks; fresh GO approval
  still enforces them. Review expires after 120s at start. Raw unknown-risk code
  replaced with actionable ownership/repair message; unknown exposure stays blocked.
- Explicit manual-ticket relaxation only for four user-named legacy diagnostics:
  quality GOOD, confidence sizing, hedge integrity diagnostic, structure mismatch.
  They are advisory only when all reported reasons are in this allowlist. Actual
  quote/ownership/cap/monthly/event checks remain. Missing/event gate fails closed.
- Nearby listed pairs searched original/100 increments then 50 increments to 500;
  same expiry/default hedge width, one batched quote request, fresh bid/ask and
  sufficient top-level depth. Up to three explicit buttons update both legs and
  refresh full risk; never silently move a strike. Deeper-book execution pending.
- Four-row ticket shows selected PE/CE BUY/SELL, parent lots/quantity, contract,
  LTP/day color, bid/ask; inactive side has zero order quantity. Order payloads
  still contain only selected sides. Existing red/green scale retained.
- Six final focused tests passed (0.59s), plus earlier six quote/PAPER tests (0.63s).
  Compile passed; no full suite, broker calls, app import, runtime edits or live orders.
- Still pending: standalone BUY opportunity order workflow for <=-30% day change,
  full global IST migration, margin API consolidation/collateral semantics,
  deeper-book execution and browser acceptance; prior management backlog remains.
- Automations stay paused. No claim that all acceptance criteria are complete.

## 2026-10-21 100-point contract grid
- Latest user rule supersedes 50-point liquidity fallback: all four new-entry
  selectors and nearby alternatives now use listed 100-point strikes only.
- Existing off-grid PE selections move downward and CE upward on preview refresh;
  defaults and hedges also choose a listed strike at/beyond target, never nearer
  ATM. Example 22050PE -> 22000PE. Missing listed replacement stays unavailable.
- Server ticket validation rejects off-grid review/GO instead of silently changing
  a reviewed order. Existing position/exit symbols remain unchanged.
- Six focused grid/search tests passed in 0.50s; source compilation passed.
  No full suite, broker calls, live orders or runtime changes. Other backlog unchanged.

## 2026-10-21 PAPER freshness and closer-liquid choice
- Explicit PAPER-only exception: missing/stale quote timestamp is a warning, not
  an entry block. Positive bid/ask, depth, risk cap and other guards remain. LIVE
  retains freshness even during trading hours/localhost testing. Simulation warning
  says old prices are not current executable market evidence.
- Added nearer-to-CMP liquid pair discovery (100 grid, same expiry/width, max500,
  still OTM, fresh executable quotes). Explicit preview forms appear on main screen
  and blocked execution popup; no automatic strike changes or order submission.
- P&L/position review remains available with entry risk blocked; UI explains scope.
  Unknown/unhedged existing exposure still blocks new shorts, not P&L display.
- Three focused tests passed in 0.39s; changed sources compile. Existing stale-quote
  regression now explicitly tests LIVE mode. No broker calls or runtime edits.
- Other outstanding work unchanged. Automations remain paused.

## 2026-10-21 remove blanket liquidity veto
- User explicitly requested removal of per-contract best-level/spread rejection.
  Ticket now reports depth/spread as advisory rather than rejecting on those alone.
- Consume visible ask/bid levels to derive conservative worst-level LIMIT for the
  selected quantity. Credit, risk and broker margin payloads use that limit.
- Thin depth displays requested/available/shortfall and warns orders may rest or
  partially fill; it never fabricates fills. Missing/crossed bid/ask still blocks.
  LIVE freshness, portfolio cap and confirmed BUY-before-SELL guards unchanged.
- Five focused depth/price/risk/PAPER fill tests passed (0.51s). No live broker
  calls, full suite, app import or runtime changes. Other backlog unchanged.

## 2026-10-21 shared app appearance
- NIFTY page adopts Income Desk branding, gradient header, profile pill, blessing,
  quote, light teal background, panel/button styling and scrollable rounded tabs.
- Navigation uses existing PROFILE_TAB_OPTIONS and profile visibility/feature flags,
  with verified route mappings and active Nifty Income indicator. Responsive header
  and keyboard focus styling included; order-ticket header remains scoped separately.
- UI render/escaping/routes smoke check and changed UI/handler compilation passed.
  No full tests, broker calls or runtime data changes. Browser visual check pending.

## 2026-10-21 PAPER Execute JSON serialization fix
- Four-row display ticket retained raw Kite quote objects containing datetime
  timestamp/last_trade_time; durable review json.dumps raised encoder.py TypeError.
- Replaced raw quotes with a display-only snapshot: numeric LTP/previous close and
  ISO-aware IST timestamp. Unknown/missing timestamp stays null; no blanket str()
  serialization and no mutation of source quotes or execution/pricing checks.
- Two focused tests passed (0.44s) using SDK-like datetime objects, extra unsupported
  raw fields and temporary databases; persisted PAPER review and day-change display
  verified. No broker calls, runtime writes, app import or full test suite.

## 2026-10-21 market overview layout
- Moved Active Positions immediately below Market & risk; no duplicate table.
- Added signed NIFTY day points/% versus prior close with unknown fallback.
- MMI uses Home's /market-mmi endpoint and exact signal thresholds, actual zone
  and value; no hardcoded 46.39. Failures show Unavailable.
- Source compile and focused render assertions passed using isolated workspace
  temp DB; initial OS temp path was inaccessible in sandbox. No runtime DB edits,
  broker calls or full suite. Browser visual check pending.

## 2026-10-21 compact top overview
- Market/risk and active-position summaries now use eight desktop columns, four
  tablet columns and two mobile columns, eliminating orphan MMI/expiry rows.
- Reduced title, section, card and refresh-metadata spacing; retained every metric,
  existing theme and execution behavior. Scoped styles avoid ticket card changes.
- UI compilation/render smoke check passed. No full suite or broker calls.

## 2026-10-21 actual broker positions independent of entry mode
- Active Positions now displays actual Kite net NIFTY positions/quotes/orders and
  LIVE ownership/risk even when new-entry mode is PAPER. PAPER execution context
  remains separate and simulated; label makes real broker positions explicit.
- Manage retains shared details modal and links eligible hedge/long-roll actions
  to existing legacy review popup via symbol/action deep link (opens only, no order).
  Close uses /positions; existing legacy close action was unimplemented. Linked
  NIFTY durable executions retain direct guarded spread-close controls.
- Three isolated mock/temp-DB tests passed in 1.00s, changed modules compile.
- Limitations: unlinked closes and legacy roll/hedge review navigate to existing
  screens; fully inline unlinked management and short-roll remain unfinished.
  Automations remain paused; no live broker calls or runtime data changes.

## 2026-10-21 reviewed LTP LIMIT execution
- User-requested order policy: selected BUY/SELL payloads use reviewed positive LTP
  rounded to current master tick size. Missing LTP/tick blocks; no fallback price.
- Ticket shows exact order LIMIT. Risk still conservatively uses depth and worse
  reviewed LIMIT; optimistic LTP does not inflate executable credit.
- Fresh approval permits resting LTP limits (removed requirement that every limit
  cross current book), retaining identity/quantity/risk/quote/account checks.
  GO uses existing Kite adapter, BUY-only first, fill verification then separately
  approved SELL. No automatic reprice, no new order API path or duplicate bypass.
- Four focused tests passed (0.83s), mocked PAPER callbacks and temporary DB;
  compilation passed. LIVE remains explicitly enabled/acknowledged by user, never
  tested with real orders. LTP LIMITs can remain unfilled; reconciliation required.

## 2026-10-21 user-authorized broker margin authority
- NIFTY ticket margin/funds comparison is advisory, including fresh GO/SELL approval.
  Missing/insufficient estimate no longer triggers Fresh checks blocked entry.
  Funds/basket-margin API failures yield unknown estimates rather than load failure.
- Scope limited to NIFTY ticket/service; canonical risk cap, hedge fill verification,
  account, freshness and monthly controls unchanged. Broker can reject any leg;
  existing durable rejection/reconciliation path remains, no automatic retry.
- Four focused temporary-DB/mocked tests passed (0.72s), including fresh approvals
  with insufficient/unknown funds and BUY-only duplicate protection. Source compiles.
  No live orders, app import, runtime edits or full suite.

## 2026-10-22 Position close pricing configuration
- Added BUY-below and SELL-above inputs and Save in Scheduled Default Close Orders.
  BUY uses existing saved discount; SELL has separate position_close_sell_markup_percent
  with legacy discount fallback until explicitly saved. Values validated 0 <= pct <100.
- Daily job now includes long closes only when STOP OPTION SELL is off; shared fresh
  repricer uses SELL markup above max(LTP,entry) and BUY discount on its existing
  reference. Intraday missing-close builder uses separate SELL markup too. Existing
  hard-stop BUY discount/DTE/emergency controls remain. Zero BUY discount now honored.
- Three focused AST-extracted helper/settings checks passed, no app import/runtime
  changes/broker calls. New UI/function compilation passed; no full suite.


### 2026-10-22 — Completed Orders row P&L
- Completed Orders Current P&L now uses each order filled quantity with displayed position average and LTP, signed by the current position (long LTP-minus-average; short average-minus-LTP, including closing BUY orders). Never copies aggregate contract P&L.
- Cancelled/rejected rows display zero in both P&L columns, without changing booked accounting records. Unknown position basis remains N/A. Open orders unchanged.
- Validation: 3 isolated helper tests passed; renderer compiled. No app import, runtime mutation, or broker calls.


### 2026-10-22 — Profile tab selection fixes
- Removed server/client Nifty feature-flag auto-selection that resurrected explicitly hidden tabs. Separate feature enablement remains required for Nifty navigation and execution.
- Explicit empty selections retain only Home/Kite Setup; missing legacy configuration retains defaults. Required checkboxes are locked in the browser and restored server-side. Positions research uses its parent Position visibility.
- Validation: 3 isolated profile visibility tests passed; app source compiled without importing it. No runtime settings changed or broker calls made.


### 2026-10-22 — NIFTY CMP close percentages
- Added saved NIFTY BUY-below-CMP and SELL-above-CMP controls to the existing close-pricing form. Both scheduled default pricing and intraday missing-close pricing use one shared helper, exact NIFTY index symbols only. Defaults inherit current general percentages until saved.
- Normal closes use fresh LTP/CMP with directional tick rounding. Existing intraday emergency pricing, probability gates and STOP OPTION SELL remain in force. Saving does not modify existing orders or enable jobs.
- Validation: 6 focused isolated tests passed and app source compiled without import. No broker API calls or runtime data edits.


### 2026-10-22 — Protected PE/CE pair optimizer milestone
- Added nifty_options_engine/optimizer.py: five 100-point short candidates per side, listed same-expiry 300-point hedges with explicit wider fallback, batched quote-key collection, OTM/freshness/depth screening, transparent liquidity/credit-efficiency/OTM score, and up to 25 independently risk-validated condors. All risk/cost/payoff metrics reuse build_ticket; no new execution engine.
- service.py includes candidate symbols in existing batched quotes. page.py integrates initial/default automatic selection, explicit Refresh Preview and Auto Select Best, manual preservation, and review invalidation on contract/structure/lot changes or explicit refresh. Active/submitted executions are not cleared.
- ui.py adds two compact scrollable comparison tables with credit, cost-adjusted max profit/loss, reward/risk, day-color quotes, selection/recommendation, rejection reasons and expandable depth. Missing executable quotes show N/A. Existing four-leg ticket, LIVE acknowledgement, countdown, and hedge-first execution retained.
- Focused validation: 9 checks passed (optimizer + existing simulated durable hedge/fill test); after scoring/UI detail refinement, all 8 optimizer tests passed again. Four changed modules compile. Tests use synthetic data and temporary DBs; no broker calls. Existing unrelated app.py trailing whitespace reported by git diff --check, not expanded into cleanup.
- Known limits: optional Greeks, directional regime, expected-move and event score inputs are not yet connected; explicitly flagged and receive zero (score currently max 70/100). Existing aggregate conservative execution cost estimate is reused, not a fabricated brokerage/statutory/slippage breakdown. Broker margin remains the previously authorized advisory policy and final broker acceptance; per-candidate broker margin requests are not made. Browser visual QA remains outstanding. No LIVE tests or orders.


### 2026-10-22 — Scheduler schedule-save isolation
- Associated schedule time/interval inputs and Save Run Times with a dedicated sibling form, avoiding unrelated Kite Setup validation. Server-side all-fields validation remains intact. Dynamic schedule labels reflect saved values rather than hardcoded defaults.
- Retained existing next-day IST activation, daily-job once-per-day behavior, and intraday interval limits (1–120 minutes). Saving does not start jobs or place orders.
- Three isolated tests passed: persisted fields, runtime interval slot, invalid input all-before-write validation and dedicated form wiring. Renderer compiled. No app import or broker calls; runtime settings untouched.


### 2026-10-23 — TRADE mobile layout
- Added scoped <=760px styles for wrapping scan header/actions, stacked filters, two-column view tabs, touch-sized controls, constrained scrollable tables, responsive expiry/suggestion controls and viewport-bounded execution modals. Desktop rules and execution behavior unchanged.
- Validation: Python source compiled without importing app or running jobs. No full suite or broker calls. Actual mobile browser visual verification remains outstanding.


### 2026-10-24 — Execution enhancement, first milestone
Request source: attachment 2c4844d3-00f4-4c13-800b-4864e04b6c27/Pasted text.txt.
- Added execution_presentation.py with reusable four responsive discipline cards, rendered by TRADE execution and NIFTY execution UI. Soft amber/blue/teal/violet, 2x2 desktop / one column mobile.
- TRADE local margin estimate mismatch/unavailability is WARNING only when preferred_hedge has passed existing structural/risk validation (or existing PAPER exception). Unprotected LIVE remains BLOCK. Missing/nonpositive estimates no longer falsely PASS. Basket estimate API failure no longer prevents hedge structural evaluation. No broker submission exception handling, risk cap, permissions or scheduler behavior changed.
- Validation: tests/test_execution_presentation.py plus tests/test_trade_spread_review.py: 9 passed in 21.94s. Three presentation modules compiled. No app import, runtime settings changes or live orders.
- Inspection: TRADE durable entry repository already creates record before BUY acknowledgment and stores actual hedge/short average fills during reconciliation. TRADE monitor lacks paired exit state; NIFTY has durable basket exit stages and allocation/pending-order checks. TRADE protected builder still defaults BUY ask / SELL bid despite manual ticket LTP default.
- Remaining required work: unify protected LTP LIMIT defaults with conservative risk/slippage and offsets; fill-based live pair analytics on both monitors; TRADE durable close lifecycle/recovery; explicit close preview/confirmation and 50% profit target; shared scheduler/manual close reservation; safe conflict cancel/reconcile; end-to-end mocked closure/rejection/partial/idempotency tests. Do not claim full acceptance complete. Avoid retrofitting existing legacy records without careful CAS migration tests.


### 2026-10-24 — Execution continuation and architecture phases 1–3
- Added execution_pair_analytics.py for actual-fill gross/estimated-net open marks, realised gross P&L, remaining quantities and return on margin, using fresh depth; wired both execution monitors. Unavailable marks remain unavailable.
- Added trade_pair_exit.py adapting reconciled terminal TRADE entry records to existing basket exits (kind TRADE_PAIR, original ID retained). Explicit preview/confirmation, 120-second HTTP review, adverse-price rejection, BUY-short-first and separate hedge disposal. Pending/uncertain orders block and direct explicit cancellation in Modify/Cancel rather than automatic cancellation. Mocked PAPER full-close/duplicate test passed.
- Added protected ownership guard to shared position close submission; scheduler does not independently close execution-owned contracts. TRADE spread builder now opts into tick-rounded option LTP payloads with conservative bid/ask payoff risk; missing LTP/tick skips candidate. Revalidation local margin hard veto removed consistently.
- Architecture: AST inventory + JSON dependency/call index, CSV inventory, concise module map; opt-in queued/rotating usage tracker, offline reports, usage documentation; pure completed_order_current_pnl extracted with compatible facade. Important HTTP/scheduler/execution/NIFTY/Kite boundaries instrumented. No app import or broker calls in tooling. No observed production logs or archived code.
- Validation: 8 focused tests passed (usage tooling/failure isolation, extracted P&L helper, pair exit, discipline/margin), changed modules compile. Tests only temporary DBs and mock brokers.
- Remaining execution acceptance gaps: comprehensive LIVE-shaped partial/rejected-close/competing scheduler tests; actual persisted broker rejection reason exposure; configurable protected-entry offset UI; NIFTY profit-target/exit-preview parity; automatic conflict cancellation intentionally not enabled (requires separately reviewed cancellation scope); browser QA. These changes are not deployed and full execution acceptance is not claimed.
- Phase 4 awaits production usage export over adequate cycles; phase 5 requires explicit reviewed archival approval. Further app.py extraction remains incremental.


### 2026-10-24 — Durable pair registration and reliable live marks
- Reused existing pre-submit pair record/idempotency/account reservation; no new ledger or table. Added created_at and durable hedge_trades/short_trades snapshots with actual weighted fill averages. Completed verified entry fills survive broker day-history expiry; partial fills cannot decrease. Exact duplicate trade IDs deduplicated, conflicting identities fail reconciliation. PAPER remains explicitly simulated and mode checked.
- Shared analytics now validates remaining quantities, exit ownership/direction/product, duplicate closing order IDs and prices. Realised gross P&L is separate from fresh depth-based open P&L. Added original filled credit, gross profit-captured %, missing-data UNKNOWN, no invented cost default, finite valid margin requirement. Stale marks never become zero; both existing monitors use the same function.
- TRADE monitor adds Refresh P&L (quotes only), View Pair Details, Broker Reconciliation, pair ID/expiry/lots/mode. No order/strategy changes; existing NIFTY ledger retained.
- Focused tests cover entry/partial/rejected/cancelled, duplicate IDs/conflicts, restart, stale/unknown prices/costs/margin, incorrect allocations, partial-exit realised/unrealised amounts, account/mode isolation and concurrent confirmation. No live broker calls or runtime data edits.
- Limitations: older completed records without stored trade snapshots require one successful broker reconciliation to populate them; if historical broker fills are no longer available they remain unresolved. Net metrics intentionally UNKNOWN when no cost estimate is stored. Return uses recorded positive margin, not a fresh portfolio allocation. Position reconciliation remains the existing separate action; Refresh P&L intentionally does not import historical fills.


### 2026-10-24 — Safe CLOSE PAIR continuation
- Added shared durable 120-second exit consent for TRADE and NIFTY, tied to stage, remaining quantities and non-worsening prices. Explicit acknowledgement remains mandatory; reconciled quantities are checked again before submission claims. Target defaults to 50%, with 40/50/60/70 suggestions and custom 0–100; advisory only.
- Shared fresh full-quantity depth pricing rounds BUY upward / SELL downward to actual instrument-master tick. Missing depth/tick blocks the target stage. Short buyback no longer depends on a quote for the hedge. Hedge exits are created only after verified short closure; partial/uncertain shorts retain all hedges.
- Existing basket repository/CAS/idempotency and tagged-order reconciliation reused. closed_at persisted only after verified closure. Ownership query now spans all saved executions rather than monitor history limits, so the position scheduler cannot overlook older owned pairs.
- Both monitors provide exit-price review dialogs and Closed History grouping. Shared analytics shows estimated total net/capture and actual realised net only when complete confirmed charge coverage exists. NIFTY continues idempotent fill sync into its existing strategy/monthly ledger; no duplicate monthly snapshot writes added.
- Validation: 45 focused tests passed across review, pair close/P&L, basket, LIVE-shaped mock, PAPER controller and presentation tests. Two subsequent conflict/double-click cases were added; the 25-test LIVE-shaped file passed including these. Nine changed Python modules compiled from source; app.py never imported. No live broker calls, runtime database edits or production settings changes.
- Remaining acceptance gaps: manual price entry/repricing UI; complete remaining-risk/lots and expected-net detail inside confirmation dialog; automatic reviewed conflict cancellation (currently explicit Modify/Cancel required); scheduler integration currently excludes owned symbols rather than submitting scheduled pair closes through this service; TRADE-specific monthly fill-ledger integration remains separate from existing broker monthly snapshot. Browser visual verification and true cross-process scheduler race testing not performed. Two-stage explicit confirmation retained, no automatic hedge disposal. Do not claim full acceptance/deployment.

## Expiry positions milestone — 4 December 2026
Added All expiries / listed expiry selector to NIFTY2 active positions. Filters
position rows and hedge matches together; summary recomputes broker position P&L
(UNKNOWN if missing), counts and signed-side quantities. Existing top metrics
remain explicitly account-wide. Expiry POP/max risk marked UNKNOWN pending a
verified combined-payoff model. Horizontal table wrapper improves narrow screens.
Changed ui.py and added expiry_positions.py.16 isolated management/basket-close
UI tests passed and JS syntax checked. Additional legacy positions-panel tests
failed (3) and imported app/rendered credential fields; excluded from further
runs. Do not rerun that group against runtime settings. No broker order tools used.
Remaining: verified expiry payoff/POP, explicit pair/all-positions selection,
durable ownership validation for legacy/suggested matches, countdown review and
short-first group close integration. No new bulk-close submission path enabled.
Git status unavailable due repository path resolution. Preserve existing runtime.

## Expiry close selection milestone — 4 December 2026
Added row checkboxes, Select all visible / PE / CE and Close positions. Exact
full-quantity match to one registered NIFTY2 execution opens existing exit ticket.
No inferred ownership from suggested matches; mixed allocations, subset of an
iron condor or multiple baskets remain blocked explicitly. Existing review exit
and whole-basket coordinator retained. Added10-second dialog countdown and
server minimum review-age guard before initial close. Existing fresh executable
LIMITs remain, not unconditional LTP/MARKET. Reconcile then Continue is still
required for hedge stage; no auto monitoring added.16 isolated tests passed and
filter JS syntax checked. No live orders. Outstanding: legacy allocation/approval,
multi-basket coordinator, one-popup automatic polling and combined close preview.

## Manual broker-position close — 4 December 2026
Implemented explicit manual quantity acknowledgement for selected existing broker
positions, including excess long quantities. New manual_position_close.py uses
additive nifty_manual_closes records and existing shared close_intents executor.
No fabricated entry fills or legacy strategy registration. Same-origin JSON route
binds selected profile + verified broker user identity. Review obtains current
positions and executable tick-rounded LIMITs; submit requires explicit boolean
consent and10..120 second server review age. All shorts BUY first, then only after
complete broker trades AND zero remaining short positions submit long SELLs.
Unselected same-expiry shorts/pending sells block hedge disposal. Exact quantity
and side verified before shared submission; lots use instrument master. Persist
SUBMITTING before broker calls; ambiguity/rejection stops recovery without retry.
Polling every10 seconds advances authorized close; Resume close status supported.
Partial short fills retain all hedges. Broker IDs/status/fill quantities displayed.
Uses executable depth rather than assuming LTP executable. Price worsening blocks
submission for new review. No automated repricing/cancellation. Manual results do
not fabricate strategy monthly accounting; normal broker reconciliation remains.
Validation:20 focused tests passed (manual close/position UI/basket UI), then4
manual tests rerun after boundary guard. JS syntax verified after newline fix;
app.py AST parsed only. No LIVE API calls or runtime database edits. Deployment
not performed; actual broker end-to-end unverified. Tests cover excess long,
partial fill, duplicate submit, rejection, uncertain response, unselected short.

## Close popup missing rows — 4 December 2026
Price validation previously raised before returning any position rows. Popup now
renders the selected rows immediately; broker review returns every verified leg
with QUOTE_BLOCKED/per-leg reason instead of aborting on price failure. Missing
quotes do not enable submit. Refresh quotes retries within the popup and starts
a new countdown only after valid review. Active/recovery refresh uses existing
intent, not a new review. Exit quote comparison now uses response-time plus <=1s
clock-skew tolerance; broker timestamps are not overwritten.14 focused manual
close/position tests passed across runs; JS syntax checked. No broker calls.


## 2026-12-04 — Selected-position manual CMP closure
- Scoped to NIFTY 2.0 selected-position closure: fresh positive Kite LTP creates tick-rounded LIMIT orders without a displayed-depth requirement. This explicitly relaxed manual-exit policy can leave orders resting; it never converts to MARKET or assumes fills. Quotes remain subject to a 120-second age limit (1-second future clock tolerance), valid instrument tick, account permissions, broker quantity/ownership and outstanding-order checks.
- Popup displays CMP, individual and combined estimated P&L before costs (UNKNOWN without entry average), manual acknowledgement and ten-second countdown. Submission re-fetches prices; over 1% adverse movement requires a new review.
- Existing durable submission path uses Kite place_order via shared close-intent deduplication. Popup reports order IDs/status/confirmed fill quantities and polls every ten seconds. Shorts must fill and reconcile before hedges, including confirmed excess longs, are sold. Timeout or rejected/cancelled orders require reconciliation; no blind retry. Keep popup open or resume status for continuation.
- Validation: 30 focused tests passed across test_nifty_manual_position_close.py, test_nifty_position_management.py and test_nifty_basket_close_ui.py; node --check passed for extracted popup JavaScript; AST checks passed for touched Python and app route source without importing app.py. All broker calls mocked; temporary databases only.
- No deployment, browser/live execution test or runtime data changes. Git status unavailable because repository metadata references inaccessible C:/Coding/NSE/stock-options-fetcher. Deploy/restart and verify actual broker statuses during the authorized trading session.
