from pathlib import Path

SOURCE = Path("app.py").read_text(encoding="utf-8-sig")
start = SOURCE.index("PROFILE_TAB_OPTIONS:")
end = SOURCE.index("\ndef blank_kite_profile(", start)
scope = {"Any": object, "selected_kite_profile_name": lambda name: name,
         "blank_kite_profile": lambda name: {}}
exec(compile(SOURCE[start:end], "profile_tabs", "exec"), scope)
normalize = scope["normalize_profile_visible_tabs"]
visible = scope["kite_profile_visible_tabs"]


def test_nifty_tab_labels_keep_existing_profile_keys():
    labels = {key: label for key, label, _ in scope["PROFILE_TAB_OPTIONS"]}
    for key, name in (("nifty-2", "NIFTY-Positions"), ("nifty3", "NIFTY-Research")):
        assert labels[key] == name
        assert f'tab_button("{key}", "{name}",' in SOURCE
        assert key in normalize([key])
    assert labels["nifty-grow"] == "NIFTY+"


def test_nifty_tabs_follow_position_in_both_header_orders():
    for profile in ("Monika", "Shanti"):
        for enabled in (["nifty-2", "nifty3", "nifty-grow", "nifty-hcredit", "banknifty", "bnf-hcredit"],
                        ["nifty3", "nifty-grow", "banknifty"], ["nifty-2"], ["nifty3"], []):
            tabs = {"home", "positions", "chart", "ce-income", *enabled}
            keys = [key for key, _ in scope["profile_navigation"](profile, tabs)]
            assert keys == ["home", "positions", *enabled, "chart", "ce-income"]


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
    header = [key for key in wanted if key != "nifty-grow"]
    header.insert(header.index("positions")+1, "nifty-grow")
    assert [k for k,_ in scope["profile_navigation"]("Shanti",visible("Shanti",{"Shanti":{}}))]==header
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


def test_hcredit_profile_checkbox_and_navigation():
    import html
    from banknifty.hcredit import render
    from banknifty.ui import navigation_links
    from banknifty.index_spec import BANK
    start = SOURCE.index("def render_profile_tab_configuration(")
    ns = dict(scope, html=html)
    exec(SOURCE[start:SOURCE.index("\ndef ", start + 1)], ns)
    for selected in ([], ["banknifty"], ["bnf-hcredit"], ["banknifty", "bnf-hcredit"]):
        tabs = visible("A", {"A": {"VISIBLE_TABS": selected}})
        enabled = "bnf-hcredit" in selected
        configuration = ns["render_profile_tab_configuration"](tabs)
        assert configuration.count('value="bnf-hcredit"') == 1
        assert ('value="bnf-hcredit" checked' in configuration) == enabled
        navigation = scope["profile_navigation"]("A", tabs)
        for route in ("banknifty", "nifty-plus"):
            assert navigation_links(navigation, route).count('href="/bnf-hcredit"') == int(enabled)
        if enabled:
            page = render(navigation, "A", BANK).decode()
            assert 'href="/bnf-hcredit" aria-current="page"' in page
            assert ('href="/banknifty"' in page) == ("banknifty" in selected)
            assert 'href="/kite-setup"' in page
    assert 'tab_button("bnf-hcredit", "BNF-HCredit"' in SOURCE
    assert "'bnf-hcredit': '/bnf-hcredit'" in SOURCE


def test_hcredit_route_has_independent_page_and_action_access(monkeypatch):
    import textwrap
    from types import SimpleNamespace
    from banknifty import nse_reference
    start = SOURCE.index("    def send_banknifty(")
    ns = dict(selected_kite_profile_name=lambda: "A",
              kite_profile_visible_tabs=lambda account: {"bnf-hcredit"},
              profile_navigation=scope["profile_navigation"])
    exec(textwrap.dedent(SOURCE[start:SOURCE.index("\n    def ", start + 1)]), ns)
    monkeypatch.setattr(nse_reference, "refresh", lambda *args, **kwargs: None)
    ns.update(datetime=SimpleNamespace(now=lambda tz: None), INDIA_TIME_ZONE=None)
    errors, pages = [], []
    handler = SimpleNamespace(send_json=errors.append, send_response=lambda *_: None,
                              send_header=lambda *_: None, end_headers=lambda: None,
                              wfile=SimpleNamespace(write=pages.append))
    ns["send_banknifty"](handler, hcredit=True)
    assert len(pages) == 1 and not errors
    ns["send_banknifty"](handler)
    assert "BANKNIFTY" in errors.pop()["error"]
    ns["kite_profile_visible_tabs"] = lambda account: {"banknifty"}
    for action in (None, "monitor"):
        ns["send_banknifty"](handler, action, hcredit=True)
        assert "BNF-HCredit" in errors.pop()["error"]


def test_hcredit_render_with_preloaded_strategy():
    """A long-running desk may have imported strategy before HCredit was opened."""
    import subprocess
    import sys
    subprocess.run([sys.executable, "-c", """
import banknifty.strategy as strategy
for name in ('HC_EXECUTION_MAX', 'hcredit_limits'):
    vars(strategy).pop(name, None)
from banknifty import hcredit
page = hcredit.render([('bnf-hcredit', 'BNF-HCredit')], 'mock', None).decode()
assert 'BNF-HCredit' in page
assert "Number('50000')" in page
assert hcredit.settings({})['stage'] == 50000
"""], check=True)
