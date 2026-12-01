# NIFTY 3.0 checkpoint — 2026-11-28

## Status: foundation implemented; execution NOT ready

The complete request is saved in `nifty3-request.txt`. Do not mark this project
or Phase 1 complete: the fill-confirmed PAPER adapter is still outstanding.

Implemented:
- Independent `/nifty3` tab and profile visibility setting. Existing explicit
  tab lists require enabling NIFTY 3.0 in Kite Setup. New/default profiles include it.
- Account-scoped configuration and 30-second persisted previews, in APP_DB_PATH.
- Listed NFO NIFTY expiries, calendar DTE and verified instrument lot sizes.
- Outward 100-point strike selection, minimum 1000 points AND 4%, 21–45 DTE,
  selected width, lots 1/2/4/6 and frozen preview PER_SETUP/PER_LOT thresholds.
- Reuse of `load_market_context`, `build_ticket`, existing monthly/portfolio
  risk and directional checks. No shared policy relaxed to admit six lots.
- Additional strict executable-depth, 15-second freshness, margin, entry-window,
  credit/width and target-feasibility checks. Max loss uses the larger wing width
  minus executable credit plus estimated costs, not the stop trigger.
- Generate and Preview do not create orders. Place/Close endpoints explicitly
  reject requests. UI prominently shows NOT ACTIVATED, including scheduler state.
- Mutating operations require an account-scoped CSRF token. No caller account ID
  is used. No broker credentials are returned or logged.

Files: `nifty3/{domain,repository,service,ui}.py`, `nifty3/__init__.py`, targeted
app.py nav/routes/handler additions, `tests/test_nifty3.py`.

Additive schema: `nifty3_profiles` (account/config/CSRF), `nifty3_previews`
(account FK, immutable JSON snapshot, expiry), account/time index. No runtime
database changed by tests. No independent database or scheduler introduced.

Routes: GET `/nifty3`, `/nifty3/state`, `/nifty3/expiries`; POST `/nifty3/config`,
`/nifty3/generate`, `/nifty3/preview`, `/nifty3/disable`; `/nifty3/place` and
`/nifty3/close` are explicit inactive guards, not functioning execution APIs.

## Next incomplete component

### Preview enhancement — 2026-11-28

Generate now fetches Kite context and persists the same combined basket preview
as Validate. Nearest eligible outward listed strikes are selected for the chosen
expiry; minimum OTM distances are unchanged. Both controls show maximum net
profit, maximum theoretical loss and expiry POP. POP reuses the shared lognormal
terminal probability function at net-credit breakevens, with India VIX as a
constant volatility proxy and 6.5% rate. It is not an intraday target probability;
missing prices/volatility produce UNKNOWN.

The 15-second freshness requirement remains mandatory during open or unknown
sessions. Only a verified MARKET_CLOSED session allows indicative last-available
quotes and positive LTP fallback when depth is missing. The UI labels the price
basis; no fallback LTP is represented as an executable LIMIT. Closed-session,
liquidity and existing risk gates still block execution. Missing leg prices never
become zero-valued premiums. No order functionality was activated.

Validation for this change: 18 isolated NIFTY 3.0 tests passed, including stale
open-session rejection, closed-session generation, combined POP and missing-leg
UNKNOWN handling. Rendered JavaScript passed node syntax checking.

Implement a persistent simulated broker adapter with actual delayed/partial fill
events, not the shared executor's current immediate PAPER-fill assumption.
Then integrate durable entry/exit intents with the existing protected execution
and NIFTY strategy/fill ledger. Establish a full PAPER lifecycle before LIVE.

Still required:
- Basket/order/fill ownership model, account risk reservations, bounded locks,
  durable idempotency and all required lifecycle states.
- Hedge-first entry, cancellation-race reconciliation and incomplete-entry unwind.
- Short-first coordinated exits, confirmed released-hedge quantities, bounded
  repricing, late fills, timeout/restart recovery and shared allocation locks.
- Combined fill-based P&L/costs, monotonic latched exit decisions and independent
  60-second monitoring via existing scheduler. Time exit must latch without quotes.
- Daily/active/consecutive-loss limits, heartbeat, notifications, actual completed
  history/statistics, and monthly-ledger integration without duplicate accounting.
- LIVE adapter authorization/static-IP/session verification and failure injection.
- Browser visual verification and full requested failure-scenario acceptance tests.

No real broker orders were placed, modified or cancelled. Git status remains
unavailable: parent repository cannot be accessed from this environment.

Validation: 105 tests passed in 71.06 seconds across `test_nifty3.py`,
`test_profile_tab_visibility.py`, `test_nifty_ticket_service.py`,
`test_nifty_intraday.py`, and `test_nifty_portfolio_risk_v2.py`. Tests use synthetic
quotes/brokers and temporary databases. Python source compilation (including
app.py without importing it) passed. Rendered JavaScript passed `node --check`
after correcting an escaped-newline issue. No full suite was run.

## Deployment / rollback for this milestone

Restart existing app and enable NIFTY 3.0 under Kite Setup → Profile Tab
Configuration. Connect read-only Kite data, select a listed expiry and Generate /
Validate. Closed-session or stale quotes intentionally fail preview. This is not
an execution release; no LIVE activation switch exists. Revert only these code
changes to roll back and preserve all SQLite/runtime files and additive tables.

## Compact risk UI — 2026-11-28
Margin/risk now uses responsive compact metric cards. Detailed validation reasons, POP model explanation and preview expiry moved into an accessible native dialog; the main page retains valuation status and issue count. LIVE availability opens an honest capability explanation, not an activation switch. LIVE placement, countdown submission, fill polling and CMP modification remain unimplemented and server-blocked. No backend permissions changed. 18 focused tests and rendered JavaScript syntax check passed. Browser visual check outstanding.

## Basket review dialog
Place Basket now opens a review after generation: actual selected contracts, quantities, LTP, quoted LIMIT, combined max profit/loss and model POP. Risk acknowledgement and monotonic 10-second countdown enable Submit while the 30-second preview remains valid. Closing/reopening or changing selections resets review. Submit calls the existing server-blocked place endpoint; no execution is activated. Order worker, server-side review timing enforcement, fill tracking and repricing are still required before activation. 18 tests and JS syntax passed; browser timing/visual validation outstanding.

## Execution coordinator milestone
Added nifty3/execution.py over the existing protected basket service: saved consent,
server-side 10–30-second review age, both hedges verified before any short, fresh
validator callback per SELL, status from reconciled fills, price-only modification
of owned outstanding LIVE orders, tick/depth/1% band checks, persisted uncertain
modification intent, confirmation of broker order price, and timeout no-retry.
Modification calculation requires injected fresh portfolio-risk approval; no
production caller for modification exists yet. Four-leg mocked tests cover partial
hedge coverage, restart, duplicate advancement, account isolation, countdown and
modification timeout. 20 NIFTY3 tests passed; JS syntax passed.

POST /nifty3/execution-status is account/CSRF checked, reads a tagged NIFTY3 LIVE
record through KiteBrokerAdapter and reconciles orders/trades. It cannot place or
modify orders. Popup contains 10-second polling after receipt of an execution ID.
Place remains blocked and therefore cannot currently produce that ID. The UI
polling path is preparatory, not proof of live submission. Users can hide status;
closing a browser cannot cancel orders or replace backend monitoring.

NEXT: atomic preview-to-execution reservation and NIFTY strategy registration;
production validator and explicit LIVE authorisation; account/order locks shared
with schedulers; background entry continuation, recovery and risk-reducing exits;
PAPER adapter with delayed actual simulated events; wire Place and modification
routes only after those gates pass. Current shared PAPER reconciliation assumes
instant fills and is not suitable as the requested simulator. No LIVE orders made.

## Readiness and capital-control milestone — 2026-11-28
Condor Readiness & Market Insight is located after Generated option basket per
user request (overriding attachment location). Local 15m completed-candle ADX/DI,
ATR, RSI, ER, EMA, Bollinger width/percentile use shared calculators; null score
when mandatory evidence is missing, partial points and coverage shown separately.
Directional ADX/DI and ER vetoes, market/session/history vetoes and unchanged
basket target feasibility are included. Result is stored inside each preview.
No GPT call is implemented: button explicitly says not integrated. Remaining:
full daily/hourly/5m series, futures VWAP and basis, VIX trend, verified IV/Greeks,
configurable thresholds, charts, independent scheduled/cached incremental refresh,
GPT v0.5.0 structured interpretation and audit/cost controls. Historical requests
currently run only on explicit generation/refresh, not periodically.

NIFTY3-only capital policy reads freshly fetched Kite equity.net for available
margin and equity.available.live_balance for available funds (enabled segment
required). No cash/opening balance fallback or collateral double-counting. Basket
margin <=50% available margin; maximum loss < available funds. Missing/nonfinite/
nonpositive balances fail closed. Preview records and popup show all values and
block countdown/submission when this policy fails. Existing NIFTY2 funds behaviour
is unchanged: shared context only adds two new fields. No LIVE placement activated.
Production entry and repricing integration must call assess again with fresh
balances before each submission; saved preview approval alone is insufficient.

47 focused tests passed including NIFTY2 ticket-service regressions, NIFTY3 preview,
readiness, execution-coordinator and exact capital boundaries. JS syntax passed.
No real broker orders or runtime databases touched. Browser visual validation and
GPT integration are outstanding; do not call the full readiness request complete.

## 2026-11-29 UI / closed-session test
Navigation uses responsive light gradient tiles and active NIFTY3 state. Default expiry now strictly >28 DTE, preferring 29–35 then eligible 36–45, with explicit user selection still permitted. Verified closed-session previews remain readable for five minutes (not LIVE validity). Explicit closed-market rejection-test checkbox routes to account/CSRF/countdown-checked test-rejection; persists idempotent simulated first-hedge rejection, no fills/order IDs, withholds other legs. No Kite client is instantiated. This tests review/rejection UX, not broker execution/full-fill lifecycle. LIVE remains inactive. 19 focused tests and JS syntax passed; visual browser validation pending.

## Readiness display repair — 2026-11-29
Header now shows observed score out of 100 with explicit INCOMPLETE label (not renormalized). Added NO decision, supporting factors, veto summary, missing evidence and conditional strategy-review summary; execution remains unavailable. Bollinger row was hardcoded None despite calculated values: now wired with documented research thresholds, bottom-decile squeeze and >10% bar width expansion vetoes. Daily ATR utilization uses existing DTV daily history strictly before quote session date, with no look-ahead; unavailable provenance stays UNKNOWN. Futures/IV/Greeks integration still incomplete, not fabricated. 25 focused tests and JS syntax passed. No broker mutations.

## Entry sequencing UI checkpoint — 29 November 2026

Added BUY hedge / verified hedge / SELL / complete progress metadata and an explicit
Revalidate & continue confirmed basket button. Existing 10-second polling remains
read-only; continuation is a separate CSRF-protected POST for an already registered,
consented NIFTY3 LIVE execution. It rechecks saved account fingerprint, LIVE permission,
market session, entry enablement, capital and existing entry risk before advancing.
Both hedge quantities must be fully filled before SELL submissions. Rejected or
uncertain orders remain review states; no blind retry.

Validation: 21 focused execution/preview tests passed, Node JavaScript syntax passed.
All broker responses were synthetic; no live orders or runtime data changes.

Still incomplete: initial /place registration/activation and production LIVE permission
wiring (app context deliberately supplies live_ack_enabled=False). Thus a new basket
cannot yet be placed from this page. No automatic background execution worker or exit
scheduler was enabled. Do not describe this checkpoint as LIVE trading activation.

## LIVE entry activation — 29 November 2026 (supersedes entry blockers above)

Initial /nifty3/place is now wired to explicit LIVE configuration, Kite Setup
permission, test-environment denial, 10-second server review age, fresh preview
checks and the existing protected basket executor. It registers the strategy,
smart-closer group and execution before the first broker call. Additive SQLite
nifty3_submissions binds account + preview to exactly one execution; an abandoned
registration claim blocks retry rather than creating another basket.

BUY hedges are submitted first using reviewed executable-depth LIMIT prices.
Only confirmed complete BUY fills release SELL submission. The open dialog polls
read-only status every 10 seconds and advances unsent shorts through separately
validated POST requests. Each continuation checks identity, LIVE permission,
exchange session, 15-second quotes, capital controls and the shared risk engine.
Saved execution buttons and browser-session recovery resume reconciliation.
Uncertain broker responses are never blindly retried. Logs use execution IDs and
exception types, never tokens or raw broker exceptions.

LIVE defaults remain off. To activate: enable Kite Setup live permission, select
LIVE on NIFTY3, type ENABLE LIVE and save. Generate/review during the permitted
10:00–11:30 IST window, acknowledge risk and manual exit responsibility, type
PLACE LIVE ORDERS and submit after the countdown. Existing controls can block.
No MARKET orders are used. No runtime settings were enabled by implementation.

Automated exits and the PAPER fill simulator remain unimplemented; the UI states
this explicitly. Users must manage exits manually. Browser continuation requires
the page open; restart recovery reconciles persisted records. Do not advertise
this as an unattended backend execution/exit worker.

Validation: 42 focused synthetic-broker/temporary-SQLite tests passed; route AST
compiled without importing app.py; rendered JavaScript syntax checked. No live
orders placed/modified/cancelled. Production market-hours verification not done.
Rollback: disable new entries, reconcile all in-flight broker orders, then restore
previous application files. Preserve runtime DB, especially execution/submission
records; never roll back by deleting these tables or retrying an uncertain order.

## OTM configuration update — 29 November 2026
NIFTY3 minimum/default OTM is now both 500 points and 2% of spot. Generation uses
max(configured points, spot * configured percentage / 100), choosing the nearest
listed outward strike on both PE and CE sides. Higher saved settings remain intact;
set 500 / 2 in Strategy configuration and save to use the new floor on an existing
profile. Hedge width and all other entry risk checks remain unchanged. This
user-authorized closer-strike policy increases exposure relative to 1000 / 4.
Focused tests cover both sides, higher configured distances and hedge ordering.

## Basket entry integration completion — 29 November 2026
Plan: retain the existing review/acknowledgement and durable submission claim;
reconcile before continuation validation; submit both protective BUYs; wait for
actual complete hedge fills; freshly validate and submit SELLs; poll and persist
confirmed fills until all four legs finish.

Implemented this milestone:
- Continuation now reconciles before fresh submission validation, preventing
  pre-reconciliation state from incorrectly blocking the SELL transition.
- Status polling syncs confirmed execution fills to the existing strategy ledger.
- Recover a never-submitted second BUY after tag reconciliation resolves an
  interrupted first BUY. Unknown, rejected and cancelled orders never authorize
  blind retry. Persist SUBMITTING with optimistic version control before calls.
- Popup polling/manual continuation can resume such unsent BUYs as well as SELLs.
  Existing countdown, acknowledgement, ownership and risk gates remain active.

Validation: 24 focused tests passed across test_nifty3_execution.py,
test_nifty3_submission.py and test_nifty3_adaptive_execution.py. Added actual
KiteBrokerAdapter with injected fake SDK sequencing, partial-fill/restart checks,
accepted-vs-unresolved timeout recovery and status-route ledger-sync coverage.
Python AST and rendered JavaScript syntax checks passed. No live broker calls,
no app.py import, and temporary databases only in tests. Git status unavailable:
Git reports it cannot change to C:/Coding/NSE/stock-options-fetcher.

Limits: production execution was not exercised. The page polls every 10 seconds;
keep it open for automatic continuation, or resume the saved basket after reload.
No unattended entry worker was added. VOLATILITY_ADAPTIVE remains PAPER-only
pending its out-of-sample activation requirements; normal eligible LIVE entry
uses the existing Kite permissions/session/risk gates. Automated exits remain
separate and unactivated. Runtime settings and databases were not modified.

## Deployment error diagnostics — 29 November 2026
Screenshot generic market-data error cannot establish underlying provider/code
failure. Replaced catch-all response with credential-safe operation/type/source
line diagnostics and matching server logging. Authentication failures direct to
Kite Setup. Order-operation errors no longer falsely claim no orders submitted.
Added nifty3/diagnostics.py and tests/test_nifty3_diagnostics.py; updated only
send_nifty3 error handling in app.py. Three isolated tests passed; app.py AST
parsed without importing. No broker calls. Actual deployment cause remains
unresolved until the updated diagnostic or original server traceback is supplied.

## Missing SciPy deployment fix — 29 November 2026
Reported generate / ModuleNotFoundError / options_analytics.py:3 identifies the
module-level scipy.optimize import. Requirements already lists SciPy, but the
server environment does not provide that dependency. Replaced only this IV
root solver with standard-library bounded bisection: same Black-76 model,
1e-6..5 volatility interval, 1e-12 absolute tolerance and invalid-premium blocks.
No risk, entry selection or broker rules relaxed. SciPy requirement retained
for compatibility with any other consumers.
Validation: 19 focused options analytics/delta search tests passed, including
CE/PE IV round trips, finite-difference Greeks and a python -S subprocess proving
this analytics module loads and solves IV without site packages. No broker calls.
Deploy updated nifty3/options_analytics.py and restart app; server not accessed.

## Explicit strategy override and execution console
Added an opt-in override to NIFTY3 review requiring typed acknowledgement,
maximum-loss confirmation, and reset countdown on changes. Server persists the
acknowledgement and reasons in the execution record. Scope: selection-policy
regime and 25% credit-efficiency research filters only. This knowingly permits
entry against regime advice/without verified regime evidence; it never invents
missing evidence. Shared risk, session, contract, quote, margin/capital, loss
ceilings, adaptive activation and verified BUY-fill sequencing remain mandatory.
Execution popup shows timestamped sanitized validation responses, broker order
IDs, states and confirmed fill quantities on its existing 10-second poll. Raw
provider response bodies are not exposed. No live order calls during development.
Validation: 19 focused override/submission/execution tests passed. Rendered JS
syntax check passed after correcting embedded newline escaping. Deploy/restart
required; production not accessed. Automated exits remain outside this change.

## Popup preview refresh — 29 November 2026
Preview validity is exactly 30 seconds for all sessions, minted after calculation
completes using elapsed monotonic request time, rather than consuming validity
while analytics runs. Quote freshness still independently rechecked at submission.
Popup Refresh all requests fresh preview with reviewed configuration, refreshes
legs/quotes/risk, clears acknowledgements and resets countdown. Failed refresh
invalidates old preview. For existing execution IDs, refresh is read-only broker
status; it cannot create another basket. Countdown shows remaining preview time.
Validation: 36 focused domain/repository/submission tests passed, including exact
30-second expiry and new preview identity. Rendered JS syntax passed. No live
broker calls. Browser interaction not exercised; deployment/restart required.

## Server-reviewed price window — 29 November 2026
LIVE text is now CONFIRM; optional strategy override text is YES. Refresh button
renamed. New CSRF/account-scoped review-start and review-prices endpoints enforce
server countdown >=10 seconds, re-fetch selected-leg market context and rebuild
prices/risk, then persist a 10-second submit grant on the same preview ID. No
broker order calls occur in review endpoints. Place requires this grant; direct
submission without it and expiry are blocked. Fresh execution risk validation,
price protection, explicit acknowledgements, idempotency and hedge fills remain.
Popup displays newly fetched legs/risk before enabling Submit and shows remaining
window. Expiry requires Refresh -> Countdown -> Submit. A completed grant cannot
be extended by restarting countdown. Confirmed execution polling stays unchanged.
Validation: 21 focused review/submission/override/execution tests passed; rendered
JavaScript syntax checked. No production data or broker calls. Git status remains
unavailable due to repository path resolution. Browser UI not exercised live.

## Configurable NIFTY3 execution limits — 30 November 2026
Added Strategy configuration fields: minimum DTE default21 (range21..45),
portfolio loss cap default60000, minimum net executable credit after costs
2000/basket, maximum loss10000/lot. Positive finite money settings required.
Existing configured OTM fields enforce both >=500 points and >=2%; actual
required distance is max(points,spot*pct/100). Larger saved OTM values preserved.
Scoped server risk config now passes those OTM/portfolio rules to shared ticket
validation and continuation. Other NIFTY workflows retain legacy1000 OTM.
Preview includes net-credit and per-lot checks; price refresh reuses preview;
submission and continuation retain shared actual-fill/portfolio risk checks.
Removed NIFTY3's fixed25000 basket ceiling in favor of configured portfolio cap
which also includes existing exposure. Per-lot ceiling remains independent.
Event approval is NOT equivalent to per-lot risk: unavailable/blocked events,
market session, executable quotes/depth and monthly/account controls stay active.
Validation:52 focused configuration/domain/submission/review/shared-ticket tests
passed, including scoped legacy regression. Rendered JS syntax passed. No broker
calls or runtime-data edits. Deploy/restart; save desired profile settings and
regenerate stale previews. Adaptive PAPER candidate research limits remain its
separate stricter policy, not LIVE activation.

## Countdown expiry-loop correction — 30 November 2026
Root cause: review-start required a still-valid 30-second preview, so typing
acknowledgements could expire it before countdown began. Also the client disabled
countdown on that same display expiry. Now an owned unsubmitted indicative
preview can start countdown after display expiry; server renews only the review
window, not an order grant. review-prices still requires the completed countdown,
fetches current quotes/risk and grants only10 seconds. Expired submit grants still
require Refresh; no existing execution can be restarted. User-facing instructions
now distinguish indicative review time from the actual submit deadline.
Validation:14 focused review/submission tests passed including delayed user
confirmation, direct-submit denial and incomplete countdown. JS syntax passed.
No broker calls. Market-hours and all execution risk controls remain enforced.

## Checkbox execution acknowledgements — 30 November 2026
Replaced YES/CONFIRM popup text inputs with explicit unchecked checkboxes and
removed redundant browser override confirmation dialog. Server requires strict
boolean true, persists override consent; strings/truthy values are rejected.
Refresh clears acknowledgements; maximum-loss display and manual exit consent
remain. Mandatory execution/risk guards were NOT removed. No broker orders were
placed.19 focused submission/override/review tests passed; rendered JS syntax
checked. Requires deployment and page reload. Config-level ENABLE LIVE unchanged.

## Compact configuration UI — 30 November 2026
Primary controls: strategy/expiry/lots/mode, OTM points/percentage, hedge width;
separate compact entry-risk row: portfolio cap/minimum net credit/per-lot loss.
Moved selection mode, minimum DTE, targets/scaling and entry toggle into collapsed
Advanced selection & manual exit plan. Expected-move factor visible only for
Adaptive mode; LIVE activation visible only for LIVE. Removed tall explanatory
paragraph from grid. Test controls collapsed separately. Planned targets clearly
labelled as not automatic exits; feasibility check unchanged. All IDs/settings
preserved; no saved profile values or trading rules modified.
Validation:27 focused domain/config tests passed; rendered HTML unique IDs and
required controls verified; JavaScript syntax checked. No live calls/browser QA.

## Response-time spot validation / activation checkbox — 1 December 2026
Fixed request-start vs response-time comparison: master loading and quote request
latency could make a fresh broker timestamp look future-dated. NIFTY3 now compares
against elapsed monotonic response time and retries spot once if stale/missing.
Missing/stale timestamps remain blocked with age-specific diagnostic; closed
market remains indicative. No timestamp fabrication or LTP execution fallback.
Config LIVE activation now uses unchecked checkbox and server boolean true.
LIMIT hedge-first orders unchanged (not MARKET orders).41 focused tests passed,
including response timing, retry, missing timestamps and closed-session preview;
rendered JS syntax passed. No broker calls. Git status path unavailable as before.

## Sub-second spot clock skew — 1 December 2026
Observed quote age -0.2s was rejected by zero-future-tolerance check. NIFTY3
index snapshot now allows up to1 second future clock skew; retains15 second
stale limit, missing timestamp block, bounded retry and original timestamp.
Scope only spot fetch, no option/order validation changes.33 focused spot/domain
tests passed, with -0.2/-1/-1.01 and15/15.01 second boundaries. No broker calls.

## Pre-submit popup readiness — 1 December 2026
Place Basket now opens popup and requests a fresh preview, rather than rendering
an old snapshot. Existing execution opens status only. Refactored rendering so
post-countdown refresh cannot recursively initiate another preview. Popup lists
all mandatory reasons and honors only explicitly acknowledged advisory overrides.
After countdown, quote/risk refresh also recalculates strategy readiness and checks
LIVE identity/permission. Submit remains disabled on known mandatory blocks;
console distinguishes refreshed data from passed checks. Updated profit/max-loss
figures displayed. Final server market/ownership/price/hedge checks intentionally
remain; no unchecked market order path introduced.19 focused tests passed,
rendered JS syntax and actual blocker-filter function checked with Node. No live
broker calls. Browser/live deployment not exercised.
