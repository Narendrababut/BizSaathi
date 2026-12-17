"""Screen-by-screen review (founder, 2026-12-17), the rest of the Top 10:
- New bill / Quotation: one customer search box (type, pick, or keep the name for a new customer) + Walk-in chip,
  instead of a dropdown of every customer; the old-bill date help is folded
- Bills, Customers, Items, Stock search as you type (form data-live), no Show button needed
- long help paragraphs folded behind "How it works"
- Expense / Purchase without accounting: one tap "Start accounting" that comes back to the same page
"""

from test_flow import OWNER
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import books, credit


def test_customer_find_returns_matches_with_dues(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    ravi = credit.create_contact(db, b, "Ravi Kumar", wa_id="919812345678")
    credit.create_contact(db, b, "Shravan")
    credit.add_entry(db, b, ravi, "credit", 50000, "cement")
    db.commit()
    items = web.get("/app/customers/find?q=ra").json()["items"]
    names = [i["name"] for i in items]
    assert names[0] == "Ravi Kumar" and "Shravan" in names  # name start first, then inside
    assert items[0]["id"] == ravi.id and items[0]["cust"] is True and "₹500" in items[0]["show"]
    assert web.get("/app/customers/find?q=12345").json()["items"][0]["id"] == ravi.id  # by phone digits
    assert web.get("/app/customers/find?q=").json()["items"] == []


def test_new_bill_has_search_box_not_dropdown(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    c = credit.create_contact(db, biz(db), "Ravi")
    db.commit()
    html = web.get("/app/bills/new").text
    assert '<select id="contact_id"' not in html and 'data-find="/app/customers/find"' in html
    assert "data-walkin" in html and '<details class="hint"><summary class="mut small">Entering an old bill?' in html
    html = web.get(f"/app/bills/new?contact={c.id}").text
    assert f'name="contact_id" value="{c.id}"' in html and 'value="Ravi"' in html
    assert "data-walkin" not in web.get("/app/quotes/new").text  # quotations always name a customer
    # a typed new name still makes a customer
    csrf = page_csrf(web, "/app/bills/new")
    r = web.post("/app/bills/new", data={"csrf": csrf, "contact_id": "", "new_name": "Mohan",
                                         "item0": "Cement", "qty0": "1", "rate0": "400", "paid": "1",
                                         "paid_via": "cash"})
    assert r.status_code == 200 and "/app/bills/" in str(r.url)


def test_lists_search_as_you_type(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    for path, rid in (("/app/customers", "lr-customers"), ("/app/bills", "lr-bills"), ("/app/items", "lr-items"),
                      ("/app/stock", "lr-stock")):
        html = web.get(path).text
        assert "data-live" in html and f'data-live-results id="{rid}"' in html, path


def test_help_folded(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    for path in ("/app/wanted", "/app/prices", "/app/stock/adjust", "/app/settings/bill", "/app/places"):
        assert "How it works</summary>" in web.get(path).text, path


def test_start_accounting_in_one_tap_from_expenses(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    b.books_from = None
    db.commit()
    html = web.get("/app/expenses").text
    assert 'action="/app/books/enable"' in html and 'name="next" value="/app/expenses"' in html
    assert 'action="/app/books/enable"' in web.get("/app/purchases/new").text
    r = web.post("/app/books/enable", data={"csrf": page_csrf(web, "/app/expenses"), "next": "/app/expenses"})
    assert "/app/expenses" in str(r.url) and "Accounting started" in r.text
    db.expire_all()
    assert books.is_on(biz(db))
    assert 'action="/app/books/enable"' not in web.get("/app/expenses").text


def test_start_accounting_never_goes_elsewhere(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    b.books_from = None
    db.commit()
    r = web.post("/app/books/enable", data={"csrf": page_csrf(web, "/app/books"), "next": "https://evil.example"})
    assert str(r.url).split("?")[0].endswith("/app/books")
