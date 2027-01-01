# NIFTY-HCredit

Enable NIFTY-HCredit in the selected profile's visible tabs in Kite Setup. Open /nifty-hcredit. Every page load starts in PAPER. Refresh defaults to 60 seconds. Browser settings and the selected contracts are scoped by profile. Approvals and execution records are stored on the server.

## Workflow

1. Check the calendar and trading-session counts for a listed expiry. Monthly identification uses a matching listed NIFTY future. When the master lacks that evidence, use Manual to pick a listed date. The default target is 21 calendar days and the screen excludes 20 DTE or less.
2. Compare the equilibrium fly, configurable condor, wide condor and strictly out-of-the-money condor. Custom takes two short strikes plus the selected hedge width. AUTO only recommends. A previously selected basket whose centre moved stays marked while its contracts are available and needs a fresh selection for entry.
3. Select a basket. Check the expiry payoff, standalone wing limits, worst stage, P90 stress and cash margin. Margin calls estimate every prefix of the hedge-first sequence. Review and entry recalculate independently. Six, eight and ten lots are research sizes.
4. TEST verifies the read-only Kite session, previews margin and rehearses entry, amendment and exit with the in-memory broker. Closed sessions can supply indicative marks without executable payloads. PAPER uses a separate journal and simulated fills.
5. LIVE requires the existing NIFTY+ permission, index permissions, approved account binding, shared daily approval, recovery worker and scheduler. Disable the separate NIFTY+ LIVE TEST before LIVE entry here. Switching to LIVE alone submits nothing. Review the four tick-rounded option LTP limits and explicitly start the cancellable countdown. Changing prices can invalidate the review. Reconcile uncertain responses before further action.
6. In Active positions choose Close entire basket to review a manual exit. LIVE submits short buybacks first and retains hedges until short fills reconcile. A working order stays at the broker until filled or confirmed cancelled. Review proposed changes on the page. No automatic entry chasing.
7. Automatic exits start disarmed. Select profit, loss or time per basket and confirm. The server scheduler uses executable depth and estimated costs. Time means the configured holding period or eight calendar DTE. Monitoring needs a valid session and a running server. The trigger is not a guaranteed price. Automatic exits use visible depth with zero extra ticks, zero automatic price retries and a 60-second intervention warning. Check outstanding orders in Kite whenever a warning appears.

## Research data

Use JSON with the sessions, schedules and samples structure in BNF_HCREDIT_EXPECTANCY.md. For this page each sample needs a NIFTY chain with underlying set to NIFTY and the exact matched symbols in BUY PE, SELL PE, BUY CE, SELL CE order. Supply strategy as Fly, Condor, Wide or Spot and width as 200, 300, 400, 500 or 600. Include the decision-time spot, regime, chain, calendar checks, margin and dated exit depth. See test_research in tests/test_nifty_hcredit.py. Supply comparable samples for each width and strategy. Holding and target comparisons use the same observation path. Missing intraday observations can conceal earlier stops. The replay does not prove live performance.

The closed trade view uses the existing journal's recent trade window. Costs are estimates, including the execution reserve. Reconcile actual broker charges against contract notes.

