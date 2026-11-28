# Chart tab V2

## Access and implemented behavior

Open `/chart`. Chart is a new tab in the existing application and uses its login
and selected Kite profile. It is in the default tab set for new/default profiles.
For profiles with an explicit saved tab list, enable Chart in Kite Setup →
Profile Tab Configuration. Existing tab choices are not overwritten.

Two categories are seeded once per profile: NSE Index 3 and Indian Stocks 42.
Previously saved foreign markets are hidden without deleting their records. NIFTY / 30 minutes is the initial selection. Opening the Chart page selects NIFTY for existing profiles too when it is present; in-page selections remain available. Favourites,
recent instruments, category selections, timeframe, EMA visibility and ordering
persist. Removal is a watchlist soft-delete, not deletion of trading records.

Indian chart resolution and universal search use the current cached Kite NSE,
BSE masters for equities and NSE INDICES entries. Futures, foreign markets and
non-NSE indices are excluded from search. Cash-only equities are supported. Verified identity includes
provider, exchange, segment, token and symbol. Provisional seed IDs migrate to
verified IDs with an alias and retained original metadata. Duplicate memberships
merge without merging distinct US ADR/GIFT/NSE identities.

Kite historical candles feed the app's existing pinned Lightweight Charts 5.0.9
library. Only completed candles are used. History loads in bounded chunks for
EMA200 warm-up. Technical output includes SMA-seeded EMA20/EMA200, existing Wilder
RSI14 and ATR14, ATR as a percentage of close, and a disclosed technical regime
(BULL: close > EMA20 > EMA200; BEAR: inverse; otherwise NEUTRAL). This is not a
replacement Wheel V5.1 model. OHLC and supplied volume are checked for finite,
valid values. Missing fields are unavailable, not invented zeros. Quote freshness,
candle timestamp, session and timezone are displayed separately.

The browser cancels superseded chart/search requests and checks request sequence
before rendering. Preference saves are serialized. Selecting a watchlist item
refreshes chart/indicators without a page reload. Fullscreen uses the browser API.
All remote/provider strings are inserted with textContent, not raw HTML.

## Files and persistence

- `chart_registry.py`: seed, profile settings, watchlist identity and migration.
- `chart_data.py`: current-master resolution, search, historical data, indicators.
- `chart_service.py`: read-only request service with injected dependencies.
- `chart_ui.py`: dark chart screen, client controls and chart rendering.
- `app.py`: authenticated `/chart`, `/chart/state`, `/chart/search`, `/chart/data`,
  `/chart/update`; navigation and selected-profile Kite binding.
- `tests/test_chart_v2.py`: isolated fixtures and temporary SQLite tests.

Additive tables in the existing app SQLite database: `chart_v2_profiles`,
`chart_v2_watchlist`, `chart_v2_aliases`. They are created on Chart service use.
No runtime database was intentionally migrated by the isolated chart tests.

## Applied indicator controls

Profile-persisted checkboxes apply Wheel Strategy, Hull Suite and Harmonics independently.
These are native research overlays, not a Pine interpreter.

- Wheel: Pine-seeded EMA20/200, slow-slope regime, RSI, falling-knife and breakdown
  filters from supplied V5.1. Holdings/cash/earnings are explicitly unverified;
  hardcoded holdings, obsolete expiry/holiday assumptions, strikes and trade signals
  are not reproduced. This is the technical subset, not complete Wheel parity.
- Hull: supplied InSilico HMA55 on close at selected timeframe, with two-bar lag
  band edges. EHMA/THMA, higher-timeframe mode, filled band and alerts remain unsupported.
- Harmonics: native confirmed-pivot detector with MIT-licensed ratio definitions
  adapted from djoffrey/HarmonicPatterns. Gartley, Bat, Butterfly, Crab, Shark and
  Cypher; consecutive five pivots, strict extrema with three completed bars on
  each side, 3% ratio tolerance, latest 12 matches within 500 candles. D is drawn
  historically but is only known three candles later. No early-entry predictions,
  reees scoring, win-rate, target/stop or backtest equivalence. Confirmation
  timestamps are returned by the API. Ratios/licence/change notes are in
  chart_harmonics_vendor. No extra package installation is required.

The initially investigated pyharmonics package was removed after its bundled
licence contradicted its PyPI MIT metadata. It is not a dependency of this chart.
No broker or market-data package was added to requirements.

## Validation and rollout

13 focused tests passed across `test_chart_v2.py` and the isolated
`test_profile_tab_visibility.py`; JavaScript passed `node --check`.
An earlier 16-test run also included the legacy `test_kite_profile_tabs.py`, which
imports app.py; subsequent verification uses only isolated extraction/tests.
The chart tests inject fake master/history/quotes and use temporary databases.
No broker order calls are part of these tests.

Headless Edge smoke attempts produced no DOM output in this environment; browser
visual verification is outstanding. Do not claim a verified screenshot or live
provider connectivity. Check desktop/mobile rendering after deployment with a
read-only Kite session, particularly chart library loading and current master
coverage. Restart the app to load the new tab.

Rollback code to the prior deployed SHA while preserving the three chart tables.
The seed is idempotent; do not delete tables to apply an update. Alias rows and
original_seed metadata preserve identity-migration history. No broad cleanup or
runtime credentials/settings changes are needed.

## 2026-11-28 overlay validation
18 isolated chart/profile tests pass, including bullish/bearish Gartley, right-side confirmation delay, incomplete-candle exclusion, Hull warm-up, disabled overlays, profile settings and legacy-market preservation. No runtime database or broker orders touched. Browser visual verification remains outstanding. Git status cannot access the parent repository in this environment.
