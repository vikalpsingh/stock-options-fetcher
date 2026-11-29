# Directional upgrade checkpoint — 29 November 2026

Request: nifty3-directional-upgrade-request.txt. Incremental work; not complete.

Implemented:
- Confirmed regime classifier using completed 15m EMA20/50 and price structure,
  ADX, two completed futures candles relative to futures VWAP, opening range and
  same-expiry IV changes. Missing/stale/conflicting evidence is UNKNOWN.
- Strong trends, IV expansion and UNKNOWN block fresh iron condors at preview
  and revalidation for newly registered baskets.
- FIXED_OTM / TREND_ADJUSTED / VOLATILITY_ADAPTIVE configuration. Adaptive is
  PAPER-only, uses 5/10/15% of expiry-IV expected move, rounds outward to the
  current listed 100-point universe, and never accumulates prior adjustments.
- Baseline/adjusted credit, max loss, profit, margin, breakevens and strikes are
  recorded for comparison. Adjusted contracts reload quotes and basket margin.
- Minimum 25% executable credit efficiency; hard loss caps 10000/lot and
  25000/basket. Additional pre-existing capital/risk checks remain active.
- Dynamic Strike Adjustment panel with NO TRADE and explicit reasons.

Tests: 53 focused regime, selection, domain, submission and readiness tests passed;
the earlier 41 selection/domain/submission checks remain passing. Node JavaScript
syntax passed. Synthetic broker and temporary databases only; no live orders.

Still unfinished:
- Delta-band nearby candidate search and 100/150/200/250/300 dynamic wing ranking.
- Complete original/adjusted Greek/stress comparison, marginal/peak margin stage
  accounting, excessive efficiency-degradation policy and lot-by-lot eligibility.
- Total-account margin utilisation, reconciled cash/CSP commitments and shared
  risk reservations. Current capital module is NOT the full requested accounting.
- Independent intraday/positional exits and automated close scheduling.
- Historical comparative replay/out-of-sample data and profitability validation.

Current regime uses a conservative 15-minute IV-change threshold of 1 point and
existing 15-minute opening range. It is a research gate, not validated trading
performance. No historical P&L is invented and adaptive mode cannot go LIVE.
No runtime settings or active positions were modified. Existing in-flight baskets
without the new snapshot retain prior controls; they are not silently repositioned.

## Delta search + dynamic hedge width — 29 November 2026
VOLATILITY_ADAPTIVE PAPER preview now runs a batched full-quote delta search.
Regime-specific delta bands and max(configured OTM, 0.75 x expiry-IV expected move)
are mandatory. It evaluates symmetric listed widths 100/150/200/250/300, actual
master lot size and selected quantity, depth-adjusted BUY ask/SELL bid, 25% credit
efficiency, per-lot and basket loss caps. No silent lot reduction. Missing data or
no feasible configuration returns NO TRADE, not an executable fixed-strike fallback.

Candidates rank by neutrality, maximum loss and credit efficiency (research only).
A bounded shortlist of up to 12 receives fresh per-candidate shared risk and actual
basket-margin checks; display up to three accepted candidates. The first is used
for the preview, then final refreshed Greeks/delta bands are checked again. This
is a bounded shortlist, not exhaustive margin optimisation or historical ranking.
NIFTY3-only PAPER flag permits listed 50-point strikes for 150/250 wings; shared
LIVE and unrelated workflows keep their prior grid/risk requirements.

Tests: 52 focused search/regime/domain/submission tests passed; an additional
40-test search/domain/shared-ticket run passed after the scoped grid addition.
Node syntax checked. No runtime DB/broker mutations. Existing active positions
are unchanged. Adaptive LIVE execution remains blocked pending replay validation.

Remaining: full account cash reservations, per-lot margin matrix, positional exit
manager and comparative historical replay. Existing shared long-dated OTM and
other entry checks can still reject candidate previews. Additional data is not
fabricated to force a recommendation. Adjustment-factor experiments remain in
the pure generation API; delta search directly chooses strikes and does not add
another adjustment on top of its selected delta candidates.

## Adaptive execution preparation — 29 November 2026
Added adaptive_execution.validate_candidate and wired initial/continued submission
preflight to validate the exact reviewed adaptive basket rather than regenerate a
fixed-distance basket. Checks identity/token/expiry, current master lot quantities,
protective ordering, supported symmetric widths, configured OTM distance, fresh
complete per-leg Greeks, permitted regime and short delta bands. It never mutates
contracts or quantities. 20 focused execution/submission tests passed using fake
data and temporary DBs. No broker mutation in tests.

Adaptive LIVE remains blocked by the existing explicit out-of-sample-validation
requirement. This checkpoint is execution compatibility, not rollout approval.
Outstanding before activation: replay evidence, complete shared capital reservations
and usable-cash verification, validated automated exits/holding-mode lifecycle,
and an audited release gate. No validated historical results are available here.
