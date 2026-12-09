# Cash-Secured PE Income — implementation checkpoint

## Scope
Only `/income` is upgraded. Existing Top-5-style cards and the reviewed countdown/order adapter are reused. The user explicitly chose to retain reviewed order placement, overriding the attachment's read-only/manual-in-Kite restriction. No automatic orders, transfers or redemptions were added. Legacy PE settings/rankers, other tabs and schedulers are unchanged.

## Changed files
- `app.py`: INCOME renderer, on-demand evaluate/settings/discovery routes, exact-candidate quote handoff, server review token/countdown checks and existing order adapter's optional profile-bound client/snapshot arguments.
- `income_cash_policy.py`: Decimal cash/obligation arithmetic, exact contract/calendar DTE, ownership/evidence/liquidity checks, one-lot concentration-aware plan.
- `income_cash_repository.py`: additive profile configuration, watchlist, unique declared sources, snapshots, one-use reviews and broker-account pending submission guards.
- `income_cash_service.py`: injected read-only broker adapter, batched spot/options reads, exact expiry, separate broker margins, optional AI notes.
- `income_cash_ui.py`: profile selector, cash sources, editable watchlist, stock-short-PE positions/P&L, shortlist cards, cash plan and blocked evidence.
- `income_cash_ai.py`: fixed prompt and Responses Structured Outputs schema/ID validation; optional notes cannot change Python decisions.
- `income_cash_discovery.py`: official NIFTY 100 CSV intersection, publication timestamp required, Watch Only; never auto-add.
- `tests/test_income_cash.py`: isolated mocks and temporary SQLite only.

## Policy
Minimum 25 calendar DTE, prefer 25–45; >=8% OTM; verified absolute delta <=0.20; positive uncrossed depth and sufficient bid size; configured spread/OI/volume/net yield floors. No contract/expiry substitution at review or submission. Source freshness and verified support/reclaim, event window, fundamentals, ownership and valuation are mandatory. Defaults are research policy, not a prediction or win probability.

Broker cash is a conservative lower bound of cash/opening/live balances, excluding positive holding sales and net unsettled premium credits. Collateral, buying power, external reserves and unredeemed funds never count as funded cash. The broker API is not a separate settled-cash certification: the UI labels the bound explicitly. Full strike × short quantity plus pending SELL quantity is reserved without offsets; filled order quantity is not reserved twice. Missing metadata/data produces UNKNOWN. Existing sector exposure without verified sector mapping is conservatively charged to each sector cap.

Funds are profile-scoped. Submission duplicate guard uses hashed broker identity to avoid profile aliases creating concurrent cash allocations. Unknown broker outcomes remain blocked; confirmed order-book/position reconciliation releases the local guard because the obligation is then represented by broker data. No order ID is treated as a fill.

Optional GPT receives allowlisted candidate facts and opaque IDs, not user balances/account IDs/credentials. Invalid output, refusal or timeout retains deterministic results. Credentials/models use the existing server-side configuration.

## Data gaps / operational limits
The existing option analytics source does NOT certify dated ownership/valuation, industrial or lender fundamentals, confirmed support recovery, F&O ban clearance, or full holding-period event evidence. These missing fields intentionally block eligibility; no fabricated defaults or forced five names. Current source may therefore yield zero eligible cards. A verified provider must populate the explicit `assess` evidence contract before those names become executable. Fundamentals provider elsewhere in the repository is a manual import boundary, not a connected verified live feed; it was not silently reinterpreted.

Official constituent discovery requires the official response's Last-Modified publication metadata within 31 days; absent/stale metadata blocks discovery. Live availability of that endpoint was not verified in this environment. All newly discovered stocks require explicit watchlist addition and ownership approval.

The requested BSE + INFY ₹11.44L reservation is covered by an explicitly synthetic fixture because exact screenshot quantities/strikes were not provided in this attachment. It is not represented as actual account data.

No live brokerage, production database or production configuration was touched during development. No deployment performed. Git status is unavailable due to repository metadata pointing at an inaccessible parent path.

## Validation
19 focused tests passed, including 24/25 DTE, exact identity, stale quotes, partial fills, pledged-only funds, five eligible/two fundable, profile isolation, unique source ownership, unknown GPT IDs, date-gated discovery, lender policy, missing metadata, UI escaping, uncertain submissions and the existing order adapter's exact contract/quantity/bid with a mock sender. Application syntax parsed without importing app.py. Modified INCOME JavaScript passed `node --check`.

## Deployment / rollback
Deploy the changed code together using the existing serialized deployment procedure. Tables are additive and created when the INCOME repository is first used; preserve existing SQLite and credentials. Test evaluation in read-only mode first and inspect Watch/Blocked reasons. Do not relax evidence requirements to generate cards. Roll back the code to the previous deployed SHA if needed; keep all additive audit/pending tables and runtime data. Never delete unresolved submission records to force a retry: reconcile their broker outcome first.


## Compact screen and automatic analysis follow-up
- Removed the INCOME profile selector; hidden profile binding retains the account selected in the application header. Removed NUVAMA from seed/evaluation/display universe without deleting existing runtime records.
- Only assignment cash buffer remains editable on this screen; other saved liquidity/risk settings remain enforced and preserved on save. External reserve declarations are no longer displayed or counted as cash.
- Page navigation evaluates with OpenAI review when no display snapshot exists or it exceeds five minutes; recent snapshots avoid repeated API charges. Execution still rechecks fresh facts and does not use the display cache allowance.
- OpenAI prompt now compares up to five distinct supplied candidates on ownership, valuation, stabilization, downside risk, liquidity and net bid premium. Allowlisted contract facts and missing-evidence reasons are supplied, never private balances or credentials. Validated returned IDs influence display order only. Existing Python eligibility and funding gates retain authority. API-generated notes are not imported ChatGPT conversation answers.
- Eligible cards are followed by distinctly labelled non-executable research cards when fewer than five are eligible. Research never counts as eligible or exposes an order button. The UI does not force five recommendations from inadequate evidence.
- Cards highlight expected net premium, gross delivery cash, bid/ask, DTE, OTM, delta, OpenAI explanation and collapsed scenario/evidence details. Screenshot funding shortfall remains visible.
- Validation: 22 focused INCOME tests passed, including an isolated AST-extracted order adapter with mocked sender, page-cache boundaries, removed controls and blocked research cards. Modified popup JavaScript passed node --check. No live APIs/orders or runtime database changes during tests. Verified fundamentals/event source gaps remain as documented above.

### 2026-12-09 — INCOME card order review
- Cards with an existing or pending short PE on the underlying are grey, labelled, and cannot open another SELL review (across expiries).
- Other displayed cards expose the existing simple PE review popup; its existing ten-second countdown and broker adapter are reused.
- Research cards may request fresh review, but this does not override missing evidence, delivery cash, margin, or execution checks. Such reviews can still fail before countdown; no unconditional order authorization was added.
- Server order snapshot independently rejects an underlying present in the current blocked-position/order set.
- Focused validation: tests/test_income_cash.py; no live broker calls or runtime database changes.

### 2026-12-09 — Direct manual card review
- INCOME quote and submit routes now refresh only the exact displayed candidate through review_selected; no universe evaluation, GPT call or analytics reranking.
- Explicit manual-review policy: ownership/research evidence gates are advisory for this manual flow, with ownership acceptance text in the existing popup. Automated recommendation eligibility is unchanged.
- Preserved exact master identity, OTM/DTE, tick, quote freshness/depth/spread/OI/volume, purchase ceiling, yield, assignment cash/concentration, broker margin, duplicate PE/pending-intent guards, account binding, one-use review and ten-second confirmation.
- Existing SELL LIMIT broker adapter remains unchanged. No live orders or runtime data mutations during checks.
- Focused tests cover exact one-contract quote request, missing research in manual review, stale/depth rejection and route exclusion of full evaluation.
