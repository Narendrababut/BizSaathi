"""Founder (2026-12-17): "check the successful applications in the market and adjust the UIs". Like the leading
Indian billing apps, the bottom bar is Home | Sales | Customers | Items | More, Home has big quick buttons, More is
grouped (Sales, Purchases and stock, Grow your business, Accounts and GST, Shop and app), and the Sales list shows one
month at a time with search, On credit / Paid and the month's total."""

import re
from datetime import UTC, datetime

from sqlalchemy import select
from test_flow import OWNER
from test_save_routes import _bill
from test_web import STAFF, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.models import Bill


def _tabs(html: str) -> list[tuple[str, bool]]:
    nav = html[html.index('<nav class="tabs">'):]
    nav = nav[:nav.index("</nav>")]
    return [(href, "on" in cls) for href, cls in re.findall(r'<a href="([^"]+)" class="([^"]*)"', nav)]


def test_bottom_bar_is_home_sales_customers_items_more(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    hrefs = [h for h, _ in _tabs(web.get("/app").text)]
    assert hrefs == ["/app", "/app/bills", "/app/customers", "/app/items", "/app/more"]
    for path, on in (("/app", "/app"), ("/app/bills", "/app/bills"), ("/app/bills/new", "/app/bills"),
                     ("/app/items", "/app/items"), ("/app/stock", "/app/items"), ("/app/customers", "/app/customers"),
                     ("/app/leads", "/app/more"), ("/app/settings", "/app/more")):
        lit = [h for h, o in _tabs(web.get(path).text) if o]
        assert lit == [on], path


def test_home_has_quick_buttons(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    html = web.get("/app").text
    for href in ("/app/bills/new", "/app/purchases/new", "/app/customers", "/app/leads", "/app/promote"):
        assert 'class="tile' in html and f'href="{href}"' in html, href


def test_more_is_grouped_and_staff_see_only_their_links(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    html = web.get("/app/more").text
    for head in ("Sales", "Purchases and stock", "Grow your business", "Accounts and GST", "Shop and app"):
        assert f"<h2>{head}</h2>" in html
    for href in ("/app/leads", "/app/promote", "/app/customers", "/app/payments", "/app/settings/bill",
                 "/app/suppliers"):
        assert f'href="{href}"' in html
    assert 'href="/app/books/year-end"' not in html  # it lives in Books (was in both)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    html = web.get("/app/more").text
    assert 'href="/app/leads"' in html and 'href="/app/bills"' in html
    for href in ("/app/promote", "/app/books", "/app/settings", "/app/purchases", "/app/gst"):
        assert f'href="{href}"' not in html, href
    assert "<h2>Accounts and GST</h2>" not in html  # a group with nothing for staff isn't shown
    home = web.get("/app").text
    assert 'href="/app/purchases/new"' not in home and 'href="/app/promote"' not in home


def test_sales_list_month_search_status_and_total(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _bill(web)  # Ramesh, on credit, 700
    _bill(web, new_name="", contact_id="walkin", pay="cash", qty0="1")  # paid, 350
    old = db.scalars(select(Bill).order_by(Bill.id)).first()
    html = web.get("/app/bills").text
    assert "Bills: 2 · Total ₹1,050" in html
    assert 'class="tag unpaid">On credit' in html and 'class="tag paid">Paid' in html
    assert "Bills: 0 · Total ₹0" in web.get("/app/bills?month=2026-11").text  # another month: none
    html = web.get("/app/bills?status=unpaid").text
    assert "Bills: 1 · Total ₹700" in html and f'href="/app/bills/{old.id}"' in html
    html = web.get("/app/bills?q=rame").text
    assert "Bills: 1 · Total ₹700" in html
    assert "Bills: 1 · Total ₹700" in web.get(f"/app/bills?q={old.number}").text
    assert web.get("/app/bills?month=bad").status_code == 200  # a bad month shows this month
    old.created_at = datetime(2026, 11, 20, 6, 0, tzinfo=UTC)
    db.commit()
    assert "Bills: 1 · Total ₹700" in web.get("/app/bills?month=2026-11").text
