"""Founder review 2026-12-18: Get payment had no page of its own, stock filters weren't clear, and the sales form
showed a Sales / Purchase switch while the Purchase tile didn't need one."""

from test_flow import OWNER
from test_phone_pass2 import _big_shop
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

from app.engines import credit
from app.models import Business


def test_get_payment_lists_who_owes_and_opens_the_payment_box(web, fake_wa, db):
    b = _big_shop(db, 5)
    login(web, fake_wa, OWNER)
    b = db.get(Business, b.id)
    owes = credit.create_contact(db, b, "Ravi", "919811100001", None)
    credit.create_contact(db, b, "Kala", "919811100002", None)
    credit.add_entry(db, b, owes, "credit", 25000, "goods")
    db.commit()
    home = web.get("/app").text
    assert 'href="/app/payments"' in home and "Sales bill" in home and "Purchase bill" in home
    page = web.get("/app/payments").text
    assert "Ravi" in page and "Kala" not in page and f'/app/customers/{owes.id}?pay=1#pay' in page
    assert "Kala" in web.get("/app/payments?q=kal").text  # a search finds anyone (an advance)
    box = web.get(f"/app/customers/{owes.id}?pay=1").text
    assert 'id="pay"' in box and "Due ₹250" in box and "autofocus" in box


def test_stock_filters_have_counts_a_line_on_what_they_show_and_none_left(web, fake_wa, db):
    _big_shop(db, 30)
    login(web, fake_wa, OWNER)
    page = web.get("/app/stock").text
    assert "Show items:" in page and "All (30)" in page and "None left (" in page and "items in this list" in page
    out = web.get("/app/stock?show=out").text
    assert "Items with 0 left." in out


def test_bill_forms_have_no_sales_purchase_switch(web, fake_wa, db):
    _big_shop(db, 3)
    login(web, fake_wa, OWNER)
    assert 'href="/app/purchases/new"' not in web.get("/app/bills/new").text
    assert 'href="/app/bills/new"' not in web.get("/app/purchases/new").text


def test_purchase_list_works_like_the_sales_list(web, fake_wa, db):
    import supplier_doc as sd
    from sqlalchemy import select
    from test_purchases import _form_of, _upload, _web_shop

    from app.models import PurchaseBill

    _web_shop(db)
    login(web, fake_wa, OWNER)
    web.post("/app/purchases", data=_form_of(_upload(web, sd.pdf(sd.text_invoice())).text))
    pb = db.scalar(select(PurchaseBill))
    month = pb.doc_date.strftime("%Y-%m")
    page = web.get(f"/app/purchases?month={month}").text
    assert "Past purchase bills" in page and 'href="/app/purchases/new?kind=return"' in page
    assert f'href="/app/purchases/{pb.id}"' in page and "Bills: 1" in page
    assert f'href="/app/purchases/{pb.id}"' not in web.get(f"/app/purchases?month={month}&kind=return").text
    assert f'href="/app/purchases/{pb.id}"' not in web.get(f"/app/purchases?month={month}&q=zzzz").text
    assert 'value="return" selected' in web.get("/app/purchases/new?kind=return").text
    more = web.get("/app/more").text
    assert 'href="/app/purchases/new"' in more and 'href="/app/purchases/upload"' not in more  # inside the bill screen
