"""Offline shell checks. Render synthetic pages without running application handlers."""
from pathlib import Path

from desk_theme import desk_header, masthead, navigation_links

TABS = [(k, k.upper()) for k in (
    "home", "chart", "banknifty", "nifty-grow", "nifty3", "bnf-hcredit",
    "nifty-hcredit", "nifty-2", "agentic-dhan", "ce-income", "kite-setup"
)]


def pages():
    import chart_ui
    import agentic_dhan_ui
    import ce_income_ui
    from banknifty import ui, hcredit, nifty_hcredit
    from nifty3 import ui as n3
    from nifty_options_engine import ui as nifty

    profile = "Demo & Co"
    return {
        "chart": chart_ui.render(TABS, profile).decode(),
        "banknifty": ui.render(TABS, profile).decode(),
        "nifty-grow": ui.render(TABS, profile, ui.PLUS).decode(),
        "nifty3": n3.render(TABS, profile).decode(),
        "bnf-hcredit": hcredit.render(TABS, profile, ui.BANK).decode(),
        "nifty-hcredit": nifty_hcredit.render(TABS, profile, ui.PLUS).decode(),
        "nifty-2": nifty.render_page(account_name=profile, navigation=TABS).decode(),
        "agentic-dhan": agentic_dhan_ui.render_page(profile, {}, navigation=TABS).decode(),
        "ce-income": '<style>' + ce_income_ui.STYLE + '</style>' + desk_header(profile, TABS, "ce-income"),
    }


def test_shell_and_active_route():
    for key, html in pages().items():
        for element in ("desk-banner", "desk-navigation", "desk-theme", "desk-content"):
            assert html.count(f'id="{element}"') == 1, (key, element)
        assert masthead("Demo & Co") in html, key
        nav = html.split('id="desk-navigation"', 1)[1].split('</nav>', 1)[0]
        assert nav.count('aria-current="page"') == 1, key
        assert f'class="desk-tab tab-button active" data-tab="{key}"' in nav
        assert nav.count('data-tab="') == len(TABS)
        assert 'href="/nifty-plus"' in nav


def test_home_uses_same_theme_and_profile_order():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf8")
    assert '{masthead(active_kite_profile, active_profile_class, active_profile_hint)}' in source
    assert 'for key, _ in profile_navigation(active_kite_profile, profile_visible_tabs)' in source
    assert 'id="desk-navigation" role="navigation"' in source
    assert 'from desk_theme import STYLE as DESK_STYLE, masthead' in source


def test_hidden_tabs_are_not_inserted_and_labels_escaped():
    links = navigation_links([("order-management", "Modify & Cancel")], "chart")
    assert 'href="/orders"' in links and 'Modify &amp; Cancel' in links
    assert 'chart' not in links
    assert '&lt;test&gt;' in masthead('<test>')


def test_hcredit_header_and_links_only_fallback():
    root = Path(__file__).resolve().parents[1] / "banknifty"
    rendered = pages()
    for name, tab in (("hcredit", "bnf-hcredit"), ("nifty_hcredit", "nifty-hcredit")):
        html = rendered[tab]
        assert html.index('id="desk-theme"') < html.index('</head>')
        assert html.index('id="desk-banner"') < html.index('id="desk-navigation"')
        template = (root / (name + ".html")).read_text(encoding="utf8")
        legacy = template.replace("@NAV@", '<a href="/home">Home</a><a href="/chart">Chart</a>')
        assert '<nav id="desk-navigation"' in legacy
        assert '><a href="/home">Home</a><a href="/chart">Chart</a></nav>' in legacy
        assert '@SAFE_NAME@' not in legacy
