"""End-to-end purchase bill checks (test pass over PRs 18-22): typed lines with qty, rate before / with GST,
discount % and ₹, CGST+SGST or IGST, MRP with a discount on the MRP, the final purchase rate and profit, and
editing or cancelling a saved bill (stock, item cost and what is owed follow)."""

import re

import supplier_doc as sd
from sqlalchemy import select
from test_flow import OWNER
from test_purchases import _form_of, _web_shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import pricing, purchases, stock
from app.models import Item, PurchaseBill


def _post(web, lines, *, supplier=sd.SELLER, gstin=sd.SELLER_GSTIN, doc_no="P-1", mode="excl", **extra):
    data = {"csrf": page_csrf(web, "/app/purchases/new"), "kind": "purchase", "s_name": supplier, "s_gstin": gstin,
            "doc_no": doc_no, "doc_date": "2026-12-01", "price_mode": mode, "add_items": "1", "set_prices": "1",
            "confirm_prices": "1"} | extra
    for i, ln in enumerate(lines):
        data |= {f"{k}{i}": v for k, v in ln.items()}
    return web.post("/app/purchases", data=data)


def _item(db, b, name):
    db.expire_all()
    return db.scalar(select(Item).where(Item.business_id == b.id, Item.name == name))


def _qty(db, b, name):
    return next(r.qty for r in stock.summary(db, b) if r.item.name == name)


FAN = {"item": "Ceiling Fan 1200mm", "qty": "4", "rate": "1000", "gst": "18", "disc_pct": "10", "sell": "1416"}
BULB = {"item": "LED Bulb 9W", "qty": "10", "rate": "100", "gst": "18", "disc_amt": "50"}


def test_typed_bill_gst_discounts_final_rate_and_profit(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _post(web, [FAN, BULB])
    assert "Saved in the books: ₹5,369" in r.text
    pb = db.scalar(select(PurchaseBill))
    fan, bulb = pb.lines
    assert (fan["gross_paise"], fan["discount_paise"], fan["taxable_paise"]) == (400000, 40000, 360000)
    assert (fan["cgst_paise"], fan["sgst_paise"], fan["igst_paise"], fan["total_paise"]) == (32400, 32400, 0, 424800)
    assert (bulb["discount_paise"], bulb["taxable_paise"], bulb["cgst_paise"], bulb["total_paise"]) == (
        5000, 95000, 8550, 112100)
    assert pb.itc and (pb.cgst_paise, pb.sgst_paise, pb.total_paise) == (40950, 40950, 536900)
    s = purchases.get_supplier(db, b, pb.supplier_id)
    assert purchases.owed(db, s) == 536900
    it = _item(db, b, "Ceiling Fan 1200mm")
    assert it.cost_paise == 90000 and not it.cost_incl_gst  # final purchase rate: after 10 %, GST claimed back
    assert it.price_paise == 120000  # Sell at ₹1,416 with GST = ₹1,200 before GST
    assert it.purchase_paise == 100000
    assert _qty(db, b, "Ceiling Fan 1200mm") == 4 and _qty(db, b, "LED Bulb 9W") == 10
    # the profit shown on the form: ₹1,200 (GST backed out) less ₹900 = ₹300 a piece, 33.3 % on cost
    html = web.get(f"/app/purchases/{pb.id}/edit").text
    assert "Profit ₹300 per piece (33.3%)" in html


def test_supplier_from_another_state_is_igst(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    assert "Saved in the books: ₹4,248" in _post(web, [FAN], gstin=sd.SELLER_GSTIN_OTHER_STATE).text
    pb = db.scalar(select(PurchaseBill))
    assert (pb.cgst_paise, pb.sgst_paise, pb.igst_paise) == (0, 0, 64800)


def test_mrp_bill_with_discount_on_mrp(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    line = {"item": "Kettle 1L", "qty": "2", "rate": "590", "gst": "18", "disc_pct": "10"}
    assert "Saved in the books: ₹1,062" in _post(web, [line], mode="mrp").text
    pb = db.scalar(select(PurchaseBill))
    ln = pb.lines[0]
    assert (ln["taxable_paise"], ln["cgst_paise"], ln["sgst_paise"], ln["total_paise"]) == (90000, 8100, 8100, 106200)
    it = _item(db, b, "Kettle 1L")
    assert it.mrp_paise == 59000 and it.cost_paise == 45000
    assert it.purchase_paise == 50000  # the rate before GST, not the MRP with GST in it


def test_edit_keeps_mrp_rates_and_percent_discounts(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    line = {"item": "Kettle 1L", "qty": "2", "rate": "590", "gst": "18", "disc_pct": "10"}
    _post(web, [line], mode="mrp")
    old = db.scalar(select(PurchaseBill))
    html = web.get(f"/app/purchases/{old.id}/edit").text
    assert re.search(r'<option value="incl" selected', html)  # rates are shown the way they were typed
    assert re.search(r'name="rate0"[^>]*value="590"', html) and re.search(r'name="disc_pct0"[^>]*value="10"', html)
    form = _form_of(html) | {"price_mode": "incl", "qty0": "3", "ltot0": "", "cost0": ""}
    assert "Saved in the books: ₹1,593" in web.post("/app/purchases", data=form).text  # 3 x 531, still 10 % off
    assert _qty(db, b, "Kettle 1L") == 3


def test_edit_with_percent_discount_and_changed_qty(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [FAN])
    old = db.scalar(select(PurchaseBill))
    html = web.get(f"/app/purchases/{old.id}/edit").text
    assert re.search(r'name="disc_pct0"[^>]*value="10"', html)
    assert re.search(r'name="sell0"[^>]*value="1416"', html)  # Sell at from the item list, not left empty
    form = _form_of(html) | {"price_mode": "excl", "qty0": "3", "ltot0": "", "cost0": ""}
    assert "Saved in the books: ₹3,186" in web.post("/app/purchases", data=form).text  # 3 x 1,062
    db.expire_all()
    new = db.scalar(select(PurchaseBill).where(PurchaseBill.cancelled_at.is_(None)))
    assert new.doc_no == "P-1" and new.lines[0]["discount_paise"] == 30000
    assert _qty(db, b, "Ceiling Fan 1200mm") == 3
    assert purchases.owed(db, purchases.get_supplier(db, b, new.supplier_id)) == 318600
    assert _item(db, b, "Ceiling Fan 1200mm").price_paise == 120000  # unchanged price: nothing asked or changed


def test_cancel_puts_the_item_cost_back(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [FAN])
    _post(web, [FAN | {"disc_pct": "5"}], doc_no="P-2")  # dearer: ₹950 a piece
    assert _item(db, b, "Ceiling Fan 1200mm").cost_paise == 95000
    second = db.scalar(select(PurchaseBill).where(PurchaseBill.doc_no == "P-2"))
    web.post(f"/app/purchases/{second.id}/cancel", data={"csrf": page_csrf(web, f"/app/purchases/{second.id}")})
    it = _item(db, b, "Ceiling Fan 1200mm")
    assert it.cost_paise == 90000  # back to the bill still standing
    assert pricing.last_costs(db, b)[it.id] == 90000
    assert _qty(db, b, "Ceiling Fan 1200mm") == 4


def test_changed_purchase_rate_sets_the_discount(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    line = {"item": "Ceiling Fan 1200mm", "qty": "4", "rate": "1000", "gst": "18", "cost": "1003", "cost_was": "1180"}
    assert "Saved in the books: ₹4,012" in _post(web, [line]).text
    ln = db.scalar(select(PurchaseBill)).lines[0]
    assert (ln["price_paise"], ln["discount_paise"], ln["taxable_paise"]) == (100000, 60000, 340000)
