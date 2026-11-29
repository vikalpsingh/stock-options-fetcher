# NIFTY 2.0 basket closing checkpoint — 2026-11-29

## Completed milestone

Added `nifty_options_engine/basket_close.py`: shared close coordinator using the
existing protected execution repository, version compare-and-swap, broker-fill
reconciliation and short-first exit service. No additional database tables.
The execution JSON stores a worker claim and immutable first exit reason.
Whole-basket authorization is required on every invocation. Manual initiation
requires a fresh existing Exit Review; subsequent stages revalidate executable
prices and ownership via the supplied server validator.

Pending, partial, failed or ambiguous orders are not automatically replaced.
All short fills must complete before hedge submission. This conservative policy
retains excess protection rather than releasing partially matched hedges.
An abandoned worker claim blocks submissions and needs explicit reconciliation;
there is deliberately no time-expiry takeover during a possible broker call.

## Validation

Synthetic broker and temporary SQLite tests cover full four-leg closure, partial
short fills, restart, repeated calls, account separation, missing consent/review,
worker claims, short rejection and ambiguous submission without blind retry.
No app import, runtime database mutation or real broker calls.

## Explicitly unfinished

- Completed UI integration: registered LIVE basket executions expose a close
  confirmation dialog, remaining short/hedge quantities, executable review prices
  and Continue basket close after short fills. `/nifty-2/close-basket` requires
  both execution and full-basket consent plus existing LIVE acknowledgement.
  Pending/recovery states offer reconciliation; no automatic browser submission.
  11 focused coordinator/UI/route tests passed; no live calls or runtime imports.
- Wire the existing dry-run monitor's persisted exit mandates to this service.
  Monitor remains read-only; no automatic orders are enabled by this change.
- Provide fill-confirmed PAPER adapter; the legacy assumption of fills at LIMIT
  is deliberately rejected by this coordinator.
- Broker-position final closure verification, full ownership integration with
  competing workers, audited abandoned-claim recovery and bounded retry UI.
- Monthly posting integration and partial matched hedge release.

Existing stage-by-stage manual close routes remain available for PAPER/recovery. This is a tested
coordinator milestone, not completed end-to-end basket closing or live activation.
Git status inspection failed because Git could not access the repository parent.
