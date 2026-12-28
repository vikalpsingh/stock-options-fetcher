"""Shared BNF-HCredit risk limits for rendering, execution and replay."""

HC_EXECUTION_MAX = 50_000


def hcredit_limits(settings, lots):
    # BNF-HCredit alone permits higher transient and standalone exposure.
    # A larger wing or hedge debit can be lost before the basket is complete.
    # Keep the completed basket budget and portfolio rules independent.
    cap=min(HC_EXECUTION_MAX,settings['loss']*lots)
    return {k:min(cap,settings[k]) for k in ('stage','pe','ce')}
