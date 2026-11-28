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
