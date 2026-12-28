# BNF-HCredit dynamic comparison

Choose a holding period, event status, expiry, lots, entry minute and hedge width. Use **Analyse all 5 strategies**. Compare the selected expiry on one chain. Expand the reasons on a rejected row before changing any setting. The new review is manual and PAPER only. The existing order flow remains separate.

The three iron condors use near, balanced and conservative absolute delta bands. The bull put and bear call spreads use one protected wing each. A preferred strategy still has to pass the evidence and execution checks. Six, eight and ten lots are research sizes. Review at the configured IST minute with fresh prices. Missing evidence can produce NO_TRADE even when the quoted credit looks attractive.

## Historical input

Upload one JSON object per configuration. See the replay fixture in tests/test_hcredit_expectancy.py for a working sample. Use ISO dates and timestamps with explicit offsets. Supply independent historical data, including losing trades and observations through exit. Calendar coverage, regime provenance and completeness are assertions by the data provider. The app cannot independently establish these from the upload.

- **sessions** is the complete sorted unique list of NSE session dates through the end of the study.
- **schedules** contains inclusive date ranges with exactly one match per trade date. Each record needs from, through, brokerage and additional in rupees per order, plus stt, exchange, sebi, gst and stamp as fractional rates. GST applies to brokerage, exchange and SEBI charges. STT applies to sells and stamp to buys. Slippage is additional points per fill.
- **samples** contains 1 to 5,000 records. Only matching holding periods and entry minutes participate. Provide at most one decision per strategy per session.

Each sample needs decision, expiry, strategy, holding (INTRADAY or POSITIONAL), regime, regime_asof, spot, spot_asof, margin, margin_asof, funds, lots, calendar_verified and chain_complete. Both verification flags must be true. Use the exact strategy and regime keys in BANDS and PREFER in banknifty/hcredit_expectancy.py. Margin and regime must be known at decision time.

- **chain** maps each trading symbol to tradingsymbol, instrument_type (PE or CE), strike, expiry, signed delta, lot_size, bid, ask, bid_qty, ask_qty and asof. Include competing strikes. The selector must reproduce the recorded symbols.
- **symbols** lists BUY PE, SELL PE, BUY CE, SELL CE in that order. Include only the matching pair for a spread.
- **observations** contains chronological asof, margin and quotes. Key quotes by symbol and supply timestamp, last_price and depth with buy and sell arrays of price and quantity. Supply executable depth within five seconds of observation, including the applicable time exit.

## Reading results

Net expectancy per ₹1 lakh averages individual net outcomes divided by peak margin and multiplied by 100,000. It is a historical estimate per trade. Review the confidence interval, comparable regime sample, drawdown and chronological holdout together. Repeatedly tuning against the holdout reduces its usefulness. The defaults require 100 samples, 30 comparable observations and 30 holdout observations. An incomplete replay cannot qualify a strategy.

Export the result immediately after replay to retain the trade ledger. The existing hc_walks table caches reports by owner and settings. Replaying the same configuration replaces its cached report. Raw chains are excluded. A scan without the matching report needs a new replay. No historical feed or fee schedule is bundled.
