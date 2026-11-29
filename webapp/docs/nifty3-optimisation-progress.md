# NIFTY3 optimisation — 29 November 2026

Full request: nifty3-optimisation-request.txt. This upgrade is NOT complete.

## Inspection

Existing domain.py uses 500 points / 2% minimum after the user's preceding change,
not the attachment's historical 1000-point baseline. Preserve that distinction.
Readiness and Black-76 services already exist. submission.py and execution.py
support explicit LIVE entry, hedge-first fills and browser continuation. Automated
NIFTY3 exits, background monitoring, full market-regime evidence, historical option
chain replay and a validated optimised strategy do not exist. GPT readiness is not
connected. Do not claim these requested capabilities already work.

## Completed first milestone: performance diagnostics

- performance.py consumes existing NIFTY strategy fill analytics, filtered to
  NIFTY3-origin records owned by the requested account and mode.
- /nifty3/performance is read-only with respect to trading; no market API calls.
- UI: Strategy performance, refresh diagnostics, monthly/yearly/attribution groups.
- Net expectancy from actual net returns; charges never subtracted twice.
- Closed-trade drawdown, wins/losses, profit factor, cost reconciliation, duplicate
  protection and cleanup trades are included. Unknown capital, slippage, MAE/MFE,
  and historical regimes remain unknown. No equity-curve percentage return is
  invented from summed trade margins.
- New submissions snapshot LEGACY classification, mode, config and available
  entry evidence. Historical rows are not retroactively relabelled.
- Illustrative baseline breakeven: 67.12% before costs; 75.34% with INR300 cost.
  These are arithmetic illustrations, not evidence of achieved performance.

Validation: 16 focused performance/submission tests passed. Rendered JavaScript
passed Node syntax check. Temporary SQLite and synthetic brokers only. No app.py
import, runtime-data modification or live calls. Git status unavailable because
Git could not access the repository parent.

## Next milestones / explicitly unfinished

1. Versioned LEGACY / OPTIMISED research config and separate holding-mode policies.
2. Mandatory market-regime, event/daily-loss and NO TRADE gates.
3. Dynamic delta/expected-move selection with listed symmetric/asymmetric wings.
4. Full account capital reservations, cash commitments, per-lot/basket caps, sizing.
5. Candidate/payoff UI, coordinated exits, monitoring and mode-aware holding limits.
6. Historical data audit and chronological comparative replay, Titan research,
   GPT explanation integration, PAPER validation, then separately approved rollout.

No actual backtest results were supplied or discovered; historical option-chain
data and the source of the reported negative annual returns are still required.
No optimised LIVE mode has been enabled. Existing execution settings are unchanged.

Rollback this milestone: revert performance UI/route/module and entry metadata
addition; preserve all execution ledger and runtime data. No database migration.

## Focused trend adjustment — 29 November 2026
Implemented requested 100-point outward trend adjustment using fresh existing DTV:
bullish moves CE short/hedge higher; bearish moves PE short/hedge lower. Sideways,
missing or expired trend retains configured distances. Minimum OTM and hedge-width
configuration remain; no directional veto is relaxed. Missing exact adjusted short
strike blocks generation. Quotes and margin reload for adjusted symbols; initial
submission regenerates and compares the frozen selection. Existing active orders
are never moved. This is not the full delta/expected-move optimiser requested above.
41 focused trend/domain/submission tests passed; JavaScript syntax passed. No live
broker calls. Optimisation/replay/capital-reservation milestones remain unfinished.
