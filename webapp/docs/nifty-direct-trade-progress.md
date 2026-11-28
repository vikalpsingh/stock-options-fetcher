# NIFTY TRADE shortcut — 19 November 2026

Implemented: adjacent side-specific TRADE buttons, fresh ALLOW gating in UI and
server ticket construction, exact parent lots and contracts via existing quick
pair review, existing countdown/popup, mindset message. Direct TRADE cannot use
skip-directional-advice to bypass its ALLOW condition. Existing execution guards
and hedge-fill-before-SELL sequencing remain unchanged.

Not implemented: automatic continuation after hedge fills, persistent minute
repricing, simplified acknowledgement flow. No live orders or runtime settings
modified. This is the first stage, not the completed requested workflow.

Validation: two new tests passed. Focused regression: 28 passed, two failed in
existing popup tests (saved-review countdown control missing, timestamp expectation
uses old format). These failures remain unresolved; do not claim a clean suite.
Four changed modules compiled. Git status unavailable due parent path error.
