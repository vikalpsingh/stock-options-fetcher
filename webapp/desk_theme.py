"""Shared presentation for Income Desk pages. Callers supply only visible tabs."""
from html import escape
from pathlib import Path

STYLE = '<style id="desk-theme">' + Path(__file__).with_suffix('.css').read_text(encoding='utf8') + '</style>'


def masthead(account, profile_class="", hint=""):
    status = f'<span>{escape(hint)}</span>' if hint else ""
    return f"""  <div role="banner" id="desk-banner">
    <div class="header-inner">
    <div class="brand-block">
      <div class="brand-mark">विकल्प</div>
      <div>
        <strong class="desk-title">Income Desk</strong>
        <p>Wheel income, positions, ETF actions, and calm execution.</p>
        <div class="profile-header-pill {profile_class}">
          Kite profile: <strong>{escape(account)}</strong>
          {status}
        </div>
      </div>
    </div>
    <div class="blessing">&#2384; | Jai Sri Ram | Jai Laxmi Mata</div>
    <p class="naval-quote">"Trade money for time, not time for money. You're going to run out of time first." <strong>- Naval</strong></p>
    </div>
  </div>
"""


def navigation_links(navigation, active_route):
    routes = {"nifty-grow": "nifty-plus", "place": "", "order-management": "orders",
              "nifty-income": "nifty-income/legacy"}
    links = []
    for key, label in navigation:
        route = routes.get(key, key)
        current = route == active_route
        links.append(
            f'<a class="desk-tab tab-button{" active" if current else ""}" '
            f'data-tab="{escape(key)}" href="/{escape(route)}"'
            + (' aria-current="page"' if current else '') + f'>{escape(label)}</a>'
        )
    return "".join(links)


def desk_header(account, tabs, active_tab="nifty-2"):
    return (STYLE + masthead(account) + '<main id="desk-content">'
            '<nav id="desk-navigation" class="desk-tabs" aria-label="Income Desk tabs">'
            + navigation_links(tabs, active_tab) + '</nav>')

def render_hcredit_page(page, account, tabs, active_tab):
    """Keep the nav element in the templates for servers still injecting links only."""
    body = masthead(account) + '<main id="desk-content">'
    return (page.replace('</head><body>', STYLE + '</head><body>' + body, 1)
            .replace('@NAV@', navigation_links(tabs, active_tab), 1)
            .replace('@ACCOUNT@', escape(account)).encode())
