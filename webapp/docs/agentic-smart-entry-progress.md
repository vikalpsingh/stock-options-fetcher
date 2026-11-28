# AgenticDhan Smart Entry — dry-run milestone, 2026-11-16

## Status

**Not complete; not ready for automatic PAPER or LIVE entry.** Fixed 10:00
submission has been removed from the scheduled entry worker. Existing pending
PAPER entries still use their established fill-confirmed recovery path. Existing
PAPER position exits remain unchanged. No production settings or runtime DBs were
modified during implementation.

## Implemented

- Disabled-by-default profile setting and forced dry-run mode. Kite Setup exposes
  enable, first/last evaluation times, minimum score, 1–5 holding days and 10%
  capital target. START/STOP remains at the top of AgenticDhan.
- IST phases and durable per-account five-minute scan buckets using existing
  `agentic_dhan_scans`. No new schema, no copied fills, no broker mutation path.
- Existing TRADE eligible candidates and review service; read-only historical
  transport and Wilder ADX/DMI reused without modifying shared indicator logic.
- Equity completed 5-minute candles, actual-volume session VWAP, first 15-minute
  opening range, two-candle price structure, complete 15-minute trend comparison,
  sector-constituent breadth with timestamps and coverage. Index volume is not
  invented. A missing/gapped candle series fails closed.
- Mandatory explicit risk evidence, fresh quotes/breadth, opposing momentum veto,
  weighted 30/25/20/15/10 research score and minimum 80. Every gate must pass,
  regardless of score. Default breadth .60/.40, minimum coverage .80; quote age
  15 seconds. Scores are not probabilities.
- Compact monitor and intraday chart using the existing Lightweight Charts
  library/version. Price, VWAP, OR levels and **research**, not fill, marker.
- Target feasibility: attainable net credit must cover margin × target% / 100.
  Default 10% is separate from the older existing-position exit policy; existing
  positions' accounting/closing behaviour was not silently changed.

## Explicitly unfinished / next milestone

1. Shared typed risk evidence bridge: verified contract/hedge allocation, account
   loss-budget headroom (not merely unlocked), capital, correlation, both-leg
   pending orders, bounded slippage and overnight/event horizon checks.
   The manual ticket reports earnings as WARNING when unverified. That cannot
   authorize automation. Unknown fields currently remain blocked.
2. Intraday volatility-vs-daily ATR limit and daily/sector evidence provenance;
   basis-aware NIFTY futures VWAP. NIFTY index candidates currently block without
   volume confirmation. No fabricated index volume or spot/futures comparison.
3. Pre-entry 09:30 calculation/cache stage currently displays WAIT; evidence is
   collected during candidate validation/evaluation from 09:50 onward. Bound/cache
   large scans before enabling a production schedule.
4. Smart Closing service is read-only foundation (`smart_closer_service.py`).
   Verify group registration and coordinated exit worker before opening new
   strategies. Do not route new Smart Entry strategies to the older 1%/2% agent
   exit policy. The `closing_handoff` gate remains unverified.
5. Fresh final approval, durable one-strategy/account/day order intent and
   hedge-first entry activation under the new policy. Existing lower-level
   fill-confirmed execution is retained but is **not called by Smart Entry**.
6. Chart decision history and actual confirmed entry markers once new entries
   exist; do not represent research points as trades.
7. Point-in-time historical candidate/option datasets, replay and chronological
   out-of-sample validation. **No backtest or real-broker dry-run was performed.**
   No claimed P&L, win rate or strategy performance.

## Validation

Focused command (temporary SQLite, mocked broker/data, no app.py import):

```
python -m pytest tests/test_agentic_dhan_smart_entry.py tests/test_agentic_dhan_entry_worker.py tests/test_agentic_dhan_execution.py tests/test_agentic_dhan_scheduler.py tests/test_agentic_dhan.py tests/test_agentic_dhan_trade_adapter.py -q -p no:cacheprovider --basetemp=.codex-test-tmp/smart-entry-dry2 --tb=short
```

**71 passed in 3.19s.** Includes existing partial fills/recovery/exits, missing
gates, opposing bull/bear momentum, incomplete/future candles, stale/future
timestamps, score ranking, target feasibility, restart deduplication and READY
remaining read-only. Earlier run: 68 passed / 1 failed due to an existing UI
assertion for the LIVE-disabled notice; restored explicit notice and reran.

## Files

New: `agentic_dhan_smart_entry.py`, `agentic_dhan_smart_market.py`,
`agentic_dhan_smart_worker.py`, `agentic_dhan_smart_ui.py`,
`tests/test_agentic_dhan_smart_entry.py` and this checkpoint.
Updated: `agentic_dhan_entry_worker.py`, `agentic_dhan_config.py`,
`agentic_dhan_ui.py`, `tests/test_agentic_dhan_entry_worker.py`.

## Deployment / rollback

No deployment performed. Feature remains disabled on existing profiles. Deploy
only as research mode; keep global and profile scheduler controls explicit.
To stop research use STOP scheduler or disable Smart Entry in Kite Setup (saving
also stops entry). If existing positions require PAPER monitoring, retain/restart
the independent monitor. Preserve SQLite/config files and all pending intents.
Rollback code to the previously deployed SHA only after disabling entry: older
code contains the fixed 10:00 submission path. Never restore runtime DB backups
over newer fills or delete scan/intent records to force a retry.


## Step 1A — verified risk evidence bridge (2026-11-16)

Implemented the first part of unfinished item 1. New `agentic_dhan_smart_risk.py`
verifies unique NFO instrument identity, underlying, same expiry/type, correct
hedge strike, actual lot/tick metadata, equal quantities, BUY-first LIMIT payloads.
It reuses `protective_contracts`; a planned new hedge is not a fill allocation.
The existing protected execution service must still verify actual fills.

The bound TRADE adapter now reads the NFO master, quotes and full broker order
snapshot. Any nonterminal/unknown-status order for either contract blocks the
pending-order gate, regardless of side/product. Missing reads remain blocked.
Full selected quantity must have executable depth, uncrossed prices, <=2% spread,
and a tick-valid marketable LIMIT within 1% of best price. These are conservative
Smart Entry-only initial limits; manual TRADE policy is unchanged.

Margin uses max(initial, final) and must fit broker available funds and configured
capital. Executable credit/max loss include the existing cost reserve. Account
monthly-budget headroom must cover that loss, with matching account/month, a
snapshot <=5 minutes old, GREEN state, no hard lock, and supported booked-ledger
source plus today's position-snapshot source. Missing data/AMBER/ORANGE remain
blocked pending explicit sizing policy. A read-only SQLite lookup reuses the
existing monthly ledger; it does not recalculate accounting or create a DB.
This does NOT certify aggregate exposure or charge precision.

Files: new `agentic_dhan_smart_risk.py`, `tests/test_agentic_dhan_smart_risk.py`;
updated `agentic_dhan_trade_adapter.py`, `agentic_dhan_smart_market.py`,
`agentic_dhan_smart_entry.py`, plus focused adapter wiring in `app.py`.
Manual warnings no longer grant the corresponding Smart Entry gates. Reasons
are shown through the existing monitor decision list.

Validation: 57 focused tests passed (risk bridge + smart decision + entry worker
+ adapter). Added account-bound read-only adapter test: 20 risk-bridge tests
passed in the final targeted run. Only mocked broker objects and temporary DBs.
No live orders, runtime settings/DB changes, or deployment.

Next: finish item 1B — verified holding-period event/earnings evidence and
portfolio/correlated exposure with quantity allocations. Then item 2 (volatility,
futures basis), item 3 (preparation/cache), item 4 (closing handoff), and finally
entry activation/replay validation. Smart Entry remains forced dry-run and
cannot place an order; do not mark all of item 1 complete.


## Step 1B / item 2 progress — 2026-11-16

Implemented `agentic_dhan_entry_context.py`:
- Holding end counts 1–5 actual exchange trading days using existing calendar;
  unknown schedules block. Expiry at/before planned exit blocks stock settlement
  risk. Event evidence must cover the entire calendar interval (including weekends),
  identify the symbol/source, be verified/fresh, and cover earnings AND restricted
  events. Malformed relevant dates, stale/incomplete coverage or events inside
  the interval block. An empty result without certified coverage never passes.
- Allocation checks reuse `allocate_nifty_positions` and `reconcile_nifty_positions`.
  Separate underlying buckets prevent cross-stock hedge matching. Duplicate fill
  allocations, cross-account evidence, broker net mismatch, residual unallocated
  quantities and pending protective SELL orders block. Conservatively block any
  same-underlying or same-sector exposure; unknown sectors also block. This is
  a conservative concentration rule, NOT an estimated correlation coefficient.
- Read existing strategy allocations through a read-only subclass of the existing
  ledger repository. No schema initialization or writes. Research compares actual
  LIVE broker positions with LIVE recorded allocations, never simulated quantities.
  TRADE-only legacy records not represented in this ledger remain unmatched;
  they are not guessed or ignored.
- Bound adapter fetches positions and applies gates; app wiring supplies allocations.

Item 2 calculation added in `agentic_dhan_smart_market.py`:
- Session range greater than 1.5 prior completed daily ATR blocks; missing/stale
  daily provenance blocks. Threshold is conservative research policy, not backtested.
- NIFTY candidate uses actual spot structure and traded futures volume. Select
  liquid fresh futures among the first two non-expired contracts; require aligned
  completed timestamps. Plot futures VWAP minus contemporaneous futures/spot basis;
  comparison is algebraically futures price vs futures VWAP, never spot directly
  vs futures VWAP. Index volume is not invented. Missing futures blocks.
- UI shows planned exit date, volatility gate and VWAP source.

Tests: 76 focused tests passed in 0.98s (context, risk, smart decision, worker and
adapter). Fixtures cover weekend/holiday horizon, restricted events on weekend,
unknown earnings dates, duplicate/unallocated/cross-account quantities, sector
concentration, missing/future candles, futures basis with absent spot volume and
volatility spike. No broker calls or runtime DB changes during testing.

**Do not mark item 1 complete.** Existing event lookup does not establish full
restricted-event coverage; the production context currently supplies no certified
`event_evidence` feed, so the event gate remains blocked. A trusted coverage adapter
is still required. Account-wide TRADE ledger allocation normalization and quantitative
correlation/exposure budgets also remain outstanding. NIFTY breadth/sector coverage
still needs a verified constituent source; the basis calculation alone cannot allow
NIFTY entry. Futures contract-selection integration needs a dedicated mocked test.

Next milestones remain: verified source integrations above, then preparation/cache,
closing handoff, and point-in-time replay/activation validation. Closing coordinator
remains foundation-only; Smart Entry is forced dry-run with no submission path.
No entry activation, backtest-performance claim, deployment or production setting
change. Preserve the disabled feature flag and all runtime ledgers on rollback.


## Workflow UI — 18 November 2026

Reorganized AgenticDhan as Smart Entry → Take position → Monitor → Close.
New presentation module `agentic_dhan_workflow_ui.py`; updated renderers and the
AgenticDhan GET handler only. One top-level scheduler Start/Stop area, stage anchor
navigation, explicit research-only/entry-disabled state, account-scoped PAPER
position rows, short-first close sequence, expandable indicators/diagnostics and
closed records. Existing PAPER exit targets are labelled separately from Smart
Entry's proposed capital target. No automatic entry, order/risk policy or scheduler
semantics changed. The page labels recorded position states as potentially stale
and does not fabricate P&L or broker-confirmed completion.

Validation: 53 focused existing tests passed; static rendered HTML checks passed
for all four stage anchors, unique IDs, account isolation and four existing POST
controls. Four changed Python sources compiled without importing app.py. No browser
visual test (Playwright unavailable), no live API calls, no runtime DB edits or deploy.
