"""Barcode scanning (founder: "barcode facility for materials to scan"): a barcode on each item (scanned with the phone
camera, a USB / Bluetooth scanner or typed), found again from a sales bill, a purchase bill, the stock count and the
Items page. A barcode scanned on a purchase for a new item is saved with the item."""

import re

from sqlalchemy import select
from test_flow import OWNER
from test_purchase_e2e import _post
from test_purchases import _web_shop
from test_web import OTHER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import barcodes, stockcount
from app.models import Item

EAN = "8901030865275"  # a real-looking EAN-13 (check digit right)
UPC = "036000291452"  # UPC-A: stored as the EAN-13 "0036000291452"


def _add(web, name, barcode="", **kw):
    return web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": name, "gst_rate": "18",
                                        "price": "100", "barcode": barcode, **kw})


def _item(db, b, name):
    db.expire_all()
    return db.scalar(select(Item).where(Item.business_id == b.id, Item.name == name))


# ---------------- codes ----------------

def test_codes_are_cleaned_and_check_digits_caught():
    assert barcodes.clean(" 8 901030 865275 ") == EAN
    assert barcodes.clean("8901-0308-65275") == EAN
    assert barcodes.clean(UPC) == "0" + UPC  # UPC-A = EAN-13 with a 0 in front: same pack either way
    assert barcodes.clean("ab-12 x") == "AB-12X"  # Code 128 labels the shop prints itself
    assert barcodes.clean("12") is None and barcodes.clean("") is None
    assert barcodes.problem(EAN) is None and barcodes.problem(UPC) is None
    assert barcodes.problem("8901030865276") == "check"  # last digit typed wrong
    assert barcodes.problem("12") == "short" and barcodes.problem("9" * 60) == "long"
    assert barcodes.problem("96385074") is None  # EAN-8
    assert barcodes.problem("SHOP-0042") is None  # letters: no check digit
    assert barcodes.looks_like("8901030865275") and not barcodes.looks_like("8536") and not barcodes.looks_like("fan")


# ---------------- item list ----------------

def test_item_gets_a_barcode_and_wrong_or_taken_codes_are_refused(web, fake_wa, db):
    b = biz(db)
    login(web, fake_wa, OWNER)
    r = _add(web, "Fevicol 1kg", barcode="8 901030 865275")
    assert "Saved" in r.text or "saved" in r.text
    fev = _item(db, b, "Fevicol 1kg")
    assert fev.barcode == EAN
    assert "▥ " + EAN in web.get("/app/items").text  # shown on the list
    r = _add(web, "Fevicol 500g", barcode="8901030865276")
    assert "One digit of that barcode looks wrong" in r.text and _item(db, b, "Fevicol 500g") is None
    r = _add(web, "Fevicol 500g", barcode=EAN)
    assert "Barcode 8901030865275 is already on Fevicol 1kg." in r.text and _item(db, b, "Fevicol 500g") is None
    # editing the item keeps or changes its own code; clearing the box takes it off
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "item_id": str(fev.id), "name": "Fevicol 1kg",
                                 "gst_rate": "18", "barcode": EAN})
    assert _item(db, b, "Fevicol 1kg").barcode == EAN
    web.post(f"/app/items/{fev.id}/remove", data={"csrf": page_csrf(web, "/app/items")})
    r = _add(web, "Fevicol 1kg new pack", barcode=EAN)  # a removed item gives its code up
    assert _item(db, b, "Fevicol 1kg new pack").barcode == EAN and _item(db, b, "Fevicol 1kg").barcode is None


def test_items_page_finds_a_scanned_code_or_offers_to_add_it(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _add(web, "Fevicol 1kg", barcode=EAN)
    _add(web, "Anchor Switch 6A")
    html = web.get(f"/app/items?scan=1&q={EAN}").text
    assert "Fevicol 1kg" in html and "Anchor Switch 6A" not in html.split('id="item-form"')[0]
    html = web.get("/app/items?scan=1&q=4006381333931").text
    assert "No item has barcode 4006381333931." in html
    assert 'href="/app/items/new?barcode=4006381333931"' in html
    form = web.get("/app/items/new?barcode=4006381333931").text
    assert re.search(r'id="ibarcode" name="barcode"[^>]*value="4006381333931"', form)
    form = web.get("/app/items?barcode=4006381333931").text  # an old link: goes to the add page
    assert re.search(r'id="ibarcode" name="barcode"[^>]*value="4006381333931"', form)
    assert 'data-scan="find"' in html and 'data-scan="field"' in form


# ---------------- finding the item from a bill line ----------------

def test_find_by_code_for_bills_and_only_this_shop(web, fake_wa, db):
    b = biz(db)
    login(web, fake_wa, OWNER)
    _add(web, "Fevicol 1kg", barcode=EAN)
    _add(web, "Colgate 100g", barcode=UPC)
    j = web.get(f"/app/items/find?code={EAN}").json()
    assert [d["name"] for d in j["items"]] == ["Fevicol 1kg"] and j["items"][0]["barcode"] == EAN
    assert j["items"][0]["price"] and j["items"][0]["show"] == "₹100"
    # the same pack read as UPC-A or EAN-13
    assert web.get("/app/items/find?code=0" + UPC).json()["items"][0]["name"] == "Colgate 100g"
    assert web.get(f"/app/items/find?code={UPC}").json()["items"][0]["name"] == "Colgate 100g"
    # a code typed into the item box of a line: its item first
    assert web.get(f"/app/items/find?q={EAN}").json()["items"][0]["name"] == "Fevicol 1kg"
    j = web.get("/app/items/find?code=4006381333931").json()
    assert j["items"] == [] and j["code"] == "4006381333931"
    j = web.get(f"/app/items/find?for=name&code={EAN}").json()  # stock count: id + name, no money
    assert j["items"][0]["name"] == "Fevicol 1kg" and "price" not in j["items"][0] and j["items"][0]["id"]
    # another shop's scan never finds this shop's item
    login(web, fake_wa, OTHER)
    assert web.get(f"/app/items/find?code={EAN}").json()["items"] == []
    other = biz(db, OTHER)
    assert barcodes.find(db, other.id, EAN) is None and barcodes.find(db, b.id, EAN) is not None


def test_bill_and_purchase_forms_have_the_scan_button_and_the_scanner_box(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    bill = web.get("/app/bills/new").text
    assert 'data-scan="lines"' in bill and "data-scanbox" in bill and "data-scan-default" in bill
    assert "Each scan adds the item, or one more of it." in bill
    pur = web.get("/app/purchases/new").text
    assert 'data-scan="lines"' in pur and 'name="bc0"' in pur and "data-barcode-field" in pur
    assert 'name="bc0"' not in bill  # sales lines don't carry a code: the item has it


# ---------------- purchases ----------------

def test_barcode_scanned_on_a_purchase_is_saved_with_the_new_item(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    fan = {"item": "Ceiling Fan 1200mm", "qty": "4", "rate": "1000", "gst": "18", "bc": EAN}
    bulb = {"item": "LED Bulb 9W", "qty": "10", "rate": "100", "gst": "18"}
    r = _post(web, [fan, bulb])
    assert "Saved in the books" in r.text and "Barcodes saved on 1 items." in r.text
    bulb_code = _item(db, b, "LED Bulb 9W").barcode
    assert _item(db, b, "Ceiling Fan 1200mm").barcode == EAN and barcodes.generated(bulb_code)  # shop's own code
    # next purchase: the same code on another item is not moved over, the item's own code is never replaced
    r = _post(web, [{"item": "LED Bulb 9W", "qty": "5", "rate": "100", "gst": "18", "bc": EAN},
                    {"item": "Ceiling Fan 1200mm", "qty": "1", "rate": "1000", "gst": "18", "bc": "4006381333931"}],
              doc_no="P-2")
    assert "Saved in the books" in r.text and "Barcodes saved" not in r.text
    assert _item(db, b, "LED Bulb 9W").barcode == bulb_code and _item(db, b, "Ceiling Fan 1200mm").barcode == EAN


def test_purchase_with_a_mistyped_barcode_is_not_saved(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _post(web, [{"item": "Ceiling Fan 1200mm", "qty": "4", "rate": "1000", "gst": "18", "bc": "8901030865276"}])
    assert "One digit of that barcode looks wrong" in r.text and 'data-field="bc0"' in r.text
    assert 'value="8901030865276"' in r.text  # what was typed stays on the form
    assert _item(db, b, "Ceiling Fan 1200mm") is None


# ---------------- stock count ----------------

def test_stock_count_page_finds_items_by_barcode(web, fake_wa, db):
    b = biz(db)
    login(web, fake_wa, OWNER)
    _add(web, "Fevicol 1kg", barcode=EAN, opening="5")
    _add(web, "Anchor Switch 6A", opening="3")
    items, n = stockcount.items_for(db, b, EAN)
    assert [i.name for i in items] == ["Fevicol 1kg"] and n == 1
    html = web.get("/app/stock/count").text
    assert 'data-scan="count"' in html and "every scan adds 1 to Counted" in html and "data-count-for=" in html
    # what a scan puts in the form (c<id>) is checked and saved like a typed count
    fev = _item(db, b, "Fevicol 1kg")
    r = web.post("/app/stock/count", data={"csrf": page_csrf(web, "/app/stock/count"), f"c{fev.id}": "3"})
    assert "Fevicol 1kg" in r.text and "Anchor Switch 6A" not in r.text
