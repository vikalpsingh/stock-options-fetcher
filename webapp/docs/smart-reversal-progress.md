# Smart RSI / Williams reversal — 18 November 2026

## Delivered: shared daily indicator and screen integration

- `smart_reversal.py`: underlying raw OHLC, completed exchange sessions only,
  100-bar warm-up, Wilder RSI14 and Williams %R14. Flat RSI is 50; zero Williams
  range is unavailable. No future pivots, no incomplete daily bar admission.
- Five-bar RSI extreme lookback and three-bar Williams crossing validity. CE
  requires weakening RSI after 70 and a crossing below -20; PE is symmetric at
  30/-80. This is DAILY WATCH evidence only, never GREEN/order permission.
- Shared compact UI: Williams value/zone, RSI, CE/PE watch state, source, timeframe,
  candle timestamp and explanation. %R is the -100 to 0 oscillator, not a return.
- DHAN stock list: added to existing price-zone cell, no extra wide table column.
  Uses existing cached Yahoo underlying OHLC, not adjusted closes mixed with raw
  highs/lows. Existing DMA fetch now includes the indicator snapshot. Rows with
  no snapshot may fetch through the existing cache; no new broker/order adapter.
- TRADE technical view: Williams row and shared snapshot in existing technical
  evidence. Directional context includes the same snapshot from Kite daily bars.
- AgenticDhan: candidate evidence and panel use that same stock snapshot. Smart
  Entry remains dry-run and automatic entries remain disabled.

Files: new `smart_reversal.py`, `tests/test_smart_reversal.py`; focused changes in
`app.py`, `trade_directional.py`, `agentic_dhan_smart_market.py` and
`agentic_dhan_smart_ui.py`. No runtime settings/DB changes, no deployment.

Validation: 41 focused tests passed (new indicator tests + existing Smart Entry
tests), and five changed sources compiled without importing app.py. No network or
broker calls in tests. One initial synthetic reversal fixture did not actually
enter overbought; corrected its OHLC range and reran successfully.

## Delivered next milestone: hourly setup and five-minute research confirmation

- `smart_reversal_engine.py`: 100 completed hourly candles, session-aligned full
  hours only, RSI extreme/reversal, Williams crossing valid for three bars,
  prior 20-hour price reference within 0.5 prior ATR, rejection/recovery,
  fresh daily provenance, five-minute structure/VWAP and breadth confirmation.
- Explicit weighted research score (15/20/25/15/15/10). Every mandatory existing
  Smart Entry risk gate remains independent of score. DTV BLOCK wins over score.
  CONFIRMED means research setup only; wider Smart Entry rechecks ADX, volatility,
  quote freshness and other controls before even a dry-run READY decision.
- Added disabled-by-default `smart_reversal_enabled` profile configuration in
  existing Kite Setup Smart Entry research controls. Config is passed through
  the existing worker/market collection; hourly data is fetched only when enabled.
  `smart_entry_dry_run` remains forced true; this creates no order path.
- `smart_reversal_charts.py`: reusable expandable price/RSI/Williams panels,
  Daily/60-minute/5-minute choices and 1/3/6-month available-history selector.
  Agentic shows collected hourly/five-minute history when enabled; TRADE shows
  daily history. Missing timeframe history is explicitly unavailable. IST labels,
  linked ranges, threshold lines, escaped payloads; no fabricated entry markers.
  Browser visual verification has not been performed.
- Updated Agentic config, market collector, worker, decision gate and existing UI;
  retained existing daily DHAN and TRADE displays. No runtime DB/settings changes.

Validation: 65 focused tests passed on 18 November 2026 using
`tests/test_smart_reversal_engine.py`, `tests/test_smart_reversal.py`,
`tests/test_smart_reversal_charts.py`, `tests/test_agentic_dhan_smart_entry.py`,
`tests/test_agentic_dhan_entry_worker.py`. Ten changed modules compiled without
importing app.py; chart JavaScript passed `node --check`. Tests use synthetic data
and mocked services; no broker orders or network calls were made.

Initial hourly fixture incorrectly included regular hours on a special-session
holiday; fixed fixture to use regular-session days. Final tests passed. Git status
in this environment currently fails with `cannot change to
C:/Coding/NSE/stock-options-fetcher`; no git mutation attempted.

## Explicitly unfinished — not production-ready

- DHAN hourly/5-minute setup integration and execution-ticket confirmation;
  current DHAN display remains daily WATCH evidence only.
- All-account quantity/exposure allocations, per-symbol cooldown and completed
  Smart Entry event/portfolio/closing handoff certification. Missing evidence
  still blocks entries; this milestone does not certify those integrations.
- SRE-specific approved execution activation, UI browser verification and
  three-year point-in-time option replay/backtests. No backtested performance
  or live execution readiness is claimed. Actual historical data is required.
- Threshold configuration beyond the initial documented research defaults.

Rollback: disable the Smart Reversal research checkbox (default off), or revert
only these code additions. Preserve runtime databases and saved settings. This
feature creates no orders or migrations.


## 19 November 2026 — durable entry cooldown and account-scope validation

Implemented the next risk milestone without changing order placement:
- AgentRepository.entry_cooldown reads existing positions and intents, scoped by
  account and PAPER/LIVE mode. Unresolved ownership blocks entry across restart.
  Any entry on the same IST date blocks another strategy, even after closure.
  This initial account-wide policy is stricter than per-symbol cooldown. Invalid
  or future timestamps fail closed. Scan history does not create fictitious entries.
- Smart Entry invokes this check before constructing a broker adapter. This is a
  read-only research gate, not an atomic authorization to submit a new order.
  Existing execution intent reservation remains the submission concurrency control.
- portfolio_scope_check validates explicit required-account coverage, fresh LIVE
  snapshots and per-account allocation reconciliation. Duplicate/missing accounts,
  stale snapshots and PAPER evidence cannot certify real portfolio exposure.
  Accounts are never netted against one another.
- TradeAgentAdapter requires both local and complete-scope portfolio checks.
  A missing portfolio_scope provider now explicitly blocks the correlation gate;
  it cannot silently certify only one account as the complete portfolio.

Validation: 42 tests passed (cooldown, Smart Entry and entry worker); 25 tests
passed (scope, entry context, adapter and cooldown; overlapping tests included).
Four changed modules compiled without importing app.py. Temporary databases and
mocked/synthetic data only. No live broker calls or runtime data changes.
Git status remains unavailable: cannot change to parent repository path.

Remaining: connect an authoritative configured-account snapshot provider; finish
DHAN intraday/ticket integration; implement and certify closing coordinator handoff;
point-in-time historical replay with real option quote/cost data; browser validation.
Automatic entry stays forced dry-run. No complete-engine or live-readiness claim.


## 19 November 2026 — DHAN intraday review integration

- Added `dhan_reversal.py`, a read-only collector/panel using existing Kite history,
  DTV, hourly reversal and five-minute confirmation services. It validates the
  selected NSE equity identity and uses stock volume, never option premiums.
- Explicit DHAN evaluation builds intraday evidence alongside the existing pair
  preview. The selected-pair modal displays hourly RSI/Williams/score, five-minute
  VWAP/structure/opening-range and 15-minute confirmation, ADX and shared charts.
  Evidence is bound to underlying and CE/PE side. Older than 60 seconds displays
  STALE and asks for reevaluation. Rendering makes no broker calls.
- Existing DHAN execution controls are unchanged. Missing breadth/portfolio/risk
  certification remains unverified; research evidence is not order permission.
  No automatic entries or new broker mutation path. API exception details are
  sanitized to exception class only.
- Focused validation: 31 tests passed (DHAN collector/panel plus shared reversal
  engine/indicator/chart tests), including both sides, DTV blocks, instrument
  identity, stale evidence and escaped output. app.py and new module compiled
  without importing app.py. Browser visual QA remains outstanding.
- No runtime database/settings edits, live orders or deployment. Existing git
  status failure persists (parent repository path unavailable).

Remaining overall engine work: account snapshot provider wiring, certified
closing handoff, historical option replay and browser validation. DHAN intraday
review display is now integrated; automatic entry remains disabled.
