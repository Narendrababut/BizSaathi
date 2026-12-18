"""Rates that include GST ("Rates include GST" ticked) and rates with GST added on top, worked through by hand:
₹118 including 18% = ₹100 taxable + ₹9 CGST + ₹9 SGST; ₹100 + 18% extra = ₹118. Sale prices from the item list are
kept before GST unless the shop types GST-inclusive prices (Settings), and a bill whose tick is the other way round
must put that price the bill's way: before this, a Fan at ₹100 + GST billed ₹100 in all (GST taken out of ₹100)
when "Rates include GST" was ticked, and a ₹118 MRP item billed ₹139.24 when it wasn't."""

from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import KA
from test_purchase_e2e import _post
from test_purchases import _web_shop
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import gst, pricing
from app.engines.gst import LineIn
from app.models import Bill, Business, Item, PurchaseBill


def _t(lines, **kw):
    t = gst.compute(lines, **kw)
    return t.taxable, t.cgst, t.sgst, t.igst, t.round_off, t.total


# ---------------- worked examples (engine) ----------------

def test_including_gst_118_is_100_plus_18():
    assert _t([LineIn("Fan", "1", 11800, gst_bp=1800, incl=True)]) == (10000, 900, 900, 0, 0, 11800)
    assert _t([LineIn("Fan", "1", 11800, gst_bp=1800, incl=True)], intra=False) == (10000, 0, 0, 1800, 0, 11800)
    assert _t([LineIn("Rice", "1", 10500, gst_bp=500, incl=True)]) == (10000, 250, 250, 0, 0, 10500)


def test_gst_extra_100_is_118():
    assert _t([LineIn("Fan", "1", 10000, gst_bp=1800)]) == (10000, 900, 900, 0, 0, 11800)
    assert _t([LineIn("Fan", "1", 10000, gst_bp=1800)], intra=False) == (10000, 0, 0, 1800, 0, 11800)
    assert _t([LineIn("Fan", "3", 10000, gst_bp=1800)]) == (30000, 2700, 2700, 0, 0, 35400)


def test_discounts_both_ways():
    # 3 x ₹118 incl., 10% off = ₹318.60 paid; taxable = 318.60 / 1.18 = ₹270; round off to ₹319
    assert _t([LineIn("Fan", "3", 11800, gst_bp=1800, discount=("pct", 1000), incl=True)]) == (
        27000, 2430, 2430, 0, 40, 31900)
    # 3 x ₹100 + GST, 10% off = ₹270 taxable + ₹48.60 GST = ₹318.60 -> ₹319: the same bill
    assert _t([LineIn("Fan", "3", 10000, gst_bp=1800, discount=("pct", 1000))]) == (27000, 2430, 2430, 0, 40, 31900)


def test_odd_amount_gst_split_adds_up():
    t = gst.compute([LineIn("Soap", "1", 4999, gst_bp=1800, incl=True)], round_rupee=False)
    assert (t.taxable, t.cgst, t.sgst, t.total) == (4236, 381, 382, 4999)


# ---------------- item list prices on a bill ticked the other way ----------------

def test_for_bill_converts_only_when_the_ways_differ():
    excl_shop = Business(gstin=KA, gst_scheme="regular", prices_incl_gst=False)
    incl_shop = Business(gstin=KA, gst_scheme="regular", prices_incl_gst=True)
    plain = Business(gstin=None, prices_incl_gst=False)
    assert pricing.for_bill(10000, 1800, excl_shop, True) == 11800
    assert pricing.for_bill(10000, 1800, excl_shop, False) == 10000
    assert pricing.for_bill(11800, 1800, incl_shop, False) == 10000
    assert pricing.for_bill(11800, 1800, incl_shop, True) == 11800
    assert pricing.for_bill(10000, 0, excl_shop, True) == 10000  # no GST on the item
    assert pricing.for_bill(10000, 1800, plain, True) == 10000  # shop doesn't charge GST


def _shop(web, fake_wa, db, incl: bool):
    login(web, fake_wa, OWNER)
    data = {"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular", "gstin": KA}
    if incl:
        data["prices_incl_gst"] = "1"
    web.post("/app/settings", data=data)
    b = biz(db)
    db.add(Item(business_id=b.id, name="Fan", price_paise=11800 if incl else 10000, gst_bp=1800, hsn="8414",
                unit="pcs"))
    db.commit()
    return b


def _bill(web, db, **extra) -> Bill:
    data = {"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi", "item0": "Fan", "qty0": "1"} | extra
    web.post("/app/bills/new", data=data)
    db.expire_all()
    return db.scalar(select(Bill).order_by(Bill.id.desc()))


def test_item_price_before_gst_on_a_bill_with_rates_including_gst(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)
    for extra in ({}, {"incl": "1"}, {"rate0": "100"}, {"rate0": "118", "incl": "1"}):
        bill = _bill(web, db, **extra)
        assert (bill.total_paise, bill.cgst_paise, bill.sgst_paise) == (11800, 900, 900), extra
        assert bill.items[0]["taxable_paise"] == 10000


def test_item_price_including_gst_on_a_bill_with_gst_extra(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=True)
    for extra in ({"incl": "1"}, {}, {"rate0": "100"}, {"rate0": "118", "incl": "1"}):
        bill = _bill(web, db, **extra)
        assert (bill.total_paise, bill.cgst_paise, bill.sgst_paise) == (11800, 900, 900), extra


def test_typed_rate_is_read_the_way_the_tick_says(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)
    assert _bill(web, db, rate0="200", incl="1").total_paise == 20000  # ₹200 with GST in it
    assert _bill(web, db, rate0="200").total_paise == 23600  # ₹200 + 18%


def test_bill_form_rates_are_with_gst_and_before_gst_beside(web, fake_wa, db):
    # founder 2026-12-18 "make the rates simple": no tick any more; a GST bill's rate is the price per piece with
    # GST, with the price before GST beside it (either can be typed)
    _shop(web, fake_wa, db, incl=True)
    page = web.get("/app/bills/new").text
    assert 'data-storeincl="1"' in page
    assert '<input type="hidden" data-inclbox name="incl" value="1">' in page
    assert page.index('name="incl"') < page.index('name="item0"')
    assert "Price per piece with GST" in page and 'name="ratex0"' in page and "₹118 = ₹100" not in page


# ---------------- purchases ----------------

def test_purchase_line_without_rate_takes_the_purchase_rate_not_the_sale_price(web, fake_wa, db):
    b = _web_shop(db)
    db.add(Item(business_id=b.id, name="Fan", price_paise=20000, purchase_paise=10000, gst_bp=1800, hsn="8414",
                unit="pcs"))
    db.commit()
    login(web, fake_wa, OWNER)
    _post(web, [{"item": "Fan", "qty": "2", "gst": "18"}], mode="incl")
    db.expire_all()
    ln = db.scalar(select(PurchaseBill)).lines[0]
    assert (ln["taxable_paise"], ln["total_paise"]) == (20000, 23600)  # 2 x ₹100 before GST, not 2 x ₹200


# ---------------- sale rate before GST <-> with GST ----------------

def test_with_gst_prefers_the_whole_rupee():
    assert pricing.with_gst(8475, 1800) == 10000  # ₹100 typed with GST, kept as ₹84.75: shows ₹100, not ₹100.01
    assert pricing.with_gst(10000, 1800) == 11800
    assert pricing.with_gst(9999, 1800) == 11800  # every price with GST is a whole rupee
    assert pricing.with_gst(8500, 1800) == 10000  # ₹85 + 18% = ₹100.30 -> ₹100
    assert pricing.with_gst(10000, 0) == 10000


def test_sale_price_typed_either_box():
    excl_shop = Business(gstin=KA, gst_scheme="regular", prices_incl_gst=False)
    incl_shop = Business(gstin=KA, gst_scheme="regular", prices_incl_gst=True)
    assert pricing.sale_price_typed(None, 11800, 1800, excl_shop) == 10000
    assert pricing.sale_price_typed(10000, None, 1800, excl_shop) == 10000
    assert pricing.sale_price_typed(10000, None, 1800, incl_shop) == 11800
    assert pricing.sale_price_typed(None, 11800, 1800, incl_shop) == 11800
    assert pricing.sale_prices(10000, 1800, excl_shop) == (10000, 11800)
    assert pricing.sale_prices(11800, 1800, incl_shop) == (10000, 11800)


def _save_item(web, **data):
    return web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Iron", "gst_rate": "18"} | data)


def test_item_form_takes_the_rate_with_gst(web, fake_wa, db):
    b = _shop(web, fake_wa, db, incl=False)
    page = web.get("/app/items/new").text
    assert 'name="price_gst"' in page and "Sale rate (₹, with GST)" in page
    _save_item(web, price_gst="118")
    db.expire_all()
    it = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == "Iron"))
    assert it.price_paise == 10000  # kept before GST
    page = web.get(f"/app/items/{it.id}").text
    assert 'name="price" inputmode="decimal" data-pair="ex" value="100"' in page
    assert 'name="price_gst" inputmode="decimal" data-pair="in" value="118"' in page
    assert _bill(web, db, item0="Iron").total_paise == 11800


def test_item_form_in_a_shop_with_gst_inclusive_prices(web, fake_wa, db):
    b = _shop(web, fake_wa, db, incl=True)
    _save_item(web, price="100")  # typed before GST only
    db.expire_all()
    it = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == "Iron"))
    assert it.price_paise == 11800


def test_purchase_selling_price_before_gst_fills_the_one_with_gst(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [{"item": "Heater", "qty": "1", "rate": "500", "gst": "18", "sellx": "1000"}])
    db.expire_all()
    it = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == "Heater"))
    assert it.price_paise == 100000  # ₹1,000 before GST (= ₹1,180 with GST) on the item list
