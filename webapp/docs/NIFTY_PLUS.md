# NIFTY+ rollout and review

The NIFTY+ tab opens /nifty-plus. The old /nifty-grow GET redirects there. Existing profile visibility uses the nifty-grow key. Legacy records are retained and never claimed by the new page.

## Implementation map

| Phase | Files under webapp | Behaviour and verification |
|---|---|---|
| 1–2 | app.py, banknifty/index_spec.py, ui.py | Reuse the authenticated index desk. The route chooses the instrument, journal and quote key. No ownership input comes from JavaScript. Check the profile in Kite Setup before use. |
| 3 | banknifty/market.py, chart.py, desk.js | NIFTY 50 spot, index futures, four completed-bar timeframes, chart history and directional comparison. Missing sources remain unavailable. |
| 4 | banknifty/nifty_plus.py, movement.py | NFO listings exclude today and expired contracts. First use picks the closest listed date to 28 calendar days, preferring later on ties. A saved expiry is honoured until unavailable, then the operator must reselect. Research outside 20–45 DTE retains the shared entry block. |
| 5–6 | banknifty/strategy.py, strategy.js, engine.py, summary.py, service.py | New research sessions default to 4% OTM with a 200-point hedge gap. Delta search uses signed forward delta with default magnitude 0.10–0.18. Use Recalculate Risk to keep exact strikes. Review separate wing losses, basket and staged loss, margin and cash. |
| 7–8 | banknifty/journal.py, live.py, trade_protected_execution.py | PAPER and LIVE records remain separate. Only owned LIVE baskets are manageable. Other index exposures enter portfolio checks. Reconcile broker fills before selling shorts or releasing hedges. |
| 9 | app.py, banknifty/setup.py, setup.js, live.py | Explicit NIFTY+ profile switch, shared index permissions, binding and daily approval, countdown and final review. Monitor the page. Background recovery only continues authorized work. LIVE exits default to manual. Opt in per basket with the scheduler and profile background recovery enabled. |
| 10 | banknifty/research.py, journal.py | GPT advice is read-only. Replay requires timestamped historical option books and costs, with chronological development and held-out sets. This does not train or retune a model. No historical performance claim. |

## Data checks

Daily range uses spot × India VIX / 100 / √252. Expiry range uses selected ATM IV and calendar DTE. The ATM straddle is the sum of compatible one-lot asks in points. Missing calendar coverage leaves session counts unknown. Verify the exchange calendar before trading in a new year.

Public data refresh runs asynchronously on page load and market refresh. Check the coverage and calendar labels after refreshing. The NSE equity index free-float market caps must match all 50 EQ symbols from Nifty Indices. Normalized weights are derived estimates. Changes use Kite quotes. Incomplete coverage withholds aggregate advancing and declining weights. The prior manual settings file is no longer used.

The shared calendar accepts 2027 only after matching NSE cash and derivatives holiday sets pass sanity checks that day. The server needs outbound HTTPS to www.nseindia.in and www.niftyindices.com. Unknown years fail closed. Regular hours inherit the existing session policy. Verify changes and special sessions independently. No 2027 special sessions were supplied.

## Market workspace

Market shows source links, last successful refresh in IST, observation time and independent feed health. Success timestamps are process-local and reset on restart. Refresh market checks each source independently. Successful weights are cached for five minutes. A failed request preserves the previous timestamp and only still-current data may be used. After a missing publication, the 2027 calendar is checked again on the next refresh after one hour. Transport errors can retry after one minute. If a scan completed before the first reference refresh, refresh the market again to apply the weights to fresh Kite quotes.

The index report comes from the NSE live equity market's getIndicesData feed. Its nested data array contains the index and the stock rows. NIFTY 50 itself is excluded. Membership must match the Nifty Indices EQ constituent list exactly. The sum of normalized free-float weights alone does not establish membership. The holiday loader checks the default trading report and the year-specific report when 2027 is absent. A successful HTTP response with no 2027 records leaves the calendar unverified.

Market, Watch levels, Strategy, Chart, Compare, Basket, Risk & order, Payoff, Positions, History and LIVE setup are views of one desk. Switching views keeps selected contracts and monitoring active. The order dialog remains outside the panels.

## Automatic LIVE exits

Enable the scheduler and profile background recovery. Select LIVE, opt into automatic exits and confirm the basket in the review dialog. Existing trades remain manual. A fresh executable net estimate across all legs triggers at the target or negative stop. Intraday time exits begin 20 minutes before regular close, positional exits at seven calendar days remaining. A trigger is durable. BUY limits cover every short before SELL limits release any hedges. A pending order can remain unfilled. Monitor for missing quotes, broker outages, disabled recovery, rejects and unresolved fills. No automatic repricing or guaranteed stop price. An authorized exit in progress needs reconciliation even if entry permission is revoked.

## Rollout and rollback

Run the isolated NIFTY+ and BANKNIFTY tests with mock Kite. Verify the profile, selected expiry, premiums and risk in PAPER. Before enabling LIVE independently confirm account permissions, registered IP, limits, exchange calendar and event risk. The server approval is shared with BANKNIFTY. Each desk has its own LIVE switch.

To roll back, disable NIFTY+ entries first. Reconcile open positions and pending orders with Kite and preserve the journal. Do not remove the recovery path with active baskets. Restore the prior application revision only after reconciliation. Existing tables use scoped keys and need no destructive migration. Include the shared banknifty package, chart assets and templates in any release.


## Weighted directional highlight

On Market and Compare the five largest absolute contributors are shown with their NSE-derived weight, daily Kite price change, and estimated contribution in percentage points (weight % × change % / 100). The calculation uses current weights and can differ from the official index move. The tiles are a scan snapshot.

The chart and scanner must agree. Bullish PE requires at least 60% advancing weight and a positive total contribution. Bearish CE requires at least 60% declining weight and a negative total. Sideways Iron Condor requires each direction below 60% and total contribution within ±0.25 percentage points. Flat names count toward neither side. These are research thresholds, not calibrated probabilities.

All 50 quotes must be fresh within 15 seconds and the weight observation within 15 minutes. Compare highlights the highest-ranked aligned eligible basket while the evidence is current. WAIT leaves the comparison available. Use Rescan all three to refresh the configured search. The highlight neither authorizes orders nor changes the execution checks.

## Weekly and monthly context

Expand Trend, volatility and NIFTY 50 breadth to load weekly and monthly rows. The read-only request uses the NIFTY 50 token and cached Kite daily candles. Each period uses its first open, highest high, lowest low and final close. Partial periods are excluded, with a conservative 16:00 IST cutoff on the final session. The date identifies the last included daily candle. Period indicators are calculated on the aggregated candles. Missing warm-up data remains unavailable. Scans load both frames before requesting executable prices. Market and Compare show their biases beside daily, hourly, 15-minute and 5-minute chart signals. The chart uses candle structure as well as directional indicators, while the scanner uses its own bias rules. Both must agree on direction.

For a PE highlight at least one of the two longer trends must be bullish and neither bearish. CE uses the reverse. Iron Condor requires both mixed. Missing history or a last candle outside the expected completed session suppresses the highlight. Ranking within the confirmed direction still uses the existing scanner rank. The highlight does not change execution validations or exit rules.

## Balanced Iron Condor V3

Open Strategy and select Generate Balanced Iron Condor. Compare shows the research finalists, Basket shows contracts, Risk & order shows cost and exposure, and Payoff shows the expiry curve. Use Recalculate risk to reprice an existing contract selection. Changing the profile invalidates review. Generating a new basket can replace the strikes.

| Task | Changed files under banknifty | Reuse and checks |
|---|---|---|
| A · Preferences | index_spec.py, strategy.py, ui.py | NFO weekly/monthly master and existing owner-scoped settings. One lot by default, 1–4 lots using listed quantities. The nearest listing to 28 calendar days is preferred. Calendar availability and the 20–45 DTE entry restriction still apply. |
| B · Ranking | condor.py, service.py, strategy.js, plus.js | Shared four-leg shortlist. FIXED preserves widths. AUTO compares 100–500 points unless a side has an explicit width. The search retains up to six priced pairs per width on each side and up to three finalists per profile for broker margin checks. Profiles can converge on the same contracts. |
| C · Economics | engine.py, desk.js | Existing leg payoff, allocation, capital and margin checks. Example gross ₹5,180.50 less ₹500 round-trip fee reserve and ₹26 slippage gives ₹4,654.50. Net maximum loss ₹8,345.50. The ₹6,000 target fails and the PE wing also exceeds the ₹10,000 effective limit. The broker feed does not itemize actual charges here. |
| D · Evidence | market.py, condor.py, guide.js, desk.js | Existing completed candles, index direction, weighted breadth, historical excursions, Black-76 analytics and expiry chart. Points allocate 20 direction, 20 history, 20 credit/risk, 15 delta, 15 liquidity and 10 volatility/events. Missing event evidence earns zero of its five points. Scores are research preferences. Historical windows overlap and have no out-of-sample certification. |
| E · Execution | journal.py, live.py, desk.js | Existing approval, countdown, reprice, order journal, recovery and short-first exit. Earlier authorized exits can use 20/30/45/60 minutes before close or 7/10/14 DTE. Existing baskets retain their saved rules. Manual management remains required unless automatic exits were authorized and recovery is available. |

The existing preferences, scan, preview, review, enter and position endpoints remain in use. The existing JSON settings and basket records store the added fields. No new route, schema migration or deployment switch is required. Generate can request quotes and margin estimates but cannot authorize an order. PAPER remains the initial mode.

### Verification and rollout

- tests/test_plus_condor.py checks the reference arithmetic, independent risk, four lot counts, configurable widths, horizon, profile persistence and rejection cases.
- tests/test_banknifty_browser.py and its .cjs runner exercise both pages using local fixtures. tests/test_nifty_plus.py covers NIFTY market inputs and tests/test_banknifty_live.py exercises simulated fills, recovery and exits.
- Before deployment, include the shared banknifty package and tests in version control. Verify account binding, current calendar, activation, monthly permission, quote freshness, funds, protection and pending orders. Inspect the actual displayed costs and exposure before acknowledging any order. Never rely on the research score for broker authorization.
- For rollback, disable new entries, reconcile in-flight orders and preserve the journal. Use a compatible service version to manage open positions. Older builds may reject the new strategy settings or lack four-lot support.
