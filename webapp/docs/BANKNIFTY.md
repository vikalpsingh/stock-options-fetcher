# BANKNIFTY Trading

Open /banknifty with an authenticated Income Desk session. For a profile with saved tab choices, select BANKNIFTY in Kite Setup first. Kite credentials stay on the server. The selected account must match on each request. PAPER is the default. See the LIVE release gates below before changing any deployment settings.

## Implementation and verification

| Phase | Files and reuse | Interface and persistence | Checks and limits |
|---|---|---|---|
| A | app.py, banknifty/ui.py, banknifty/desk.js. Existing profile navigation, HTTP handler, scheduler, NFO cache and client | GET /banknifty. New profile tab option | Rendered with mocked HTTP in Chrome. Existing Chart registry already maps BANKNIFTY to NIFTY BANK |
| B | banknifty/market.py. chart_data.technical, directional_market.historical, nifty3.readiness.indicators, nifty3.market_analytics and options_analytics | POST scan. No market database. Completed candle cache 30 seconds | Mock candles and quotes. Five banks sampled. Official weights and event calendar unavailable. Calendar outside supported years blocks entries |
| C | banknifty/engine.py and service.py. Quote depth, Black-76, Kite basket margins and nifty3.capital.assess | POST scan and preview. SCAN audit | Synthetic listed monthly contracts, expiry, rank, depth, manual widths, stale data and capital tests. Last listed eligible expiry in each month, nearest 28 days with preference for 20–45. Listing heuristic needs independent master verification |
| D | engine.expiry_payoff and desk.js. nifty_options_engine.position_payoff.analyze and hedge reconciliation | Preview uses bid to sell, ask to buy and tick rounding. No persistent order | Unequal wings, exact expiry loss and credit tested. Interim curves assume 6% rate, fixed strike IV plus shock and decaying forward basis |
| E | banknifty/journal.py and engine.portfolio. NiftyStrategyRepository reads LIVE allocations, risk_validator checks each index separately | POST monitor. Broker positions and pending orders read during market refresh | Unmatched short, pending order, disconnect, stale depth, ownership and restart tests. Imported positions remain read-only. No inferred grouping |
| F | journal.py. ProtectedExecutionRepository, KiteBrokerAdapter with paper_trading=True, submit_basket_hedges, confirm_basket_shorts, reconcile_basket and submit_basket_exit | POST review, enter, close. Existing trade_protected_execution rows under BANKNIFTY/PAPER/account. New banknifty_audit table with bn_owner index | Mock countdown, consent, duplicate protection, PE or CE release, full exit, target, stop and time exits. Immediate simulated fills only. Actual partial fills and broker recovery not certified |
| G | service.py reads monthly_risk_ledger if available. engine.py computes combined index exposure, stress and affordability | No LIVE writes or separate real capital allowance | ₹10,000 per lot, ₹25,000 per basket, min of ₹60,000 and configured portfolio limit. Margin subject to half available margin and funds. Missing month displayed as unverified for simulation. The LIVE extension reserves shared index execution and still requires verification of any account-specific equity policy |
| H | banknifty/research.py. Existing OpenAI Responses client | POST advisor, ADVISORY audit | Strict ID and eligibility checks, 60-second validity, expired and execution-permission tests. No external GPT calls tested |
| I | research.py and journal.history. nifty3.performance.summary | POST history and replay | Timestamped depth replay and paper P&L tests. No historical performance claim. No validated walk-forward strategy optimization. One to three lots, subject to liquidity and risk checks |

All POST paths are under /banknifty/. The controller accepts a form field named payload with JSON. The account is checked against the active profile. Review stores the approved symbols and policy server-side. Entry requires acknowledgment after 10 seconds and within 90 seconds, with a new server snapshot. Price deterioration, changed contracts or newly blocked risk require another review. An atomic version check claims one PAPER basket per profile.

## Operating notes

- With the scheduler master enabled, a single background monitor runs on the existing position scheduler loop. The page also polls active positions every 30 seconds. The optional PAPER exit checkbox authorizes target, stop and time triggers. Intraday time exit starts 20 minutes before session close. Positional time exit starts at seven calendar days remaining. Manually requested full exits can remain pending until executable depth returns.
- Gross P&L combines matched exit fills and liquidation of the remaining signed quantity against the displayed book. Net subtracts the configured execution reserve and two ticks per leg once. These are estimates, not broker contract-note charges. Basket expiry payoff includes realised cash flows. Manual wing closure retains the original basket target and stop.
- An order acknowledgment alone never releases a hedge. A missing receipt or ambiguous state requires reconciliation. The simulator cannot reproduce exchange queues, latency, partial live fills or RMS rejection. After a server restart review the journal before starting another basket.
- The risk calculation does not credit cross-index hedges. Stress uses matching-expiry futures, mid-implied IV and instantaneous shocks. Missing inputs produce unavailable stress. A score measures rule alignment only.
- Historical replay accepts a JSON array of 3–1000 nonoverlapping frozen selections per strategy group. Each record has strategy (PE, CE, BOTH or NIFTY_BASELINE), decision, entry, exit (ISO times with timezone), charges and slippage in INR and legs. Each leg has symbol, signed quantity, entry_quote and exit_quote with Kite timestamp and depth.buy and depth.sell arrays containing price and quantity. The last chronological third is held out. This compares supplied decisions and does not recreate missing option books.

## Rollout and rollback

Deploy app.py and the entire banknifty package including desk.js together. No manual SQL migration is required. Use a test profile and review market data, paper receipts, scheduler status and restart behavior before broader rollout. To roll back, finish or record any active simulations, restore the previous application revision and restart using the existing serialized deployment procedure. Preserve SQLite and audit records. Hiding the tab alone does not stop server monitoring.

The table above describes the initial PAPER release. The optional LIVE coordinator below extends phases E through G. No deployment settings were changed.

Run python -B -m pytest -q -p no:cacheprovider tests/test_banknifty.py from webapp. The tests use synthetic data and temporary databases.


## Optional LIVE coordinator

The new banknifty/live.py controller uses the same authenticated URLs, KiteBrokerAdapter, monthly risk gate, trade_protected_execution ledger and NIFTY 3.0 recovery helper. No extra database migration is needed. LIVE rows have the profile account ID, LIVE mode, BANKNIFTY origin and an identity binding. PAPER rows retain a separate namespace.

### Kite Setup and readiness

Select a profile in Kite Setup, tick **Enable LIVE entries for this Kite profile** and save. The setting defaults off, is stored as BANKNIFTY_LIVE_ENABLED in that profile, and enables the BANKNIFTY tab. Existing deployments also need this opt-in. Turning it off blocks further entries, including unsent shorts, while retaining access to reconciliation and closing under existing broker permissions. Check for residual hedges and outstanding orders in Kite.

Open BANKNIFTY in PAPER mode and use **Recheck** in LIVE activation. This read-only check does not place orders. It shows account and deployment permissions, current session and monthly risk availability. Background recovery is optional. Basket-specific depth, allocations, pending orders, GTT, capital and margin checks still run during review and submission. A passed operator attestation is not an independent IP or regulatory check.

### Deployment checklist

1. In Kite Setup, choose the profile, enable LIVE entries and save the profile. Confirm its saved Kite login is current. The existing NORMAL environment, NIFTY v2 shared LIVE permission, Kite order permission, monthly risk and capital checks still apply.
2. For a new profile, **Approve today** uses the saved session and enables server execution. Existing explicit server settings take precedence. To change those or opt into recovery, use **Save server controls**. This action verifies the saved Kite session and NFO/NRML access and stores only a digest of the account ID. Saving overrides clears the previous daily approval. Changing to a different broker account on a bound profile is blocked to protect existing positions.
3. Each trading day verify registered IP, order API permissions, events and risk independently. Tick the acknowledgment and click **Approve today**. This is a manual attestation. Approval expires at midnight IST. The application assigns the date and does not accept future approval. Click **Revoke approval** to stop new entry authorization immediately, including when Kite is disconnected.
4. Open BANKNIFTY and click **Recheck**. The profile controls take effect without restarting or editing environment variables. Each order still requires a separate basket review and countdown. Existing orders can still fill after revocation.
5. Background recovery requires both the profile worker setting and the scheduler master. It can continue authorized orders while the browser is closed. It does not start new strategies or automatically book target or stop exits.
6. Migration uses legacy BANKNIFTY environment settings only for a previously bound profile with no saved deployment record. The first server save or revocation creates an overriding profile record in app settings under banknifty_deployment. Do not delete that record during rollback. Before deploying an older version that reads environment variables directly, review and disable legacy activation flags.

### Live operation and recovery

- Choose LIVE, review the risk and each LIMIT, check the consent box, wait ten seconds and submit once. Orders can remain pending. Do not repeat a request to resolve a timeout. Inspect Kite orders and the position monitor. The implementation uses [Kite Connect SDK order, profile, GTT and trade APIs](https://kite.trade/docs/pykiteconnect/v4/).
- The shared index basket claim is deliberately exclusive during a BANKNIFTY execution. Other new index short baskets using the same shared claim are blocked until reconciliation. This does not lock external orders or independent broker systems. Avoid concurrent manual orders. A pending GTT for the contracts blocks submission. Compare all positions after a disconnect.
- Close entire LIVE basket requests a persistent short-first exit. Pending or uncertain orders require Kite reconciliation. Resolve working orders manually in Kite before continuing. Check rejected exits before explicitly requesting recovery again. A lost day-scoped order or missing trade evidence requires manual intervention. Never infer a fill from a returned order ID. LIVE wing-only exits are disabled.
- Revoke daily approval or disable server execution to stop new entries, retain identity binding and Kite permissions for exits. Reconcile all active baskets and working orders before rollback. Disabling entries does not cancel previously sent orders. The journal preserves verified fills. Costs remain estimated until contract notes are available.
- Validation uses tests/test_banknifty_live.py with injected SDK, temporary SQLite, simulated time and no real broker traffic. Production access and actual fills are unverified.


### Browser verification with mock Kite

Run `python -B -m pytest -q -p no:cacheprovider tests/test_banknifty_browser.py` from webapp with Node, Playwright and Chrome (or Playwright Chromium) installed. The test runs a loopback-only server with the relevant Income Desk handlers, the BANKNIFTY section of Kite Setup and the full BANKNIFTY page. It substitutes in-memory profile settings, a temporary SQLite ledger, a synthetic open session and mock Kite. It does not start the production app, authenticate to Kite or use a real order endpoint.

The browser enables the profile, binds its mock Kite identity through daily approval and waits through the 10-second review. Two hedge orders appear before any SELL. A partial hedge fill leaves both SELLs withheld. Once both BUY fills reconcile, the first short can be submitted. The next short requires a new monitor cycle after confirmed fills. The test checks all four order IDs and the final OPEN state.

Completed contracts use reconciled trade averages in the payoff. Outstanding contracts still require current executable depth and the reviewed LIMIT. [Kite basket margin](https://kite.trade/docs/pykiteconnect/v4/#kiteconnect.KiteConnect.basket_order_margins) includes account positions by default, so the projection sends only the remaining contracts. The shared executor's single-SELL option is enabled exclusively by BANKNIFTY.


### Weekend research

Open BANKNIFTY in PAPER and run Find best spreads. During a verified closed session, scan and preview compare indicative baskets without LIVE permissions. The page identifies the last trading date and shows last depth or LTP per leg. A research result has no order payload and cannot be reviewed for execution. Re-scan during the open session.

Successful priced scans and previews can save market data in the SQLite table banknifty_market_snapshot by profile and expiry. If Kite is unavailable, only snapshots from the immediately preceding trading session are usable during closure. The timestamp may be intraday. No prior snapshot means Kite must be connected to obtain prices. Funds and portfolio risk are unavailable on fallback.

For separate LIVE setup select the correct profile in Kite Setup, enable LIVE entries and save. Verify prerequisites and approve on the actual trading day. Recheck activation. Background recovery is optional.

### Page-load basket

BANKNIFTY scans the selected profile on load. The top panel shows the best qualifying spread or condor, or a comparison only when no basket qualifies. The listed premium is gross credit for the selected quantity. Maximum profit, loss and breakevens include configured costs and slippage.

Expiry POP integrates a lognormal forward distribution over profitable settlements using ATM implied volatility. A closed session or missing IV, fresh leg evidence or forward suppresses the estimate. POP is a model estimate for expiry, separate from the rule score and intraday target.

Required margin uses the higher of Kite's initial and final basket estimates. Closed-session scans request the estimate only for the displayed pick. Offline snapshots may show the saved estimate for the identical basket in the same profile and last session. Missing inputs display a dash. A fresh trading-session review remains necessary.

### Basket sizing and pending LIVE entries

Choose 1, 2 or 3 lots at the top. Changing lots invalidates review and reprices the same strikes. The previous one-lot restriction is lifted only for these sizes. More lots increase potential losses. Each leg uses the listed lot size multiplied by the selection. Fees are conservatively reserved per lot. Intermediate LIVE exposure is capped at the lower of ₹10,000 per lot, ₹25,000 per basket, available funds and remaining risk allowance. Opening orders still require fresh depth, broker margin and explicit approval.

During the existing 90-second entry approval window, Modify pending at CMP fetches fresh executable LIMITs and displays the revised basket. Confirm price changes updates only identified OPEN Kite orders, including the remaining portion of partially filled orders. Quantity is never resubmitted. Price amendments are sequential. An uncertain receipt suspends further amendments until the broker confirms the price or a terminal state. Use Kite to reconcile expired approvals or unresolved orders. Closing a browser does not cancel broker orders.

## Strike research and execution upgrade

### A · Historical movement

Files include banknifty/movement.py, guide.js, ui.py, desk.js, service.py, the existing app.py handler and tests/test_banknifty_movement.py. POST /banknifty/movement uses the profile-bound request, existing Kite daily historical reader, NSE session utility and NFO universe. Defaults are two calendar years ending at the last completed trading date, 20 future sessions per observation and percentile 80. The reference is that session's closing index level. Listed strikes are rounded outward. The comparison uses current spot and counts equality as a touch. Reference coverage uses inclusive inequalities as requested.

The first calculation creates banknifty_movement in the existing SQLite database. It stores a version, profile owner, session, lookback, calculated study and daily candles. Saved candles can be reused only through the same completed date. A missing listing leaves numeric references only. The date span, 230 observations per year minimum, valid OHLC, duplicate detection and gap checks are safeguards. They cannot certify every historical holiday. The app calendar has limited year coverage. No results are forecasts or independently sampled backtests.

### B · Decision and risk

Files include banknifty/engine.py, market.py, summary.py, service.py, guide.js, desk.js and ui.py. Existing scan, preview and review actions reuse trend, NIFTY 3 analytics, shared portfolio risk and executable depth. History is advisory and never changes contracts or creates a review. A manual countertrend checkbox applies only to an explicitly selected spread with a recognized regime. Scans ignore it. Countertrend trades can lose during continuation. Hard checks remain in force. The net profit target equals gross premium times the configured percentage. A 35% target on ₹1,383 requires ₹484.05 after costs. ₹506 total costs would leave ₹877 maximum profit. The app does not infer a split of the configured reserve into broker, settlement and other charges.

### C · Position lifecycle

Files include banknifty/wing.py, journal.py, live.py, service.py, desk.js, app.py, tests/test_banknifty_live.py and tests/test_banknifty_browser.cjs and .py. POST /banknifty/mtm reads recorded fills and executable depth without advancing the state machine. Existing monitor requests continue previously approved flows. A close request can specify PE or CE on an intact four-leg basket. A durable closing_wing marker tracks short buyback and the matching hedge sale. The remaining spread stays open. Close entire basket may cancel only verified working entry orders belonging to that basket. External conflicts require operator reconciliation. Never retry an uncertain broker submission blindly.

A confirmed exit with background_exit consent uses the scheduler even if background entry recovery is off. This consent covers only the requested exit. The scheduler master, running server, eligible session and verified account access are required. If disabled, keep monitoring in the app and verify in Kite. No autonomous LIVE profit or stop trigger was enabled. MTM is net of estimated costs. Current per-basket blocked margin and contract-note charges are unavailable. Entry margin is shown separately.

Roll back only after reconciling outstanding broker orders and any pending wing or basket exits. Restore the prior application revision, leaving the additive snapshot table and execution records intact. Do not run two application versions against the same active baskets.

### Applying historical strikes

Recalculate the study for the selected expiry, then choose Apply PE only, Apply CE only or Apply both. The existing preview endpoint accepts watch_version and watch_side (PE, CE or BOTH, default BOTH). Each selected short stays pinned to its listed watch contract. The app compares protective hedges 100–500 points farther OTM with the same expiry and lot size. Missing contracts on the unselected side do not prevent a single spread.

The highlighted button follows the existing regime classifier. Bullish suggests PE, bearish CE, sideways both. Uncertain, unstable, volatility expansion and stale live data receive no suggestion. Closed-session indications are historical. Applying never places an order or overrides account, direction, liquidity or risk checks.

## Strategy and risk configuration

- **A — Preferences.** The BANKNIFTY handler in app.py uses the existing Journal connection and profile identity. POST /banknifty/preferences reads or saves settings. The additive banknifty_preferences table holds one JSON record and revision per owner. Saving invalidates older entry reviews. Existing trades retain their original settings. Roll back by restoring the prior application version and leave the table intact.
- **B — Spread risk.** banknifty/strategy.py and engine.py use the listed lot size and executable short bid minus hedge ask. Each side's modelled loss is width × quantity less its net credit. Allocate the fee reserve evenly by wing and two ticks of slippage per leg. PE and CE limits default to ₹15,000 each across all lots.
- **C — Combined risk.** The existing expiry payoff engine calculates the worst basket outcome. The effective cap includes remaining portfolio allowance, ₹25,000 per basket and ₹10,000 per lot. User settings can tighten these limits. Early exit net equals maximum net credit less exit debit points × position quantity. This scenario provides no probability estimate.
- **D — Selection.** In ui.py, strategy.js, desk.js and guide.js, Preview strikes uses the nearest outward listed short at the selected distance (default 5%) and an exact hedge width (default 600 points). Find eligible baskets searches farther out. Classic and historical selections have separate strike rules. Recalculate risk preserves chosen symbols. Research prices cannot authorize execution.
- **E — Execution.** service.py and reprice.py reuse the existing margin, account, review and hedge-first execution checks. Review the actual order prices and limits before authorizing any LIVE entry. A missing exact hedge requires a new selection.

Focused checks use tests/test_banknifty_risk_config.py, tests/test_banknifty_browser.py and tests/test_banknifty_live.py with simulated data.


### Expected profit per lot

Choose **Expected profit ₹ / lot** as the profit basis. Enter a positive net target beside the maximum loss per lot. Changing the target or limits scans listed PE and CE spreads independently. **Find best PE & CE** runs the same comparison on demand. Save preferences to repeat the scan on reload.

Target rupees = target per lot × lots. Exit debit ceiling in points = (maximum net profit − target rupees) / total option quantity. Estimated fees and slippage are already included in maximum net profit. A negative ceiling blocks review. The ceiling is a scenario threshold, not an expected return or an automatic exit order. Each side still needs directional approval, executable depth, verified funds and risk capacity.

