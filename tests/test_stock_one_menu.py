"""Founder (2026-12-18): "Stock adjustment menu and stock count menu ... merge, keep in 1 menu". More and the Stock
page have one "Stock count & adjust" entry; its page switches between Count shelves (set stock to what is counted)
and Add / remove (damaged, expired, lost, found...)."""

from test_flow import OWNER
from test_web import login
from test_web import web as web  # noqa: F401 - fixture


def test_one_menu_entry_for_count_and_adjust(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    more = web.get("/app/more").text
    assert more.count('href="/app/stock/count"') == 1
    assert 'href="/app/stock/adjust"' not in more
    assert "Stock count &amp; adjust" in more
    stock = web.get("/app/stock").text
    assert stock.count('href="/app/stock/count"') == 1 and 'href="/app/stock/adjust"' not in stock


def test_page_switches_between_count_and_adjust(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    for path, on, off in (("/app/stock/count", "/app/stock/count", "/app/stock/adjust"),
                          ("/app/stock/adjust", "/app/stock/adjust", "/app/stock/count")):
        html = web.get(path).text
        modes = html[html.index("data-stock-modes"):]
        modes = modes[:modes.index("</div>")]
        assert f'class="on" href="{on}" data-tabswap aria-current="page"' in modes, path  # replaces the page
        assert f'href="{off}"' in modes and "Count shelves" in modes and "Add / remove" in modes
        assert "Stock count &amp; adjust" in html  # same name in the top bar for both
