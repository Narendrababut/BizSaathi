"""Phone-size walkthrough of every screen with mock data (founder, 2026-12-18: "Lot of issues I have identified, still
how many would be available?"). What the walk found and these tests hold in place:

- a purchase price typed WITH GST changed by itself once the item's GST % filled in (₹118 became ₹139.24)
- a customer name typed on New bill / quotation without tapping the suggestion made a second customer of that name
- "1 bills", "from 1 customers", "1 items were below zero" (English counts of one)
- a payment reminder button for a customer who can't get WhatsApp messages
- the visiting-card scan page said "Read the bill" and talked about bills
- the expense form always showed "New category name (only for + New category)"
"""

import layout_check as lc
import pytest
from sqlalchemy import func, select
from test_flow import OWNER
from test_purchases import _web_shop
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import credit
from app.models import Contact, Quote
from app.web.strings import t

try:
    import playwright  # noqa: F401
    HAVE_CHROME = bool(lc.chrome_path())
except ImportError:
    HAVE_CHROME = False


def _count(db, name):
    db.expire_all()
    return db.scalar(select(func.count()).select_from(Contact).where(Contact.name == name))


def test_typed_name_of_an_existing_customer_is_that_customer(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/bills/new")
    web.post("/app/customers/new", data={"csrf": csrf, "name": "Ramesh", "phone": "9840012345"})
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "ramesh ", "pay": "credit",
                                     "item0": "Cement", "qty0": "2", "rate0": "350"})
    web.post("/app/quotes/new", data={"csrf": page_csrf(web, "/app/quotes/new"), "new_name": "RAMESH",
                                      "item0": "Cement", "qty0": "1", "rate0": "350", "valid_days": "7"})
    assert _count(db, "Ramesh") == 1
    c = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    assert credit.balance(db, c) == 70000
    assert db.scalar(select(Quote)).contact_id == c.id


def test_two_customers_of_that_name_are_not_guessed(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    credit.create_contact(db, b, "Mohan")
    credit.create_contact(db, b, "Mohan")
    db.commit()
    r = web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Mohan", "pay": "credit",
                                         "item0": "Cement", "qty0": "2", "rate0": "350"})
    assert "more than one customer called Mohan" in r.text
    assert _count(db, "Mohan") == 2


def test_new_name_is_still_a_new_customer(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Selvi", "pay": "cash",
                                     "item0": "Cement", "qty0": "1", "rate0": "350"})
    assert _count(db, "Selvi") == 1


def test_english_counts_of_one():
    assert t("bills_n", "en", n=1) == "1 bill"
    assert t("from_customers", "en", n=1) == "from 1 customer"
    assert t("wanted_n", "en", n=1) == "1 thing to order"
    assert t("ye_negative", "en", n=1, names="Cement").startswith("1 item was below zero")
    assert t("from_customers", "en", n=11) == "from 11 customers"  # 11 is many
    assert t("bills_n", "hi", n=1) == "1 बिल"
    assert t("pur_items_added", "en", n=1) == "1 new item added to your item list."


def test_no_reminder_button_without_consent(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/customers/new")
    web.post("/app/customers/new", data={"csrf": csrf, "name": "Murugan", "phone": "9840099999"})
    c = db.scalar(select(Contact).where(Contact.name == "Murugan"))
    web.post(f"/app/customers/{c.id}/entry", data={"kind": "credit", "amount": "500", "csrf": csrf})
    page = web.get(f"/app/customers/{c.id}").text
    assert f'/app/customers/{c.id}/remind"' not in page and 'href="#wa-number"' in page
    web.post(f"/app/customers/{c.id}/phone", data={"csrf": csrf, "phone": "9840099999", "agreed": "1"})
    assert f'/app/customers/{c.id}/remind"' in web.get(f"/app/customers/{c.id}").text


def test_card_scan_page_talks_about_cards(web, fake_wa):
    login(web, fake_wa, OWNER)
    page = web.get("/app/customers/scan").text
    assert "Read the card" in page and "Read the bill" not in page and "Handwritten bills" not in page
    assert "Read the bill" in web.get("/app/bills/photo").text


def test_new_expense_category_box_only_when_picked(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _web_shop(db)
    page = web.get("/app/expenses").text
    assert 'data-show-if="cat:new" hidden' in page and "only for + New category" not in page


def test_purchase_view_has_no_empty_columns(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    lc.seed(web, db)
    from app.models import PurchaseBill
    pb = db.scalar(select(PurchaseBill))
    page = web.get(f"/app/purchases/{pb.id}").text
    assert "<th>HSN</th>" not in page and "Taxable ₹4,000" in page


@pytest.mark.skipif(not HAVE_CHROME, reason="needs Chrome + playwright")
def test_typed_purchase_price_with_gst_stays_when_gst_fills_in(web, fake_wa, db):
    """The owner types the item and at once the price WITH GST; the item's 18% arrives from the search a moment later.
    Before: the rate stayed at ₹118 and GST went on top again (₹139.24 a piece, ₹278.48 saved). Now ₹118 stays."""
    from playwright.sync_api import sync_playwright

    login(web, fake_wa, OWNER)
    lc.seed(web, db)  # "Cement bag" in the item list with GST 18%
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=lc.chrome_path(), args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": lc.WIDTH, "height": lc.HEIGHT}, is_mobile=True, has_touch=True,
                            service_workers="block")
        ctx.route("**/*", _route(web))
        page = ctx.new_page()
        page.goto("http://app.test/app/purchases/new")
        page.fill("input[name=item0]", "Cement bag")
        page.keyboard.press("Escape")
        page.fill("input[name=qty0]", "2")
        page.fill("input[name=cost0]", "118")
        page.wait_for_function("() => document.querySelector('input[name=gst0]').value === '18'")
        page.wait_for_timeout(200)
        got = {n: page.locator(f"input[name={n}]").input_value() for n in ("cost0", "rate0", "ltot0")}
        page.fill("input[name=gst0]", "12")  # GST changed by hand after the price: the price typed still stays
        page.wait_for_timeout(100)
        got12 = {n: page.locator(f"input[name={n}]").input_value() for n in ("cost0", "ltot0")}
        b.close()
    assert got == {"cost0": "118", "rate0": "100", "ltot0": "236"}
    assert got12 == {"cost0": "118", "ltot0": "236"}


def _route(client):
    import re

    def handle(route, request):
        url = request.url
        if not url.startswith("http://app.test"):
            return route.abort()
        kw = {"headers": {k: v for k, v in request.headers.items() if k.lower() not in ("host", "cookie")}}
        if request.method == "POST":
            kw["content"] = request.post_data_buffer
        r = client.request(request.method, re.sub(r"^https?://[^/]+", "", url), follow_redirects=False, **kw)
        headers = {k: v for k, v in r.headers.items()
                   if k.lower() not in ("content-length", "content-encoding", "transfer-encoding")}
        route.fulfill(status=r.status_code, headers=headers, body=r.content)
    return handle


def _h1(html):
    import re
    return " ".join(re.sub(r"<[^>]+>", " ", re.search(r"<h1>(.*?)</h1>", html, re.S).group(1)).split())


def test_single_records_are_named_in_the_top_bar(web, fake_wa, db):
    """A crawl of 144 screens: a single bill, purchase, supplier, quotation, stock item and place said only the list's
    name ("Bills", "Suppliers") in the top bar."""
    from app.models import Bill, Item, PurchaseBill, ShopPlace, Supplier
    login(web, fake_wa, OWNER)
    lc.seed(web, db)
    bill, pb, sup = db.scalar(select(Bill)), db.scalar(select(PurchaseBill)), db.scalar(select(Supplier))
    item = db.scalar(select(Item).where(Item.name == "Cement bag"))
    q, place = db.scalar(select(Quote)), db.scalar(select(ShopPlace))
    assert _h1(web.get(f"/app/bills/{bill.id}").text) == f"Bill {bill.invoice_no}"
    assert _h1(web.get(f"/app/purchases/{pb.id}").text) == "Purchase bill P-1"
    assert _h1(web.get(f"/app/suppliers/{sup.id}").text) == sup.name
    assert _h1(web.get(f"/app/quotes/{q.id}").text) == f"Quotation {q.number}"
    assert _h1(web.get(f"/app/stock/{item.id}").text) == "Cement bag"
    assert _h1(web.get(f"/app/places/{place.id}").text) == "Rack 3"
    assert web.get(f"/app/bills/{bill.id}").text.count(f'/app/bills/{bill.id}/delete"') == 1


def test_back_from_a_payment_goes_to_get_payment(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    lc.seed(web, db)
    c = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    page = web.get(f"/app/customers/{c.id}?pay=1").text
    assert 'href="/app/payments" class="back"' in page and 'name="from" value="payments"' in page
    r = web.post(f"/app/customers/{c.id}/entry", data={"csrf": page_csrf(web, "/app/payments"), "kind": "payment",
                                                       "amount": "100", "via": "cash", "from": "payments"})
    assert 'href="/app/payments" class="back"' in r.text and "Undo" in r.text
    assert 'href="/app/customers" class="back"' in web.get(f"/app/customers/{c.id}").text
