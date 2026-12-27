# BANKNIFTY chart desk

## Operator flow

1. Choose the profile and check the mode. PAPER is the default. Open TRADE and check the session, direction and quote time.
2. Review the initial scan or select the expiry, strategy and lot count and click **Generate best basket**. Choose **Focus candles** to inspect the underlying, then **Fit strikes** to restore the strike range. Chart actions never send orders.
3. Inspect expiry and intermediate losses, hedge widths, quantity, funding, target and any blockers. Use **Review & place basket** only when enabled. Review the refreshed ticket and confirm explicitly after the countdown.
4. Under **Positions**, select the managed basket by ID. Use **View on chart** or review the whole basket or wing close. Check quantities, estimated prices and outstanding orders. Confirm once and verify fills. Expiry-wide broker closure is a separate workflow.
5. Use **History** in the chosen mode for realized results after estimated costs. Use **Settings** for simulations, logs, scheduled checks and diagnostics.

## Defaults and interpretation

New BANKNIFTY profiles start with Balanced, one lot, 4% OTM, AUTO widths, a ₹7,000 net target per lot and a two-year P90 study over ten sessions. Saved profile values take priority on load. The expiry horizon requires a verified calendar. A study can show overlapping windows. No-touch, historical settlement coverage, modeled expiry POP and realized wins measure different things.

Exposure checks compare open LIVE allocations with signed Kite quantities by product, side and expiry. Net short quantity differs from missing farther-OTM protection. The latter uses each long unit once. Matching amounts cannot establish legal or exclusive ownership. Reconcile discrepancies before acting.

The rule score is descriptive. No production settings or trading permissions are changed by it. The Python scoring function accepts bank_edge_weights and bank_edge_thresholds in its config dictionary. It gives no points for unverified events or missing out-of-sample expectancy. There is no new settings persistence for those two keys. Existing server gates control eligibility. The AUTO search still prioritizes premium among candidates passing its checks.

## Implementation

- Navigation, chart and review use banknifty/ui.py, workspace.js, workspace.css, panel.js, desk.js, strategy.js, guide.js, setup_test.js and chart_ui.py at the webapp root.
- Market evidence and research use banknifty/market.py, chart.py, market_risk.py, market_risk.html, market_risk.js, movement.py, condor.py, edge.py and service.py.
- Position diagnostics and performance use banknifty/status.py, status.js and journal.py. Existing account-scoped journals, the protected execution coordinator, staged checks, server monitoring and Kite adapter are reused. No database migration.
- Tests use tests/test_banknifty_browser.cjs, scheduled_paper.cjs, test_banknifty_workspace.py, test_banknifty_movement.py, test_banknifty_live.py and test_banknifty_market_risk.py. Browser checks use synthetic data and isolated storage. The interactive chart run uses the locally installed 5.0.9 chart library.

## Boundaries

LIVE requires the existing Kite Setup authorization, matching profile, valid session and quotes, sufficient margin and risk capacity, verified coverage, approvals and explicit confirmation. No change to live order sequencing or scheduler authorization. Optimized serial entry still needs an open browser for continuation. Active external exits have their own continuation requirements.

Same-symbol quantities can be compared in the ledger report. Shared LIVE contract ownership still blocks independent execution when ambiguous. No external position import, automatic repair, new exit automation, persistent observed MTM series, volume profile, historical IV and weighted breadth panels, or calibrated walk-forward performance model was added. Missing weight or event evidence stays unavailable. No live-account verification or deployment was performed.
