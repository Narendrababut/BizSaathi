"""Bill upload page + stock: a saved supplier bill adds its items to stock (new items join the item list when the
owner keeps the tick), a sales bill takes them out, and each bill page shows what it did to stock."""

from datetime import date

import supplier_doc as sd
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import TN, _shop
from test_purchases import _form_of, _upload, _web_shop
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit, purchases, stock
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseIn
from app.models import Bill, Item, PurchaseBill


def _qty(db, b, name):
    return next(r.qty for r in stock.summary(db, b) if r.item.name == name)


def test_purchase_adds_new_items_then_sale_takes_them_out(db):
    b = _shop(db, "regular")
    lines = [LineIn("Havells Switch 6A", "20", 4500, "8536", "pcs", 1800), LineIn("Freight", "0", 0)]
    added = stock.add_new_items(db, b, lines, NOW)
    assert added == ["Havells Switch 6A"]  # a zero-qty line is not a product
    it = db.scalar(select(Item).where(Item.name == "Havells Switch 6A"))
    assert (it.hsn, it.unit, it.gst_bp, it.purchase_paise) == ("8536", "pcs", 1800, 4500)
    assert stock.add_new_items(db, b, [LineIn("havells switch 6a", "5", 4500)], NOW) == []  # no duplicates
    pb = purchases.record(db, b, PurchaseIn("purchase", "TN Supplier", "P1", date(2026, 12, 9), lines[:1],
                                            supplier_gstin=TN), at=NOW)
    assert _qty(db, b, "Havells Switch 6A") == 20
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("HAVELLS SWITCH 6A", "3", 6000, "8536", "pcs", 1800),
                                           LineIn("Fitting charges", "1", 30000, "9987", "", 1800)], paid=False, at=NOW)
    assert _qty(db, b, "Havells Switch 6A") == 17
    moved, untracked = stock.effect(db, b, bill.items, bill_id=bill.id)
    assert [(m.name, m.qty, m.on_hand) for m in moved] == [("Havells Switch 6A", -3, 17)]
    assert untracked == ["Fitting charges"]
    moved, untracked = stock.effect(db, b, pb.lines, purchase_id=pb.id)
    assert [(m.qty, m.on_hand) for m in moved] == [(20, 17)] and untracked == []


def test_switched_off_item_is_not_added_again(db):
    b = _shop(db, "regular")
    db.add(Item(business_id=b.id, name="Old Fan", active=False))
    db.flush()
    assert stock.add_new_items(db, b, [LineIn("old fan", "2", 100000)], NOW) == []


def test_web_upload_page_layout_and_stock_from_purchase(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _upload(web, sd.pdf(sd.text_invoice()))
    html = r.text
    assert 'class="ln"' in html and 'class="ln-more"' in html and 'class="card wideform billform"' in html
    assert 'name="add_items" value="1"' in html and "new item" in html
    r = web.post("/app/purchases", data=_form_of(html))
    assert "new items added to your item list" in r.text
    assert "Stock" in r.text and "Gas Can R134 400g" in r.text
    db.expire_all()
    pb = db.scalar(select(PurchaseBill))
    names = {ln["name"] for ln in pb.lines}
    assert names <= {i.name for i in db.scalars(select(Item))}
    moved, untracked = stock.effect(db, b, pb.lines, purchase_id=pb.id)
    assert moved and not untracked and all(m.qty > 0 for m in moved)
    # the next upload shows the same lines as already in the stock list
    found = web.get("/app/items/find", params={"q": "gas can r134", "for": "purchase"}).json()["items"]
    assert found[0]["name"] == "Gas Can R134 400g"


def test_web_purchase_lines_always_join_the_item_list(web, fake_wa, db):
    """Purchase lines are never left outside the item master: even without the old tick, Save adds them."""
    _web_shop(db)
    login(web, fake_wa, OWNER)
    form = _form_of(_upload(web, sd.pdf(sd.text_invoice())).text)
    form.pop("add_items")
    r = web.post("/app/purchases", data=form)
    assert "Stock not changed for" not in r.text
    db.expire_all()
    assert db.scalar(select(Item)) is not None


def test_web_sales_bill_page_shows_stock_taken_out(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Bulb", "gst_rate": "12",
                                 "price": "50", "purchase": "30", "opening": "10"})
    form = web.get("/app/bills/new").text
    assert 'class="ln"' in form and "Sales bill" in form
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ramesh", "pay": "credit",
                                     "item0": "bulb", "qty0": "4", "rate0": "50", "item1": "Wire", "qty1": "1",
                                     "rate1": "20"})
    db.expire_all()
    b = biz(db)
    bill = db.scalar(select(Bill))
    page = web.get(f"/app/bills/{bill.id}").text
    assert "−4" in page or "-4" in page
    assert "Stock not changed for: Wire" in page and "takes its items out of stock" in page
    assert _qty(db, b, "Bulb") == 6
