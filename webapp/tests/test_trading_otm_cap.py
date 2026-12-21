"""Exercise TRADING and Kite Setup with in-memory settings and no app startup."""
import ast
from datetime import date
import math
from pathlib import Path
import re
from typing import Any

import pytest


@pytest.fixture(scope="module")
def trading_code():
    path = Path(__file__).resolve().parents[1] / "app.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    names = {
        "load_kite_profiles", "save_kite_profile", "selected_kite_profile_name",
        "normalize_kite_profile_name", "validate_trading_otm_cap",
        "cap_trading_option_rows_by_otm", "option_symbol_parts",
    }
    tree.body = [
        node for node in tree.body
        if (isinstance(node, ast.FunctionDef) and node.name in names)
        or (isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", "") == "MAX_TRADING_ORDER_OTM_PERCENT")
    ]
    return compile(tree, str(path), "exec")


@pytest.fixture
def trading(trading_code):
    settings = {}
    ns = dict(
        Any=Any, date=date, math=math, re=re, MONTH_CODES={"JAN": 1},
        INDEX_WEEKLY_SYMBOL_UNDERLYINGS=["NIFTY"],
        KITE_PROFILE_NAMES=["A", "B"], DEFAULT_KITE_PROFILE="A", DEFAULT_KITE_ENV={},
        load_app_settings=lambda: settings, save_app_settings=settings.update,
        blank_kite_profile=lambda name: {}, shanti_default_kite_profile=dict,
        profile_flag=lambda value, default: bool(value),
        default_nifty_income_enabled_for_profile=lambda name: False,
        default_nifty_grow_enabled_for_profile=lambda name: False,
        normalize_profile_visible_tabs=lambda tabs: tabs or [],
        cached_kite_quote=lambda *args, **kwargs: {"NSE:PGEL": 538.87},
        quote_ltp=float, cached_kite_instruments=lambda *args: [],
        expiry_date_for_parts=lambda parts: date(2027, 1, 25),
    )
    exec(trading_code, ns)
    return ns


def test_pgel_profile_persistence_and_fallback(trading):
    rows = [{"tradingsymbol": "PGEL27JAN610CE"}]
    cap = trading["cap_trading_option_rows_by_otm"]
    save = trading["save_kite_profile"]
    assert trading["MAX_TRADING_ORDER_OTM_PERCENT"] == 15
    assert cap(rows, object())[0] == rows
    save("A", {"TRADING_MAX_OTM_PERCENT": "12.5"})
    save("A", {})
    with pytest.raises(ValueError, match="13.20% OTM, above the 12.5% cap"):
        cap(rows, object())
    save("B", {})
    assert cap(rows, object())[0] == rows
    save("A", {"TRADING_MAX_OTM_PERCENT": "16.25"})
    assert cap([{"symbol": "PGEL27JAN625CE"}], object())[1][0]["adjusted"] is False


@pytest.mark.parametrize("side,far,edge", [("CE", 120, 115), ("PE", 80, 85)])
def test_same_expiry_replacement_and_exact_boundary(trading, side, far, edge):
    trading["cached_kite_quote"] = lambda *args, **kwargs: {"NSE:PGEL": 100}
    contract = dict(name="PGEL", instrument_type=side, expiry=date(2027, 1, 25),
                    strike=edge, tradingsymbol=f"PGEL27JAN{edge}{side}")
    trading["cached_kite_instruments"] = lambda *args: [contract]
    cap = trading["cap_trading_option_rows_by_otm"]
    rows, info = cap([{"symbol": f"PGEL27JAN{far}{side}"}], object())
    assert info[0]["adjusted"] and rows[0]["symbol"] == contract["tradingsymbol"]
    assert not cap(rows, object())[1][0]["adjusted"]


@pytest.mark.parametrize("value", ["", "nan", "inf", -1, 0, 100.01, 15.001, None])
def test_invalid_cap_cannot_change_settings(trading, value):
    with pytest.raises(ValueError, match="TRADING maximum OTM"):
        trading["save_kite_profile"]("A", {"TRADING_MAX_OTM_PERCENT": value})
    assert not trading["load_app_settings"]()
