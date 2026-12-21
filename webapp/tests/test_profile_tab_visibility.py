from pathlib import Path

SOURCE = Path("app.py").read_text(encoding="utf-8-sig")
start = SOURCE.index("PROFILE_TAB_OPTIONS:")
end = SOURCE.index("\ndef blank_kite_profile(", start)
scope = {"Any": object, "selected_kite_profile_name": lambda name: name,
         "blank_kite_profile": lambda name: {}}
exec(compile(SOURCE[start:end], "profile_tabs", "exec"), scope)
normalize = scope["normalize_profile_visible_tabs"]
visible = scope["kite_profile_visible_tabs"]


def test_explicit_selection_overrides_feature_flags_and_is_profile_specific():
    profiles = {
        "A": {"VISIBLE_TABS": ["trade"], "NIFTY_INCOME_ENABLED": True,
              "NIFTY_GROW_ENABLED": True},
        "B": {"VISIBLE_TABS": ["nifty-2", "nifty-grow"]},
    }
    assert visible("A", profiles) == {"home", "kite-setup", "trade"}
    assert visible("B", profiles) == {"home", "kite-setup", "nifty-2", "nifty-grow"}


def test_empty_selection_does_not_restore_optional_defaults():
    assert normalize([]) == ["home", "kite-setup"]
    assert normalize(["invalid"]) == ["home", "kite-setup"]
    assert normalize(None) == list(scope["DEFAULT_PROFILE_VISIBLE_TABS"])
    assert normalize("trade,trade,unknown") == ["home", "kite-setup", "trade"]


def test_all_selectable_tabs_round_trip_and_client_does_not_force_nifty():
    for tab_id in scope["PROFILE_TAB_IDS"]:
        assert set(normalize([tab_id])) == {"home", "kite-setup", tab_id}
    assert "visibleTabs.add('nifty-income')" not in SOURCE
    assert "visibleTabs.add('nifty-2')" not in SOURCE
    assert "visibleTabs.add('nifty-grow')" not in SOURCE


def test_shanti_missing_and_saved_navigation():
    legacy = ("home positions research chart trade agentic-dhan place order-management "
              "investing equity ipo value-stock kite-spreads dhan-it pnl income-growth "
              "income nifty-grow commodity gpt kite-setup").split()
    wanted = ["ce-income" if k=="place" else k for k in legacy if k!="income-growth"]
    assert len(wanted)==20
    assert list(scope["SHANTI_STOCK_TABS"])==wanted
    assert [k for k,_ in scope["profile_navigation"]("Shanti",visible("Shanti",{"Shanti":{}}))]==wanted
    for saved in (legacy, [], ["positions"], ["income","trade"]):
        assert visible("Shanti",{"Shanti":{"VISIBLE_TABS":saved}})==set(saved)|{"home","kite-setup"}
    assert visible("Other",{"Other":{}})==set(scope["DEFAULT_PROFILE_VISIBLE_TABS"])


def test_shanti_migration_and_rollback():
    import ast, threading
    import pytest
    settings = {"kite_profiles":{"Shanti":{"VISIBLE_TABS":["place","income-growth","trade","income"]},
                                 "Other":{"VISIBLE_TABS":[]}}}
    ns = dict(scope, SETTINGS_LOCK=threading.RLock(), KITE_PROFILE_NAMES=["Shanti","Other"],DEFAULT_KITE_PROFILE="Shanti",
              DEFAULT_KITE_ENV={"KITE_CONFIRM_LIVE_ORDER":"NO","KITE_API_KEY":"","KITE_API_SECRET":"","KITE_ACCESS_TOKEN":""},
              env_value=lambda k:"", default_nifty_income_enabled_for_profile=lambda n:False,
              default_nifty_grow_enabled_for_profile=lambda n:False,load_app_settings=lambda:settings,
              save_app_settings=settings.update)
    names = {"save_shanti_navigation","load_kite_profiles","blank_kite_profile","shanti_default_kite_profile",
             "profile_flag","save_kite_profile","kite_profile_nifty_income_enabled"}
    nodes = [n for n in ast.parse(SOURCE[SOURCE.index("def profile_flag("):SOURCE.index("def kite_profile_values_from_state(")]).body if isinstance(n,ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),"isolated","exec"),ns)
    original = ns["load_kite_profiles"]()["Shanti"]["VISIBLE_TABS"]
    ns["save_shanti_navigation"](original,ns["SHANTI_STOCK_TABS"])
    assert "selected_kite_profile" not in settings
    with pytest.raises(ValueError):
        ns["save_shanti_navigation"](original,ns["SHANTI_STOCK_TABS"])
    profiles = ns["load_kite_profiles"]()
    assert not ns["kite_profile_nifty_income_enabled"]("Shanti",profiles)
    assert visible("Other",profiles)=={"home","kite-setup"}
    assert profiles["Shanti"]["PREVIOUS_TABS"]==original
    ns["save_shanti_navigation"](profiles["Shanti"]["VISIBLE_TABS"],original)
    assert ns["load_kite_profiles"]()["Shanti"]["VISIBLE_TABS"]==original
    ns["save_kite_profile"]("Shanti",{"VISIBLE_TABS":original})
    assert ns["load_kite_profiles"]()["Shanti"]["VISIBLE_TABS"]==original
