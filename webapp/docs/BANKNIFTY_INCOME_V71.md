# BANKNIFTY income research and test execution

## Desk flow

1. Open BANKNIFTY in PAPER. Choose an expiry, lots and strategy limits. Balanced is the initial research preference. Compare all modes to see candidates from the same market snapshot.
2. Check the two short strikes, widths, joint historical no-touch rate, credit, peak funding and worst stage. Expand the stress and historical evidence. NO TRADE means the search did not verify an eligible candidate. Changing the monthly objective cannot qualify a trade.
3. Select a basket to refresh the chart and ticket. Review OTM, net profit, margin and maximum loss. Expand Execution Safety to diagnose failures. Changed settings, missing evidence or a changed market can require a new search.
4. Run the full TEST setup to rehearse a countdown, simulated hedge fills, protected sells, pending price review and short-first exit. Quote-driven and deterministic tick scenarios are separate. TEST orders, fills and P&L never represent broker activity. No real order is needed to test a rejection.
5. For regular execution use the existing V6 review, explicit acknowledgement and cancellable countdown. Selecting a research result does not authorize an order. LIVE requires separate account approvals and fresh broker checks. Monitor the owned basket in positions. Verify outstanding orders and remaining exposure before considering a close complete.

## How the comparison works

Balanced requires 80% joint no-touch. Conservative requires 90% or 95%. Opportunity displays the observed value and supports an optional minimum. Each historical window must avoid both short strikes. Touching a strike counts as a breach. Default history is two years with a ten-session horizon. The purged walk-forward report tests underlying price paths only. It cannot establish historical option returns, transaction costs or execution quality.

The four score inputs are joint coverage, profit divided by profit plus loss, profit divided by profit plus margin, and the mean of spread quality and stress protection. Spread quality falls to zero at the spread limit. Stress protection uses modeled expiry loss divided by that loss plus worst stress loss. Inputs are scaled to 100. Weights are editable and must sum to 100 per mode. A score is a ranking within a mode, never a win probability.

The shared search uses independent wings and checks a shortlist of up to six distinct candidates against staged broker margin. Winners are best among verified candidates. A broader search could find other qualifying baskets. Estimated immediate exit uses the opposite top-of-book with sufficient displayed size and the modeled cost reserve once. Stress and exit estimates do not guarantee fills.

## Code impact

- banknifty/income.py, strategy.py, condor.py and service.py extend the shared scan with best_fit and bind income_id to account, contracts, session and policy. engine.py and quick.py report final and peak margin from the same prefix checks.
- banknifty/income.js, income.css, desk.js, workspace.js, quick.js and ui.py present the comparison, chart, review and monthly plan. journal.py and live.py retain mode evidence. HISTORY groups recorded trades by mode. Monthly closed net is scoped to the desk and execution book. Summed entry margins are indicative.
- app.py and service.py handle BANKNIFTY income-settings and dry-run requests. dry_run.py, dry_broker.py, dry_run.js and trade_protected_execution.py isolate TEST through a read-only broker boundary, a simulated adapter and versioned updates. No automatic transfer to PAPER or LIVE.
- SQLite creates banknifty_income_picks and banknifty_dry_runs on demand. Research preferences use a separate versioned key in banknifty_preferences. Existing trades require no backfill. Keep normal database backups. No deployment or background trading change is required for tests.

## Verification

Use tests/test_banknifty_income.py and tests/test_banknifty_dry_run.py for deterministic checks and tests/test_banknifty_browser.py for the local broker-double UI flow. Browser fixtures include simulated LIVE labels. Never point these tests at a real broker or runtime database.

