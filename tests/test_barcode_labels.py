"""Automatic barcodes + labels (founder: "Automatic barcode generation for the materials"): every item without a pack
barcode gets the shop's own EAN-13 (21 + item number + check digit) when it is made (item form, purchase, import),
existing items in one tap; labels with name, barcode and price on A4 sticker sheets or the 58 / 80 mm printer."""

import io
import re

import pytest
from pypdf import PdfReader
from sqlalchemy import select
from test_barcodes import EAN, _add, _item
from test_business_flow import ITEMS, _import
from test_flow import OWNER
from test_purchase_e2e import _post
from test_purchases import _web_shop
from test_web import OTHER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import barcodes, labels, receipt
from app.models import Business, Item, PurchaseBill, StaffUser


def _shop(db):
    b = Business(owner_wa_id="919811100001", name="Tools Co", onboarding_step="done")
    db.add(b)
    db.flush()
    return b


def _gs1_ok(code):
    body, check = code[:-1], int(code[-1])
    total = sum(int(d) * (3 if k % 2 == 0 else 1) for k, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def test_own_codes_are_valid_ean13_and_never_repeat(db):
    b = _shop(db)
    items = [Item(business_id=b.id, name=f"Bolt M{n}", gst_bp=1800) for n in range(1, 6)]
    db.add_all(items)
    db.flush()
    taken = barcodes._own_code(items[1].id, lambda c: False)
    items[0].barcode = taken  # an item typed in by hand with the code item 2 would get
    db.flush()
    assert barcodes.assign_missing(db, b.id) == 4
    codes = [it.barcode for it in items]
    assert len(set(codes)) == 5
    for c in codes:
        assert len(c) == 13 and c.startswith("21") and _gs1_ok(c) and barcodes.problem(c) is None
        assert barcodes.generated(c)
    assert items[1].barcode != taken  # moved to another free number
    assert not barcodes.generated(EAN) and not barcodes.generated("SHOP-1")
    assert barcodes.assign(db, items[0]) is None  # already has one: kept
    assert barcodes.missing(db, b.id) == 0


def test_new_item_gets_a_code_and_a_typed_code_wins(web, fake_wa, db):
    b = biz(db)
    login(web, fake_wa, OWNER)
    _add(web, "Anchor Switch 6A")
    _add(web, "Fevicol 1kg", barcode=EAN)
    sw = _item(db, b, "Anchor Switch 6A")
    assert barcodes.generated(sw.barcode) and _item(db, b, "Fevicol 1kg").barcode == EAN
    # editing with the box left empty keeps the code; a real pack code typed over it replaces it
    page_code = re.search(r'id="ibarcode" name="barcode"[^>]*value="(\d+)"', web.get(f"/app/items/{sw.id}").text)
    assert page_code and page_code.group(1) == sw.barcode
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "item_id": str(sw.id),
                                 "name": "Anchor Switch 6A", "gst_rate": "18", "barcode": ""})
    assert _item(db, b, "Anchor Switch 6A").barcode == sw.barcode
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "item_id": str(sw.id),
                                 "name": "Anchor Switch 6A", "gst_rate": "18", "barcode": "4006381333931"})
    assert _item(db, b, "Anchor Switch 6A").barcode == "4006381333931"
    assert f'/app/items/labels?id={sw.id}' in web.get(f"/app/items/{sw.id}").text


def test_purchase_and_import_items_get_codes_and_a_scanned_pack_code_replaces_ours(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _post(web, [{"item": "LED Bulb 9W", "qty": "10", "rate": "100", "gst": "18"}])
    assert "Saved in the books" in r.text
    ours = _item(db, b, "LED Bulb 9W").barcode
    assert barcodes.generated(ours)
    pb = db.scalar(select(PurchaseBill).where(PurchaseBill.business_id == b.id))
    assert f"/app/items/labels?purchase={pb.id}" in r.text  # print labels right after the goods come in
    r = _post(web, [{"item": "LED Bulb 9W", "qty": "5", "rate": "100", "gst": "18", "bc": EAN}], doc_no="P-2")
    assert "Barcodes saved on 1 items." in r.text and _item(db, b, "LED Bulb 9W").barcode == EAN
    _import(web, [ITEMS[0], ["PVC Pipe 1 inch", "3917", "Mtr", "18", "250", "180", "100"]])
    assert barcodes.generated(_item(db, b, "PVC Pipe 1 inch").barcode)


def test_make_barcodes_for_old_items_owner_only(web, fake_wa, db):
    b = biz(db)
    db.add_all([Item(business_id=b.id, name="Old item A", gst_bp=0), Item(business_id=b.id, name="Old item B",
                                                                           gst_bp=0),
                Item(business_id=b.id, name="Has code", gst_bp=0, barcode=EAN)])
    db.add(StaffUser(business_id=b.id, wa_id=STAFF, name="Raju"))
    db.commit()
    login(web, fake_wa, STAFF)
    html = web.get("/app/items/labels").text
    assert "2 items have no barcode yet" in html and 'action="/app/items/barcodes"' not in html
    r = web.post("/app/items/barcodes", data={"csrf": page_csrf(web, "/app/items/labels")})
    assert barcodes.missing(db, b.id) == 2  # staff can't
    login(web, fake_wa, OWNER)
    html = web.get("/app/items/labels").text
    assert "Make barcodes for 2 items without one" in html
    r = web.post("/app/items/barcodes", data={"csrf": page_csrf(web, "/app/items/labels")})
    assert "Barcodes made for 2 items." in r.text
    db.expire_all()
    assert barcodes.missing(db, b.id) == 0 and _item(db, b, "Has code").barcode == EAN
    r = web.post("/app/items/barcodes", data={"csrf": page_csrf(web, "/app/items/labels")})
    assert "Every item already has a barcode." in r.text


def test_labels_page_pdf_and_printer_bytes(web, fake_wa, db):
    b = biz(db)
    login(web, fake_wa, OWNER)
    _add(web, "Fevicol 1kg", barcode=EAN, mrp="120")
    _add(web, "Anchor Switch 6A")
    fev, sw = _item(db, b, "Fevicol 1kg"), _item(db, b, "Anchor Switch 6A")
    html = web.get("/app/items/labels").text
    assert "Fevicol 1kg" in html and f'name="n{fev.id}"' in html and "data-labelform" in html
    assert "MRP ₹120" in html and "A4 sheet (24 labels)" in html and 'data-scan="labels"' in html
    one = web.get(f"/app/items/labels?id={fev.id}").text
    assert re.search(rf'name="n{fev.id}"[^>]*value="1"', one) and "Anchor Switch" not in one
    r = web.get(f"/app/items/labels.pdf?n{fev.id}=30&n{sw.id}=2&size=a4&set=1&price=1&mrp=1&shop=1")
    assert r.headers["content-type"] == "application/pdf"
    pdf = PdfReader(io.BytesIO(r.content))
    assert len(pdf.pages) == 2  # 32 labels, 24 a sheet
    text = pdf.pages[0].extract_text()
    assert "Fevicol 1kg" in text and "MRP" in text and EAN in text
    r = web.get(f"/app/items/labels.pdf?n{fev.id}=2&size=58")
    assert r.headers["content-type"] == "application/pdf" and len(PdfReader(io.BytesIO(r.content)).pages) == 1
    r = web.get(f"/app/items/labels.bin?n{fev.id}=2&size=58")
    assert r.headers["content-type"] == "application/octet-stream" and r.content.startswith(b"\x1b@")
    assert r.content.count(b"Fevicol 1kg") == 2
    assert web.get(f"/app/items/labels.png?n{fev.id}=1&size=80").content.startswith(b"\x89PNG")
    # another shop can't print this shop's items
    login(web, fake_wa, OTHER)
    r = web.get(f"/app/items/labels.bin?n{fev.id}=2&size=58")
    assert b"Fevicol" not in r.content


def test_labels_for_a_purchase_take_the_qty_bought(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [{"item": "LED Bulb 9W", "qty": "10", "rate": "100", "gst": "18"},
                {"item": "PVC Tape", "qty": "2.5", "rate": "40", "gst": "18"}])
    pb = db.scalar(select(PurchaseBill).where(PurchaseBill.business_id == b.id))
    bulb, tape = _item(db, b, "LED Bulb 9W"), _item(db, b, "PVC Tape")
    html = web.get(f"/app/items/labels?purchase={pb.id}").text
    assert re.search(rf'name="n{bulb.id}"[^>]*value="10"', html)
    assert re.search(rf'name="n{tape.id}"[^>]*value="3"', html)  # part pieces round up
    assert "one for each piece bought" in html


@pytest.mark.parametrize("width", [58, 80])
def test_label_rows_fit_the_printer(db, width):
    b = _shop(db)
    it = Item(business_id=b.id, name="Ceiling Fan 1200mm Brown", gst_bp=1800, price_paise=150000,
              barcode=barcodes._with_check("210000000042"))
    db.add(it)
    db.flush()
    rows = labels.roll_rows(b, [labels.Label(it, 3)])
    assert sum(1 for r in rows if r.kind == "barcode") == 3
    data = receipt.escpos(rows, width)
    assert data.count(b"\x1dv0") >= 3  # each label's bars sent as a picture
    many = labels.roll_rows(b, [labels.Label(it, 999)])
    assert sum(1 for r in many if r.kind == "barcode") == labels.MAX_COPIES
