# BANKNIFTY Smart Basket V6

## Operator workflow

1. Start in PAPER. Select or generate a spread or iron condor in TRADE. The generator retains its research and ranking rules. The selected standard basket requests a fresh strict LIMIT preview. Check the profile, expiry, lots and quantities.
2. Inspect OTM distance, minimum net profit, available margin and maximum loss. Open Execution Safety for the underlying checks. A missing price or failed preview is not an approval. Research prices are indicative. TEST KITE CONNECTIVITY is read-only and does not start a countdown.
3. Review the basket. Confirm the mode and risk, then start the countdown. Cancel before zero to withdraw the review. A hidden tab stops an in-progress countdown. **After submission closing the dialog does not cancel broker orders.** Verify each order in Kite if an acknowledgement is uncertain.
4. Working orders remain LIMIT orders. Review proposed changes together, deselect rows as needed, then confirm once or keep prices. Modifications are individual requests and may succeed separately. No replacement orders are created by repricing. In POSITIONS use Review pending orders to return to a working basket.
5. If stopped, check filled and outstanding quantities. Cancel pending entry orders withdraws entry consent and requests cancellation of owned working entries only. It leaves fills open. Close entire basket is a separate reviewed action that cancels conflicting entries, buys back shorts, verifies fills and only then sells hedges. Use Review pending exit LIMITs for an outstanding manual whole-basket exit. Check HISTORY after completion.

## Impact map

| Phase | Files in banknifty/ | Existing behavior reused and changes |
| --- | --- | --- |
| A | ui.py, desk.js, quick.js, quick.py, service.py | Existing page, selected contracts and account-scoped dispatcher. Four checks and read-only connectivity probe. |
| B | engine.py, service.py, quick.py, quick.js, journal.py, live.py | Current deterministic payoff, costs and capital checks. Tick rounding, prefix funding, versioned review and server countdown validation. |
| C | live.py, quick.py, journal.py | Existing KiteBrokerAdapter, trade_protected_execution, statement of fills and ownership checks. Captures approval limits, fill cash flows and timing observations. |
| D | reprice.py, desk.js | Existing price-only modification intent and version checks. One visible proposal, row selection, refresh and per-order reconciliation. |
| E | quick.py, live.py, service.py, wing.py | Existing recovery and cancellation routines. Persistent entry stop plus independently confirmed cancellation. |
| F | desk.js, live.py, reprice.py | Existing whole-basket close and executable liquidation depth. Adds review for working manual exit prices. |
| G | tests/test_banknifty_quick.py, test_banknifty.py, test_banknifty_live.py, test_banknifty_browser.py, test_banknifty_browser.cjs, scheduled_paper.cjs | Synthetic instruments and broker, temporary SQLite databases and local browser. |

No schema migration. New fields live in the existing versioned basket JSON. The existing state machine remains authoritative. Countdown, withdrawal, entry stop and amendment intent are persisted alongside its states. Existing orders are not migrated into V6. The explicitly acknowledged optimized sequential path retains its previous reviewed fixed limits. NIFTY+ keeps its existing ticket and pricing policy.

The app's existing POST dispatcher accepts BANKNIFTY actions connectivity, countdown, cancel-countdown and cancel-entry. Preview accepts quick for strict preview. Standard review enforces strict pricing server-side. Modify supports selected order IDs and detects manual exit stages. Existing profile, same-origin, broker permission and server risk checks continue to apply.

## Configuration and safeguards

These server defaults are local policy choices. No production settings were written.

| Setting | Default | Scope |
| --- | --- | --- |
| BN_ENTRY_SECONDS | 75 | Entry deadline from consent, bounded to 1–90 seconds |
| BN_HEDGE_SECONDS | 60 | Conservative hedge-only deadline from consent, bounded to 1–90 seconds |
| BN_MAX_CREDIT_DROP_INR | 0 | Maximum deterioration from reviewed net credit. Existing stricter price, risk and margin limits still apply |
| BN_PARTIAL_RISK_INR | 25000 | Additional total stage ceiling. Per-lot, side, portfolio and account limits can reduce this |

Short OTM uses signed distance from spot and the current strategy or wing minimum through 8%. Estimated costs use the existing combined fee reserve and slippage exactly once. A configured exit debit increases the required credit. BUY prices round half up to the nearest tick. SELL prices round 101% of option LTP up to a tick. Each planned prefix uses the higher initial or final broker margin, including a separate cash check for outstanding protection. Rechecking working orders can conservatively reserve funds twice. The app does not borrow pledged collateral as premium cash.

## Verification and limitations

Mocked tests cover strict tick rounding, target feasibility, funding, four gates, withdrawal, changing prices, partial fills, uncertain writes, multiple modifications, selected rows, stale proposals, timeout, cancellation, short-first exit, exit repricing and journal history. The browser flow uses a local synthetic Kite client even on screens marked LIVE TEST. No production auth, live fills, production scheduler or exchange access was validated.

- The existing server recovery worker and scheduler must both be configured for unattended entry reconciliation. When the profile worker is disabled the scheduler services authorized background exits only. No new WebSocket consumer was added. Browser monitoring uses a five-second interval and interactive proposals use a separate ten-second interval. Busy requests can defer a cycle. No guarantee of continuous recovery through a server outage.
- Reconciliation timing is observed timing. Ledger metrics include hedge, short and completion observations, partial fills, rejections, cancellations, changes and credit drift. P&L includes estimated charges. Actual fee reconciliation and a marketable-limit comparison are outstanding. There is no automatic switch to marketable entries.
- Connectivity success is distinct from LIVE permission. A valid bound account, enabled deployment, current approvals, exchange session, verified contracts, acceptable depth, cash, shared exposure and risk, and explicit human confirmation are still required. Do not retry uncertain broker writes. Reconcile orders, trades and allocations before recovery.
- Kite margin estimates are not guaranteed fills or guarantees of future funding. Collateral and utilised debits are shown when supplied. The partial-fill refresh reserves a full original lot on a partly filled leg and runs once per observed change. Fills between polls can be grouped. Exact per-order commitment attribution and a broker update stream remain outstanding. A timeout is a stop on new submissions, never proof that working orders are cancelled.


### Test record

| Scope | Executed checks | Result |
| --- | --- | --- |
| A–E | test_banknifty.py, test_banknifty_live.py, test_banknifty_quick.py and test_nifty_plus.py | 104 passed together before the two additional partial-funding and manual exit repricing cases |
| D–F | V6 including both additional cases, modification, lifecycle, partial, wing and manual-close tests | 22 passed on the focused rerun, including overlapping cases |
| G | test_nifty_v2_execution_boundary.py, test_nifty3_execution.py, test_nifty3_capital.py, test_nifty3_submission.py, test_nifty3_review.py, test_banknifty_workspace.py, test_banknifty_movement.py | 66 passed |
| G | test_banknifty_browser.py scheduled PAPER on both indices, NIFTY+ condor round trip and approval-to-condor browser scenario | Four passed in separate runs |
| G | In-memory Python compilation, Node syntax checks and git diff whitespace check | Passed |

These are focused test runs with overlap. No assertion of full-suite coverage or live exchange readiness is implied.
