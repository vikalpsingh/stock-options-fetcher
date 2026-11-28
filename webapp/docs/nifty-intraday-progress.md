# NIFTY intraday basket manager — implementation checkpoint

## Continuation: UI controls and dry-run scheduler wiring

**Monitoring is now wired; execution is still NOT connected.** The earlier
foundation-only statement below describes the prior milestone.

- `intraday_ui.py`: compact card on NIFTY, profile-specific target/scaling/timing
  settings, allowed default lots bounded by the existing maximum, Start/Stop dry-run
  monitor, Check now, market/timing status, heartbeat and owned setup table.
  No LIVE activation or automatic entry switch is exposed. All controls explicitly
  say no orders are sent. Configuration changes do not change frozen setups.
- `intraday_monitor.py`: persistent SQLite worker lease, 60-second scan cadence,
  account isolation, restart recovery, sticky exit intents, sanitized failure
  types and stale-mark rejection. The new additive `nifty_intraday_monitor` table
  stores heartbeat/lease state. No broker adapter or order methods are available
  in this module.
- `app.py`: existing authenticated NIFTY handler saves only
  `nifty_intraday_profiles` using the existing settings merge and RLock. Existing
  scheduler loop invokes the monitor before its master-off shortcut. Master-off
  disables routine quote reads but not overdue time-exit intent recording.
  Monitor exceptions are isolated so unrelated scheduled jobs continue.
- Read-only Kite bridge uses persisted fill analytics and quotes. LIVE-shaped
  monitoring also checks net quantities and pending orders; disagreement blocks
  verified marks. Partial execution requires existing reconciliation; no inferred
  fills or automatic adoption of positional trades.
- The existing loop polls every 30 seconds; per-profile durable claims throttle
  ordinary monitoring to 60 seconds. A newly overdue cutoff bypasses that throttle.
  This is NOT yet a separate real-time 14:40 order-execution worker. Long-running
  existing scheduler jobs can delay the alert. The execution stage must address
  this before allowing an intraday order to rely on guaranteed time closing.

Validation: **60 focused tests passed** across intraday, ticket popup and page
controller files. Includes settings isolation, rendered page/control HTML,
read-only app bridge (AST-extracted, no app import), timer/lock/restart behavior,
cutoff despite stop/data failure, unknown/stale P&L and error sanitization.
Five changed Python files compiled from source. No browser visual verification,
live API calls, runtime database changes or production settings changes performed.

Next stage: connect explicit intraday registration/preview to manual entry with
daily-risk gates, then implement and test the protected exit coordinator. Until
then the card has no intraday order-placement button and `EXIT_PENDING` means
**exit required, NOT SENT**. Use existing reviewed execution controls to manage
actual positions. Never deploy this checkpoint as an automatic exit guarantee.

## 27 November 2026: policy and persistence milestone

Source request: attachment 24d5a08e-42a1-4a26-9aa1-1dae0e113503.
**The complete feature is not ready. No new scheduler or order path is enabled.**

Implemented in `nifty_options_engine/intraday.py`:
- Validated PAPER-default manual-entry policy; automatic entry remains unavailable.
- 1/2/4/6 lot mandate, bounded by the existing permitted maximum. Six lots cannot
  override an existing four-lot cap.
- Frozen PER_SETUP/PER_LOT targets and aware IST hard-exit timestamp.
- Additional ticket checks for both 1,000-point and 4% short OTM distance,
  minimum 21-calendar-day expiry, matching protection and instrument quantities.
  These require an eligible existing ticket and do not replace its risk checks.
- Deterministic complete-net-P&L profit/loss decisions; stale/unknown marks do
  not trigger profit exits. Mandatory time and emergency exit intents remain
  independent of quotes, AI and entry toggles.
- Additive SQLite setup/observation tables using the existing repository connector.
  Setups link the existing strategy and execution ID; legs/orders/fills are NOT
  duplicated. Ownership and PAPER/LIVE mode are checked. Concurrent observations
  preserve a sticky exit intent. Intent creation does not mean an order was sent.

New tables (created only on explicit `IntradayRepository.ensure_schema()`):
`nifty_intraday_setups`, `nifty_intraday_observations`.
No runtime database was opened or migrated during implementation.

## Next required work, in order

1. Wire per-profile configuration persistence, entry preview and explicit exit
   mandate acknowledgement into the existing NIFTY page. Add daily/aggregate
   loss, trade-count and simultaneous-setup gates atomically with entry claims.
2. Connect the mandate to existing `persist_review`, hedge-first entry and
   fill reconciliation. Register before submission; prevent manual/scheduler
   ownership races. Handle partial entry and orphan recovery.
3. Implement an execution coordinator with durable worker locking and bounded
   retries. Reuse `approve_exit`, `submit_basket_exit`, and `sync_execution_fills`.
   The current shared exit service conservatively waits for short closure before
   hedge disposal; partial corresponding-hedge release needs deliberate coverage
   tests, not an unreviewed change to positional execution.
4. Wire the 60-second monitor and independent 14:40 trigger. Recover missed
   cutoffs after restart, continue uncertain exits, record heartbeat/errors.
   Never mark CLOSED without reconciled fills and remaining allocations.
5. Add the compact card, live setup/P&L status, manual complete-setup close,
   preview/confirmation/countdown and configuration UI. No nonworking order
   button has been introduced in this milestone.
6. Mocked end-to-end entry/exit/timeout/partial-fill/restart and worker-race
   validation; browser rendering checks. Keep future auto-entry disabled.

The pure policy accepts a verified complete-net-P&L input; integration must obtain
it from existing fill-based analytics with costs, never unverified LTP totals.
Current test coverage proves policy/persistence, not automated broker execution.

## Deployment / rollback

Do not activate live intraday trading from this checkpoint. The module is not
called from application entry or scheduler routes. Existing positional execution
is unchanged. Future deployment must retain runtime data and add tables only.
Rollback code to the prior deployment SHA while retaining all ledger/intent
tables; never delete unresolved execution records. Git status could not be read
in this environment because its configured parent checkout path was inaccessible.

## Validation

112 focused tests passed: intraday policy/persistence, AI advisor, ticket popup,
ticket service, basket execution and directional trend. Rendered advisor
JavaScript passed `node --check`; changed Python modules compiled from source.
No live broker/API calls, runtime settings changes or full suite run.


## Manual entry work in progress (not routed)

`intraday_entry.py` now contains proposed review/registration and protected basket
continuation helpers. `intraday_ui.py` has a compact target-order preview/dialog
renderer when a `basket` payload is supplied. These helpers and their new endpoints
are NOT wired in app.py; the active page currently does not supply that payload.
No manual intraday entry feature is live from this work in progress.
Before wiring: complete mocked four-leg entry/partial-fill/failure/CAS tests,
review claim recovery, integrate explicit server-owned review and live permissions,
provide resume controls, and recheck frozen daily-risk policy. Existing entry
paths reject records tagged intraday_manual so they cannot bypass these gates.
The entry-window end is now exclusive (11:30), matching the v0.5 policy.
The newer Chart tab request was handled independently; preserve this checkpoint.
