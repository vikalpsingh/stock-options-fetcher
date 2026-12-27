# NIFTY+ chart desk

## Daily workflow

1. Open TRADE in PAPER. Verify the account, quote time, expiry and lots. A saved PE or CE preference opens that side. A new profile starts with the balanced condor and a 55% target based on maximum profit after estimated costs.
2. Choose Generate best basket or explicitly generate a balanced condor. Fit basket shows both wings. Focus candles restores the price view. Watch levels and expiry shading describe different horizons. Neither is a live exit price.
3. Check MARKET RISK for direction, constituent coverage, existing index exposure and pending orders. NO TRADE can coexist with a research preview. Rebalancing or moving a wing only requests a new calculation.
4. Verify the selected legs, net target, worst stage, loss, margin and blockers. A fixed target above the maximum net credit is infeasible. Review and acknowledge the ticket separately. Settings & help contains scheduled checks and simulation controls.
5. In POSITIONS select the intended basket, verify its identifier and quantities, and review closure. Check HISTORY after completion. If fills are uncertain, reconcile them in Kite before retrying. Never infer ownership from an offsetting net quantity.

## Implementation map

| Area | Files under banknifty/ |
| --- | --- |
| Navigation, chart and controls | ui.py, plus.js, plus.css, workspace.js, panel.js, status.js |
| Shared tickets, settings and movement controls | desk.js, checks.js, strategy.js, guide.js |
| Data, scoring and exposure | service.py, market.py, movement.py, edge.py |
| Targets, allowed widths and basket data | engine.py, strategy.py, index_spec.py, journal.py |

The desk reuses the BANKNIFTY chart, existing index-specific market and option services, status exposure checks, risk calculation, PAPER and LIVE journals, execution coordinator and scheduler. No database migration or automatic profile conversion is required. Daily candles are cached by desk, account and completed session. Intraday NIFTY watch levels still require a fresh spot quote.

New studies start at two years, ten trading sessions and P90. Expiry mode requires verified sessions. Historical frequencies and the experimental edge score are descriptive. They have no walk-forward validation. Missing evidence is not a trade approval.

## Verification and limits

The isolated tests in tests/test_nifty_plus.py, tests/test_banknifty_movement.py, tests/test_banknifty_workspace.py and tests/test_banknifty_browser.py use local fixtures. Browser drivers include tests/test_banknifty_browser.cjs and tests/scheduled_paper.cjs. The supplied text figures exercise feasibility, not full PDF replay. Browser screenshots show synthetic prices and fills.

LIVE still needs an enabled profile, valid broker session, fresh market and chain data, verified expiry, permissions, confirmed ownership, available funds, passing risk and execution checks and explicit user confirmation. Existing lot and OTM limits remain in force. This change does not enable automatic trading or relax partial-fill recovery. Unresolved or shared positions can still block execution.

Further work includes independent recovery after interrupted orders, external trade import and allocation, historical option MTM and IV series, event and volume-profile inputs, expanded background monitoring, performance calibration and walk-forward testing. No inferred hedge allocation or directional override is used to pass LIVE checks.
