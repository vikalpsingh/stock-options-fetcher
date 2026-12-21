# Income Desk · NIFTY+, BANKNIFTY and Kite Setup

Code baseline `3b76f3e`. Production state is unverified. For a new chat, read [the module map](CODEX_MODULE_MAP.md) and this file, run `git status --short`, then inspect only the relevant functions and tests. Use [the AST inventory](architecture_inventory.json) for navigation. Never import `app.py` for inspection or tests.

## Where to work

| Area | Entry points and responsibilities |
|---|---|
| Routing | `app.py` → `KiteWebHandler.send_banknifty` → `banknifty/service.py::dispatch`. `/banknifty` and `/nifty-plus` share this path. `/nifty-grow` redirects to NIFTY+. `banknifty/index_spec.py` separates desk identity and ownership. |
| UI | Under `banknifty/`, `ui.py` assembles `desk.js`, `guide.js` and `strategy.js`. `plus.js` and `plus.css` customize NIFTY+. Initialize shared state before injected callbacks. |
| Research | `market.py` loads Kite contracts and quotes. `movement.py` computes historical levels. `strategy.py` stores profile preferences and builds spreads. `condor.py` ranks candidates. `engine.py` checks payoff, costs, risk and margin. |
| Execution | `live.py` handles authorization, revalidation and recovery. `journal.py` tracks PAPER baskets and MTM. Reuse `trade_protected_execution.py` and `kite_broker_adapter.py`. |
| Kite Setup | `app.py` → `load_kite_profiles`, `save_kite_profile`, `render_page`, `/kite-setup`. `banknifty/setup.py` and `setup.js` handle account binding and daily approval. Preserve unrelated settings when saving or switching profiles. |

## Implemented locally

- **NIFTY+** uses listed weekly/monthly expiries nearest 28 calendar days by default. `nifty_plus.py` and `nse_reference.py` support multi-timeframe direction, weighted breadth and exchange references. The Market tab highlights eligible baskets. Automatic exits require separate authorization.
- **BANKNIFTY** loads one year of history, 10 sessions and P70, then scans Balanced Iron Condors. AUTO compares independent 100–900 point wings by net premium after costs. Explicit wing overrides stay fixed. Positional entry requires more than 20 trading sessions and 20–45 calendar DTE. Enforce the strictest limits, including ₹10,000 per lot, ₹25,000 per basket and ₹60,000 shared portfolio ceilings.
- **Alerts** run through `app.py::banknifty_alert_loop` and `banknifty/alerts.py`. Each enabled profile gets a PAPER opportunity scan every 20 minutes during eligible sessions, subject to the scheduler master switch. Saved targets and limits apply. SQLite suppresses repeated signals. No orders or open-position exits.

## Safety and pending verification

Keep PAPER as default. Generation never submits orders. LIVE requires profile approval, a 10-second review and fresh validation. Confirm hedge BUY fills before SELL. Close shorts before releasing hedges. Reconcile uncertain orders before retrying. BANKNIFTY exits require manual management.

Pending production checks include the deployed revision, current NSE data coverage, Kite permissions and SES delivery. Verify `boto3`, `SES_REGION`, `EMAIL_FROM` and the service's AWS credential provider before an authorized email test. Keep credentials out of Git and chat. See [BANKNIFTY release notes](BANKNIFTY.md). Do not deploy, restart services or change automation without authorization.

## Mock tests from webapp

Run only relevant files. For shared changes run both desks. Browser tests require Node, Playwright and Chrome. Check for skipped tests.

```powershell
python -B -m pytest -q -p no:cacheprovider tests/test_nifty_plus.py tests/test_banknifty.py tests/test_banknifty_risk_config.py tests/test_banknifty_movement.py
python -B -m pytest -q -p no:cacheprovider tests/test_banknifty_live.py tests/test_banknifty_setup.py tests/test_banknifty_alerts.py
python -B -m pytest -q -rs -p no:cacheprovider tests/test_banknifty_browser.py
git diff --check
```

Use isolated databases and mocked Kite, market data and email only. Never send real orders or emails during tests. Update this handoff when defaults, entry points or verified deployment status change.

## Scheduled basket review (local changes)

Both desks use the existing 20-minute worker, banknifty/alerts.py and checks.js. The schedule endpoint uses the selected profile and server-selected desk. Start and Stop persist across sessions. The master switch and NSE entry window still apply. Restart respects the previous 20-minute claim. A running scan may finish after Stop. BANKNIFTY retains existing email opt-ins and requires Balanced settings. NIFTY+ starts off, uses its own saved strategy and verified directional highlight, and can separately opt into the profile alert address.

SQLite index_schedules stores controls and index_checks stores outcomes including failed scans and failed delivery. The last 30 results appear on each desk. Only the newest qualifying result under 20 minutes old offers Recheck. Choose execution mode first. Recheck replaces unsaved inputs, disables automatic exits and requires a fresh qualifying scan of the same contracts and quantity. Use the standard review, acknowledgement and countdown. No scheduled order submission. Production and email delivery remain unverified.
