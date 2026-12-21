# STOCK OPTIONS — Shanti and OPT-NCOME

Read [the module map](CODEX_MODULE_MAP.md) first. The original handoff referenced `3b76f3e`. This implementation started from `3654fc2`. No account settings, credentials, schedules or deployed services were changed during development.

**Execution status** — OPT-NCOME supports a reviewed, single-attempt Kite limit sell. No live configuration was enabled. Research remains available when live evidence is missing. The live code path was exercised exclusively against mock Kite and temporary storage. Production settlement evidence and real broker behavior remain unverified.

## Target navigation

Use the exact profile name `Shanti`. The original 21-tab reference now has 20 tabs in two rows of ten on wide screens. The root CSV landing page remains available.

The IDs below are the values for `VISIBLE_TABS`, in the requested display order. Routes are the main page's navigation targets in `app.py`. The last column includes future work outside the OPT-NCOME change.

| # | Tab | ID | Route | Function and first improvement |
|---|---|---|---|---|
| 1 | Home | `home` | `/home` | Summarize the active account, funds, risk and stale data. Load expensive panels on demand. |
| 2 | Position | `positions` | `/positions` | Review broker positions and exits. Preserve expiry filters on refresh and reconcile pending close orders before another submission. |
| 3 | Research | `research` | `/research` | Review CSV candidates. Show source time and rejection reasons. Reuse the selected symbol in TRADE. |
| 4 | Chart | `chart` | `/chart` | Inspect price history and indicators. Retain timeframe and overlays when changing stocks. Label incomplete candles. |
| 5 | TRADE | `trade` | `/trade` | Compare eligible protected pairs. Keep selected contracts through intelligence, validation and execution review. |
| 6 | AgenticDhan | `agentic-dhan` | `/agentic-dhan` | Show scan, entry, monitoring and exit states. Distinguish simulated decisions from broker fills. Preserve automation settings. |
| 7 | OPT-NCOME | `ce-income` | `/ce-income` | Inspect share or cash backing, review research and monitor positions. Live orders require an explicitly enrolled profile, current evidence and one-use approval. |
| 8 | Modify / Cancel | `order-management` | `/orders` | Show pending quantity and broker status. Refresh before amendments and prevent duplicate clicks. |
| 9 | Investing | `investing` | `/investing` | Summarize holdings and allocations. Keep long-term portfolio metrics separate from option exposure. |
| 10 | Equity | `equity` | `/equity` | Compare stock quotes and holdings. Show price timestamps and avoid fetching the same quote per row. |
| 11 | IPO | `ipo` | `/ipo` | Track listings and dates. Identify data source, freshness and missing records. |
| 12 | Value-Stock | `value-stock` | `/value-stock` | Explain screening criteria and missing fundamentals. Retain filters when opening a stock. |
| 13 | DHAN | `kite-spreads` | `/kite-spreads` | Select F&O stocks and PE/CE contracts. Verify 52-week distances, bid/ask and liquidity before review. |
| 14 | DHAN-IT | `dhan-it` | `/dhan-it` | Review IT strategy positions, holdings and repairs. Show existing exposure and hedge allocation. |
| 15 | P&L | `pnl` | `/pnl` | Separate realized, open and monthly results. Reconcile by account and fill ID without double counting. |
| 16 | INCOME | `income` | `/income` | Prioritize up to five eligible cash-secured PE cards. Show premium and delivery cash. Grey out existing short PE exposure and refresh only the chosen contract for review. |
| 17 | NIFTY+ | `nifty-grow` | `/nifty-plus` | Reuse index intelligence, payoff and protected basket review. Follow [the index handoff](INDEX_TRADING_HANDOFF.md). |
| 18 | Commodity | `commodity` | `/commodity` | Show contract, exchange session, expiry and quote freshness. Keep commodity rules separate from equity options. |
| 19 | GPT | `gpt` | `/gpt` | Provide optional analysis with source timestamps and clear provider errors. Never send secrets or grant order authority to model output. |
| 20 | Kite Setup | `kite-setup` | `/kite-setup` | Manage profile tabs, credentials, limits and approvals. Preview preset changes and preserve unrelated values on save. |

The original seven omitted IDs are `52w-ai-call-spread`, `sector-income`, `nifty-income`, `nifty-2`, `banknifty`, `nifty3` and `analytics`. Exclude them from the preset only. Keep their code, data, existing positions and recovery controls intact.


## Migration and rollback

The preset also omits Trading (`place`) and Income Growth (`income-growth`). TRADE and INCOME keep their IDs. Shanti profiles without a tab setting receive the preset. Existing saved choices, including an empty selection, win. Other profiles keep their defaults.

In Kite Setup, choose Shanti. **Preview OPT-NCOME migration** replaces only the two legacy tabs if either was visible. **Preview 20-tab Shanti preset** explicitly selects the full set. Inspect hidden tabs, then choose **Save tab changes only**. This action checks the original selection, rejects hidden LIVE index desks and updates only Shanti navigation. It does not activate a profile. The ordinary settings form still applies its existing workflow rules. The NIFTY_NAV_ONLY flag keeps the new NIFTY+ link from activating legacy NIFTY income jobs for accounts without those tabs.

Use **Restore previous tabs** followed by **Save tab changes only** for one-step rollback. Before reverting application code, restore the old selection or reselect Trading and Income Growth. Keep runtime configuration, broker records and databases in place. The additive ce_ownership table can remain unused. Do not reset the working tree or remove runtime files.

## Discovery and implementation

| Existing flow | Reuse and boundary |
|---|---|
| Trading at / and /execute | CSV preview builds orders and checks risk before existing execution. The CSV pipeline can reprice or modify similar orders and is unsuitable for exact single-contract confirmation. It remains available. |
| Income Growth | Its research, GPT schedule and equity controls remain. Its manual holding record can exceed broker quantity and cannot establish call coverage. |
| INCOME | Reuse profile-bound Kite client, PE watchlist, assess, plan, cash_state, one-use reviews and pending guards. The existing INCOME page, manual reviews and jobs remain separate. |
| TRADE | Protected spreads have their own hedge-first execution and reconciliation. No spread guard is relaxed for stock-backed research. |
| Position and Modify / Cancel | Read fresh Kite net positions and working orders, hand off exits and amendments to existing screens. No second ledger. |

Repeated holdings, quote and strike calculations previously had different assumptions across these workflows. OPT-NCOME uses one on-demand portfolio snapshot per request, batched quotes and a daily candle cache keyed by broker identity, profile, stock, instrument and date. An exact review bypasses cached instruments and requests only the selected option and underlying. The browser cannot supply verification evidence.

- `app.py` registers the authenticated routes, navigation, profile previews and Kite dependencies. CNC SELL placements through the monthly gate and quantity increases through the two amendment handlers check fresh short-call obligations. Unresolved delivery data can block a sale. These reads are not an atomic broker lock. Other brokers, external changes and concurrent submissions require separate reconciliation.
- `ce_income.py` uses existing covered-call capacity, regime, chart EMA, Wilder smoothing, RSI, risk vetoes and the NSE session calendar. Settled quantity is bounded by the lesser of the DEMAT balance and opening shares less sales. T1 is never added. Restrictions, pledged shares, pending stock sells and CE obligations across expiries reduce capacity. The default cap is 50%, or 25% for CORE. All sizing rounds down.
- `ce_income_service.py` keeps ownership preferences by profile and hashed Kite account. CORE defaults to no sale permission. EXIT READY requires a positive floor. PE uses existing INCOME approvals with purchase ceilings and a one-lot limit. The PE scan defaults to all explicitly approved stocks with a price ceiling. An owned-only filter is available. Charges and cash buffers use INCOME configuration. P&L history is the saved profile's Zerodha stock-option series. Verify account continuity before using it if credentials were switched.
- `ce_income_ui.py` renders CE SELL, PE SELL and Positions. The monthly expiry selector uses the latest listed NFO stock-option expiry per month matched to NSE equities. It defaults to Income Growth’s preferred listed expiry (28–42 calendar days, then its fallback). Explicit dates are never substituted. Positions defaults to all expiries. CE SELL loads automatically. **Find Best Opportunities** refreshes the selected filters. For one lot, the Income Growth covered-call recommendation and existing Trading Top 3 scorer rank the current profile’s broker-backed candidates, keeping one card per stock and up to two alternatives. The scorer uses executable bid and historical OTM frequency. Research-only cards cannot submit orders. Larger lot selections use the OPT-NCOME risk ranking for up to three stocks. PE retains its five-stock shortlist. Review rechecks identity, price, margin and eligibility. Positions shows executable depth where available. Roll comparisons use equal share quantity and show the gross credit or debit. Confirm the closing fill before considering replacement.

## CE SELL coverage

The current positions section groups open short calls and outstanding sell quantities by underlying across all expiries. Filled units are counted in net positions. Pending buybacks never release shares. Eligible shares exclude unsettled, restricted, pledged and committed equity sales. Remaining lots equal free shares divided by the selected listed lot size, rounded down. The separate lots-within-limits column applies the coverage and order caps. Approval and other execution gates still apply.

A red row reports a current shortfall or a proposed sale exceeding free shares. An existing uncovered stock call blocks new calls across the account until reconciled. An oversized proposal is blocked for that stock. Review and submission repeat the coverage checks, including when holdings have disappeared. Closing and cancellation remain accessible.

## OPT-NCOME cash planning

The display name changed. The tab ID, route and existing profile selections remain unchanged. CE SELL uses eligible shares held in the active account. On PE SELL, enter Shanti, Vikalp and Monika cash under **PE cash** and choose **Save cash**. These are external amounts for the active profile and Kite account. The additive `ops_cash` table stores integer paise. The original Mom balance appears as Shanti without moving any funds or changing the stored amount. No other broker account is read.

The combined plan adds those three amounts, active Kite cash and the last-price value of settled unrestricted LIQUIDCASE units after pending sales. Do not re-enter money already in the broker or the ETF. Open and working PE delivery reservations reduce available planning funds. The overall deficit is the positive difference between delivery reservations and combined funds. At 50% or more of delivery required, the summary flags MANAGE more cash. Missing or ambiguous balances are marked unavailable. PE SELL displays current shorts and unfilled sell quantities across all expiries. Each row shows strike times quantity, counting partial fills only once. The delivery summary excludes the settlement buffer. Broker-only order checks retain it. Proposed puts add full assignment value and charges. PE rows compare the absolute monthly stock move with OTM. Red indicates a move larger than OTM and green indicates a move below half of OTM. Equal boundaries and missing metrics remain neutral. A red warning blocks review and confirmation if either the combined plan or verified cash is insufficient or unverified. Cash is checked again inside the submission reservation. Closing and cancelling remain available. Cash outside Kite and unsold ETFs do not fund execution. There are no automatic sales or transfers.

## Interpretation and remaining work

History uses up to two years of completed daily bars. Non-overlapping windows of the remaining session length separate terminal OTM frequency from high/low touches. Results with fewer than 15 windows are unavailable. The model uses midpoint IV and a 6.5% rate assumption. Neither delta nor an estimated OTM frequency guarantees a profit. Ranking weights are documented in `ce_income.rank`. Missing sector alignment earns zero points. Risk vetoes override scores.

Production requires a trusted source of adjusted-history verification, company events, sector and portfolio evidence, margin deadlines and account-specific delivery authority. Review [NSE individual securities](https://www.nseindia.in/static/products-services/equity-derivatives-individual-securities), [Kite portfolio fields](https://kite.trade/docs/connect/v3/portfolio/) and [Zerodha physical settlement policy](https://support.zerodha.com/category/trading-and-markets/trading-faqs/f-otrading/articles/policy-on-physical-settlement). Do not infer delivery approval from holding shares.

## Live entry and operator configuration

- The running server reads comma-separated profile names from `CE_INCOME_PROFILES`. Empty means no monitored profiles or OPT-NCOME entry authority. The server must be in NORMAL mode with its existing TRADE_LIVE_ENABLED gate explicitly enabled. The selected Kite profile must also have `KITE_CONFIRM_LIVE_ORDER` set to `YES`. No browser field can turn on a server feed or enroll a profile.
- `CE_INCOME_FEED` is an absolute path to an operator-maintained, read-only JSON file outside the repository and upload directories. A trusted upstream publisher must refresh it atomically. No production publisher or broker credentials are supplied here. Never use the test fixture for a real account.
- The outer object is keyed by `Kite:<profile>:<sha256 of Kite user_id>`, followed by the exact NFO trading symbol. The account identifier is computed from the authenticated broker response. Each contract record must match the instrument master (`stock`, `contract`, `token`, `expiry`, `strike`, `side`, `lot`). Use ISO dates, timestamp offsets and INR amounts.
- Required inputs include `source`, `timestamp` (120 seconds), `events_checked_at` (24 hours), `broker_checked_at` (300 seconds), `events_through` covering expiry, `sector`, `max_quantity`, `delivery_margin` for that certified total quantity, and `exit_by` for the earliest applicable broker cutoff. Supply an ISO `earnings` date when known. The publisher must certify `adjusted` for the exact Kite candle series, `settlement`, `corporate_clear`, `events_clear`, `fno_allowed` and `concentration_clear`. The `emergency` flag must be explicitly false. The server checks identity, ages, coverage, deadlines and limits. It cannot independently establish the truth of provider attestations.
- The `market` object requires india_vix, vix_5d_change_pct, nifty_close, nifty_ema20, nifty_ema50 and nifty_rsi. PE also requires all dated company, valuation, sector, stabilization and support fields from `income_cash_policy.assess`. Use `tests/test_ce_live.py` for the synthetic schema. Current broker holdings, quotes, positions, orders, cash and margin are fetched separately.
- Choose a listed contract, review quantity, bid, fees, risk, backing, deadline and margin. Acknowledge the live order and wait ten seconds. Review keys expire after 120 seconds. Confirmation consumes the key once and rechecks account, session, authorization, contract, price protection, coverage, settlement, event, portfolio and monthly risk. Changed terms require a new review. A stop level is a review threshold and does not send a stop order.

## Reservations and monitoring

`ce_reservation.py` shares the INCOME SQLite pending key by broker identity across profiles. `kite_broker_adapter.py` joins the barrier for OPT-NCOME and TRADE. The CSV gateway and CNC sales participate for monitored accounts. The manual INCOME route rechecks funding after reservation. Sales that increase delivery exposure can be blocked until reconciliation. Quantity increases on monitored delivery-sensitive sells require cancellation, reconciliation and a fresh review. Buybacks, cancellations and reductions remain available. Do not remove runtime databases or pending rows during rollback.

`ce_live.watch` runs in a dedicated read-only broker thread with a 30-second wait between passes. No order, rollover or sale is triggered by the worker. It updates `ce_watch`, reports coverage, event, eligibility, margin and deadline alerts on the desk and logs redacted warnings. Heartbeats older than 90 seconds block fresh OPT-NCOME entries. At five remaining exchange sessions review delivery. At two or fewer close through Positions, subject to earlier broker constraints. Verify fills in Orders. The thread stops with the app. Polling cannot make external account changes atomic.

A broker ID is acknowledgement only. Accepted, partial and uncertain orders retain the barrier until terminal status and matching net quantity. A lost OPT-NCOME response can reconcile by its unique server-issued tag. Inconsistent orders, missing history, process interruption or unmatched net changes may require manual broker reconciliation. Never retry or clear a pending record merely because the order book is empty. See [Kite order states](https://kite.trade/docs/connect/v3/orders/). To halt new entries while preserving observation, revoke live approval or publish emergency status. Reconcile first before disabling the worker or rolling back code.

## Verification

- `tests/test_profile_tab_visibility.py` exercises visibility, explicit empty lists, exact order, stale previews, save and restore. `tests/test_kite_profile_tabs.py` checks the unchanged shared default on Monika. Its runtime-importing suite was excluded from isolated checks.
- `tests/test_ce_income.py` injects synthetic instruments, verified evidence, mock Kite reads and temporary databases. Both sides exercise selection, review, one-use confirmation, paper submission, simulated fills, position display data, a paper buyback and a simulated flat position. These are service tests. The separate live-path tests below cover confirmation.
- `tests/test_ce_live.py` exercises the server-rendered review and confirmation with a mock client through the live adapter branch, competing reservations, fills, timeouts, stale data, limit protection, broker deadline changes, external sales, cash shortfalls, monitor polling and the existing close helper. No application import, production database, network access to Kite, live orders or deployment.
- `tests/test_monthly_risk_control.py` seeds the adapter tests in the month the risk engine actually checks. Monthly thresholds are unchanged.
- Offline verification after the OPT-NCOME cash and position update passed 163 tests, including 25 live-path cases using mock Kite. All 14 changed Python sources compiled. The offline confirmation form passed countdown and mandatory acknowledgement checks at 390 and 1440 px. `git diff --check` passed. No real account integration, deployment or production evidence feed was tested.

The expiry and Top 3 checks use mock stock and index instruments, duplicate dates and multiple contracts per underlying. Offline browser verification showed three distinct primary cards without overflow at 390 and 1440 px. No live quotes, broker writes or deployments were used.

The PE view was checked at 390 and 1440 px with synthetic balances and a partially filled sale. Both widths displayed the configured names in order, two obligation rows and the red shortfall message. A cash drop after review blocked the mock submission.

Offline CE SELL browser checks at 1440 and 390 px confirmed that 40 open and 60 pending shares against 80 eligible shares show a red 20-share deficit and zero remaining lots without horizontal overflow.


### OPT-NCOME ownership and CE sizing

- Holdings and ownership preferences uses the selected expiry's lot size and free shares. Shares short is the remainder needed to complete a full lot, zero for exact multiples. Estimated purchase cost is short shares times the displayed NSE CMP divided by 1,000, before fees. Last-session quotes are for display only.
- The default exit floor tracks 110% of CMP at scan and review. Existing positive fixed floors remain fixed. The saved 0-4 lot allowance is per stock, profile and Kite account. Zero excludes the stock. Each saved allowance includes open and pending short call shares across expiries. The active account's delivery, coverage and explicit order limits still apply.
- Find Best Opportunities uses remaining full lots under saved limits. The Income Growth filters still apply. Eligible strikes are ordered by net yield on one lot (net bid premium after estimated charges divided by CMP times shares per lot), with Growth score breaking ties. A scan or saved allowance cannot authorize an order.
- Offline verification covered 78 mock tests and browser checks at 390 and 1440 px. No live orders or deployment.
