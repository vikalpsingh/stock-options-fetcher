# NIFTYOptions advisor — implementation, 27 November 2026

## Location and behavior

One Current NIFTY 2.0 decision card sits immediately above Active Positions &
Management. Analyze with NIFTYOptions sends the selected profile/mode market
snapshot once. Refresh Market Data uses the existing preview route. Model strings
use textContent, never HTML injection. The prior view stays visible while loading.

Provider: RESPONSES_SKILL. Exact authorized skill copied from the installed
created-by-me-remote/niftyoptions/0.5.0/skills/nifty-options-decision/SKILL.md.
Manifest name/version checked and SHA256 pinned:
99c72268e92ea0f420f1473d75063052437e42651451ff3f22bd925886b1d6a2
Plugin ID: plugins_6b0924f1383881919604445de8c0c82e.

The skill-only ChatGPT plugin URL is not a service endpoint. AGENTS_PLUGIN returns
AI_UNAVAILABLE because no authenticated Agents plugin runtime is configured.
No live OpenAI or broker connectivity test was performed. No success is claimed
for direct plugin execution; successful fallback responses identify RESPONSES_SKILL.

## Configuration (server environment)

OPENAI_API_KEY: existing Kite Setup saved key, never embedded in advisor HTML.
NIFTY_AI_MODEL: defaults to gpt-4.1-mini; account/model availability unverified.
NIFTY_AI_BACKEND: RESPONSES_SKILL (default).
NIFTY_PLUGIN_VERSION: 0.5.0.
NIFTY_PLUGIN_ID: the pinned ID above.
NIFTY_AI_TIMEOUT_SECONDS: 45 default, bounded 1–90.
NIFTY_AI_DECISION_TTL_SECONDS: 30 default, bounded 10–30.

The existing urllib Responses API helper has backward-compatible optional schema,
timeout and raw-payload parameters. Strict text.format JSON Schema, store=false,
no tools, no browser cookies. Shared schema and local validation in ai_contract.py.
API format reference: https://developers.openai.com/api/reference/resources/responses/methods/create

## Routes and authorization

POST /nifty-2/gpt/analyze
GET /nifty-2/gpt/decision/latest?mode=PAPER
POST /nifty-2/gpt/preview (stored decision ID only)

These are equivalent routes under the existing NIFTY handler, not a new Flask
application. They inherit the app's authenticated session and profile enable gate.
The account is server-selected; client account IDs are not accepted. Mode-separated
SQLite records are account-scoped on every lookup. Existing same-site session cookie
policy applies. JSON responses use existing Cache-Control: no-store.

## Snapshot and validation

Reuses existing page context, DTV, MMI, actual positions, risk ledger and optimizer.
On explicit analysis only, the same optimizer evaluates 100–500 point wings with
fresh quotes; top five qualifying PE and CE candidates are sent. One best-wing
condor is evaluated by the existing combined payoff calculator. No duplicate risk
calculator, instrument names, expected returns or Greeks are invented. Candidate
basket margin uses the bound Kite client and full basket, not summed wing margins.

Missing fields are null/flagged. News and event coverage, higher-timeframe detail,
trading equity and calibrated POP are not fabricated. Current dashboard does not
provide authoritative trading equity or holding-period event clearance: these
remain explicit vetoes. Thus production suggestions can be shown but cannot claim
executable approval until those real inputs are integrated. The skill's 60k default
and 0.5%-of-equity risk limit remain the more restrictive policy; existing app caps
are not changed. Candidate price checks require sufficient best-price depth to
support displayed economics. Independent quote freshness is rechecked after model
latency and on latest reads; a 30-second decision can expire sooner as quotes age.

Every model contract, candidate ID, expiry, quantity and financial figure must match
supplied data. Risk vetoes beat model TRADE. Unverified news cannot be invented.
Refusal, incomplete output, bad JSON/schema, timeout and unknown provider fail safely.

Only a validated nonexpired stored suggestion enables Load suggestion into order
review. Server verifies account ownership and exact selection, refreshes market/risk
through the existing handler, persists a review, waits the normal countdown and
requires explicit GO. Recommendation TTL is checked again before initial BUY.
Existing hedge-first and fill-confirmed SELL logic is unchanged; AI never calls orders.

## Persistence and operational behavior

Migration-safe CREATE TABLE IF NOT EXISTS nifty_ai_decisions in existing app DB:
id/account/mode/created/status/snapshot/selections/result/raw/metadata. No existing
tables are changed. Raw model response is server-side diagnostic data, not returned
by latest API. Protect the DB/backups as existing sensitive portfolio data; no keys
or broker credentials enter the snapshot or logging. Pending calls reserve an
account/mode slot for 120 seconds; completed/failed calls throttle for 30 seconds.
Refresh never auto-retries the model. Existing closing jobs are independent.

## Validation and rollout

70 focused mocked tests passed, including bullish PE, bearish CE, wrong contracts,
expiry/quantity/economics, DTV/cap veto, stale decisions/quotes, strict schema,
profile/mode isolation, duplicate requests, refusal/incomplete/timeout, condor
identity and UI escaping. Existing NIFTY ticket/page/optimizer regressions passed.
All changed Python sources compiled without importing app.py; JS node --check passed.
No runtime settings/DB modifications, LIVE orders or deployment during testing.
Browser visual QA and real API/model connectivity remain unverified.
Git status was unavailable (parent repository path cannot be accessed).

Deploy the code and ai_plugin directory together, preserving runtime DB/settings.
Use PAPER to verify Analyze/error reporting before any manual LIVE review. Rollback
by restoring prior changed source files; leave the additive audit table intact.

Changed: app.py; nifty_options_engine/{page,ui,ai_contract,ai_snapshot,ai_advisor,
ai_ui}.py; ai_plugin/{SKILL.md,manifest.json}; focused tests; this document.


## v0.5.0 package upgrade

Vendored the exact authorized installed v0.5.0 skill and pinned its SHA256.
Updated provider checks, response version, fallback, metadata and UI label.
Historical 0.1–0.4 analyses stay readable but cannot authorize a new preview.
Indicative watch validation now permits timestamped policy-buffer levels without
ATR; enforces both 1,000 points and 4%, outward 100-point grid and 100–500-point
hedge widths. These remain hypothetical and cannot authorize orders.

The existing caller JSON contract remains the compatibility contract. This is an
advisor-package upgrade, not completion of the richer v0.5 intraday response/UI
schema or the intraday execution coordinator. New skill instructions are supplied
in full; the model is explicitly required to respect supported caller fields.
No scheduler capability or order authorization is inferred from plugin advice.

Deployment: restart the app to load the new Python defaults and refresh analysis.
If NIFTY_PLUGIN_VERSION is explicitly set in the deployment environment, change it
to 0.5.0 (or remove the override); older explicit pins intentionally fail closed.
No runtime credentials/settings were edited. No database migration required.
Rollback the advisor code and vendored manifest/skill together, preserving saved
analysis records. Do not mix a manifest with another version's skill bytes.

Validation: 37 focused advisor tests passed with mocked Responses API and temporary
SQLite files; no actual OpenAI or broker requests performed.
