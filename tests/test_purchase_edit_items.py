"""Founder asks (2026-12-15): edit a saved purchase bill, Sell at from the item list with a confirm before saving,
item category + brand on a clearer item list."""

import re

import supplier_doc as sd
from sqlalchemy import select
from test_flow import OWNER
from test_purchases import _form_of, _upload, _web_shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import purchases, stock
from app.models import Item, PurchaseBill


def _add_item(web, **f):
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "gst_rate": "18"} | f)


def test_saved_purchase_bill_can_be_edited(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    r = web.post("/app/purchases", data=_form_of(_upload(web, sd.pdf(sd.text_invoice())).text))
    assert "Saved in the books" in r.text
    old = db.scalar(select(PurchaseBill))
    assert f"/app/purchases/{old.id}/edit" in web.get(f"/app/purchases/{old.id}").text
    html = web.get(f"/app/purchases/{old.id}/edit").text
    assert "Edit purchase bill" in html and "Editing bill AC26INV0042" in html
    assert f'name="edit_of" value="{old.id}"' in html and 'value="AC26INV0042"' in html
    assert 'name="paid_via"' not in html  # an edit never pays the supplier again
    form = _form_of(html)
    assert form["item0"] == "Copper Coil 9mm Soft" and form["qty0"] == "5"
    form |= {"qty0": "4", "ltot0": "", "cost0": "", "written": ""}  # one coil less (printed total cleared)
    r = web.post("/app/purchases", data=form)
    assert "Saved in the books" in r.text
    db.expire_all()
    bills = list(db.scalars(select(PurchaseBill).order_by(PurchaseBill.id)))
    assert len(bills) == 2 and bills[0].cancelled_at is not None and bills[1].cancelled_at is None
    assert bills[1].doc_no == "AC26INV0042" and bills[1].total_paise < bills[0].total_paise
    s = purchases.get_supplier(db, b, bills[1].supplier_id)
    assert purchases.owed(db, s) == bills[1].total_paise  # only the corrected bill is owed
    coil = next(x for x in stock.summary(db, b) if x.item.name == "Copper Coil 9mm Soft")
    assert coil.qty == 4
    assert "be edited. Enter it again" in web.get(f"/app/purchases/{bills[0].id}/edit", follow_redirects=True).text


def test_sell_at_starts_from_the_item_list_and_changes_are_confirmed(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _add_item(web, name="Copper Coil 9mm Soft", price="1400")
    _add_item(web, name="Wall Bracket 40kg Steel", price="380")  # 448.40 with GST: shown as 448
    html = _upload(web, sd.pdf(sd.text_invoice())).text
    assert re.search(r'name="sell0"[^>]*value="1652"', html)  # ₹1,400 before GST = ₹1,652 with GST
    assert "your item list price ₹1,400" in html
    form = _form_of(html)
    del form["confirm_prices"]
    form["sell0"] = "1700"
    r = web.post("/app/purchases", data=form)
    assert "Confirm the sale prices before saving" in r.text and "₹1,652" in r.text and "₹1,700" in r.text
    assert "Wall Bracket" not in r.text.split("price-confirm")[1]  # unchanged prices aren't asked about
    assert db.scalar(select(PurchaseBill)) is None  # nothing saved yet
    r = web.post("/app/purchases", data=form | {"confirm_prices": "no"})
    assert "Saved in the books" in r.text
    db.expire_all()
    coil = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == "Copper Coil 9mm Soft"))
    assert coil.price_paise == 140000  # kept: the owner said no
    assert db.scalar(select(Item).where(Item.name == "Wall Bracket 40kg Steel")).price_paise == 38000
    pb = db.scalar(select(PurchaseBill))
    form2 = _form_of(web.get(f"/app/purchases/{pb.id}/edit").text) | {"sell0": "1770", "ltot0": "", "cost0": ""}
    r = web.post("/app/purchases", data=form2)
    assert "Saved in the books" in r.text
    db.expire_all()
    assert db.get(Item, coil.id).price_paise == 150000  # ₹1,770 with GST confirmed = ₹1,500 before GST


def test_item_list_has_category_brand_filter_and_edit(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    _add_item(web, name="Ceiling Fan 1200mm", category="Fans", brand="Havells", price="2500", hsn="8414")
    _add_item(web, name="Wire 1.5 sq mm", category="Wires", brand="Finolex", price="1800")
    _add_item(web, name="Tester", price="50")
    html = web.get("/app/items").text
    assert "Category" in html and "Profit %" in html and "In stock" in html
    assert "Brand" in web.get("/app/items/new").text
    assert html.index(">Fans <") < html.index(">Wires <") < html.index(">No category <")  # grouped, no category last
    assert "Havells" in html and "Finolex" in html
    fans = web.get("/app/items?cat=Fans").text
    assert "Ceiling Fan 1200mm" in fans and "Wire 1.5 sq mm" not in fans
    assert "Ceiling Fan" in web.get("/app/items?q=havells").text
    fan = db.scalar(select(Item).where(Item.name == "Ceiling Fan 1200mm"))
    edit = web.get(f"/app/items/{fan.id}").text
    assert f'name="item_id" value="{fan.id}"' in edit and 'value="Havells"' in edit and 'value="2500"' in edit
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "item_id": str(fan.id),
                                 "name": "Ceiling Fan 1200mm", "gst_rate": "18", "category": "Fans",
                                 "brand": "Crompton", "price": "2400"})
    db.expire_all()
    assert (db.get(Item, fan.id).brand, db.get(Item, fan.id).price_paise) == ("Crompton", 240000)
