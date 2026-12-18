"""Screen-by-screen review (founder, 2026-12-17: "keep it very simple, user friendly and very fast"), first five fixes:
- the big orange Speak button only on Home (it covered Save buttons and amounts); the top-bar mic stays everywhere
- credit / payment save at once, without the browser's "Are you sure?" pop-up, and show a one-tap Undo right after
- Home starts with today's money: sold today, collected today, due to you
- the green top bar names the page, not the shop, except on Home
- Year-end shows the real end of the year (31 Mar), not today's date
"""

from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import books, credit
from app.models import LedgerEntry


def _h1(html: str) -> str:
    top = html[html.index("<h1>") + 4:]
    return top[:top.index("</h1>")].strip()


def test_speak_button_only_on_home(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    assert 'class="mic-fab"' in web.get("/app").text
    for path in ("/app/expenses", "/app/wanted", "/app/promote", "/app/customers", "/app/settings", "/app/more"):
        html = web.get(path).text
        assert 'class="mic-fab"' not in html, path
        assert 'class="mic" data-voice-start' in html, path  # the top-bar mic is still there


def test_top_bar_names_the_page(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    shop = biz(db).name
    assert _h1(web.get("/app").text) == shop
    for path, name in (("/app/bills/new", "Sales bill"), ("/app/stock", "Stock"), ("/app/settings", "Shop settings"),
                       ("/app/expenses", "Expenses"), ("/app/quotes/new", "New quotation"), ("/app/more", "More"),
                       ("/app/customers", "Customers"), ("/app/books/year-end", "Year-end closing")):
        assert _h1(web.get(path).text) == name, path
    c = credit.create_contact(db, biz(db), "Ravi")
    db.commit()
    assert _h1(web.get(f"/app/customers/{c.id}").text) == "Ravi"  # a page's own heading still wins


def test_payment_saves_without_popup_and_offers_undo(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    c = credit.create_contact(db, biz(db), "Ravi")
    db.commit()
    page = web.get(f"/app/customers/{c.id}").text
    assert 'data-confirm="Received payment?"' not in page and 'data-confirm="Gave on credit?"' not in page
    assert "undo-bar" not in page
    r = web.post(f"/app/customers/{c.id}/entry", data={"csrf": page_csrf(web, f"/app/customers/{c.id}"),
                                                       "kind": "credit", "amount": "500", "note": "cement"})
    assert r.status_code == 200 and "added=1" in str(r.url)
    assert 'class="undo-bar"' in r.text and "Undo: cement ₹500" in r.text
    r = web.post(f"/app/customers/{c.id}/undo", data={"csrf": page_csrf(web, f"/app/customers/{c.id}")})
    db.expire_all()
    assert credit.balance(db, c) == 0
    assert len(db.scalars(select(LedgerEntry).where(LedgerEntry.contact_id == c.id)).all()) == 2  # reversal row
    assert "undo-bar" not in web.get(f"/app/customers/{c.id}").text


def test_home_starts_with_todays_money(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    c = credit.create_contact(db, biz(db), "Ravi")
    credit.add_entry(db, biz(db), c, "credit", 120000, "cement")
    db.commit()
    html = web.get("/app").text
    strip = html.index('<nav class="today"')
    assert strip < html.index('class="card tiles quick"')
    block = html[strip:html.index("</nav>", strip)]
    assert "Sales today" in block and "Collected today" in block and "₹1,200" in block
    assert 'href="/app/reports?p=today"' in block


def test_year_end_shows_the_real_year_end(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    if not books.is_on(b):
        from conftest import NOW
        books.enable(db, b, at=NOW)
    db.commit()
    page = web.get("/app/books/year-end?fy=2026-27").text
    assert "This year ends on 31 Mar 2027" in page
    assert "(so far)" in page and "opening balances of 2027-28" not in page
