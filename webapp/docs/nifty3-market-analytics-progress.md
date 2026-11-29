# NIFTY 3.0 analytics checkpoint — 29 November 2026

Implemented read-only preview enrichment using batched full Kite quotes and
five-minute futures candles. Local Black-76 price/IV/forward Greeks, synchronized
same-expiry futures or CE/PE parity forward, ATM IV, account/expiry-specific
SQLite observations, 5/15/60-minute same-strike IV differences, futures quote VWAP
with candle approximation fallback, completed normal-session opening range,
signed unit-quantity Greeks and full scenario repricing are connected to preview.

Additive table: nifty3_expiry_iv_history. Existing instrument master and Kite
client are reused. No order endpoints or execution permissions were enabled.
Scipy is declared in requirements.txt. Rate and date are explicitly configured
by the user, not sourced from VIX. Directional/IV scenario budgets are separate
from execution limits. Missing scores are null, never measured zero.

UI adds analytics assumption inputs, refresh button, three result panels and
per-leg analytics. Numeric outputs use whole-number Indian grouping; calculations,
editable configuration, broker payloads and stored observations retain precision.
This can visually round small gamma/delta values to zero; no numerical data is lost.

Validation: 30 focused numerical/readiness/preview tests passed, including finite
difference Greeks, parity, no-arbitrage, quantities, stale/zero-depth data, opening
range completeness, and history isolation. JavaScript syntax checked with Node.
No live broker calls, app import or runtime-data changes during validation.

Still incomplete versus full attachment:
- Background 60-second collection/market-data scheduler (no NIFTY3 data scheduler
  exists in this release); history currently builds on explicit preview refresh.
- VWAP slope/crossing histories and confirmed false-breakout classification.
- Configurable special-session opening ranges; current calculation is normal
  09:15–09:30 only and must not score special sessions.
- Independent acceleration regime scoring, skew-adjusted stresses, previous
  session IV/skew reporting and complete configurable scoring thresholds.
- Verified live-session end-to-end validation, dated rate feed and explicit
  futures liquidity rollover policy. Current future resolver uses nearest expiry.

Do not label this full prompt complete or enable live execution based on these
research scores. Closed-market observations remain historical, non-executable;
scores require LIVE data. Insufficient history and budgets still show UNKNOWN.
