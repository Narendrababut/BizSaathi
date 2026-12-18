"""Bluetooth receipt printing: the ESC/POS bytes for 58 and 80 mm paper, read back by a simulated printer
(tests/escpos_sim.py) that refuses unknown commands and anything wider than the paper. Plain shops get a bill,
GST shops the tax invoice fields (GSTIN, invoice no, HSN, CGST/SGST or IGST, amount in words), Hindi/Tamil/Telugu
text prints as pictures, an unpaid bill gets the UPI QR. Web: the bill page's print card, the paper width setting,
receipt.bin / receipt.png only for the bill's own shop (staff too)."""

import io

import pytest
from conftest import NOW
from escpos_sim import Printer
from PIL import Image
from sqlalchemy import select
from test_gst_scheme import _shop as gst_shop
from test_web import OTHER, OWNER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit, receipt
from app.engines.gst import LineIn


def _print(b, c, bill, width):
    return Printer.mm(width).feed(receipt.escpos(receipt.build(b, c, bill, width), width))


def _plain_bill(db, b, name="Ravi", paid=True, lines=None):
    c = credit.create_contact(db, b, name)
    lines = lines or [LineIn("Cement bag 50kg", "2", 42000, unit="bag"),
                      LineIn("Wire 1.5 sq mm", "10.5", 2350, unit="m")]
    return c, bills.create_invoice(db, b, c, lines, paid=paid, at=NOW)


def test_plain_bill_58mm_is_text_only_and_fits(web, db):
    b = biz(db)
    c, bill = _plain_bill(db, b)
    p = _print(b, c, bill, 58)
    assert p.resets == 1 and not p.images and not p.cut and p.feeds >= 3
    assert [t.strip() for t in p.texts[:2]] == ["Sri Lakshmi", "Stores"]  # big letters: 16 a line on 58 mm
    assert p.out[0].big and p.out[0].align == 1 and p.out[0].bold
    assert p.has("BILL") and p.has(f"No: {bill.number}") and p.has("10-12-2026")
    assert p.has("To: Ravi") and p.has("Cement bag 50kg") and p.has("2 bag x 420.00") and p.has("840.00")
    assert p.has("10.5 m x 23.50") and p.has("246.75")
    total = [x for x in p.out if x.text.startswith("TOTAL")][0]
    assert p.has("Round off") and p.has("0.25")  # ₹1,086.75 rounded to the rupee
    assert total.text == "TOTAL Rs.1,087" and total.bold
    c2, small = _plain_bill(db, b, lines=[LineIn("Tape", "2", 4500)])
    t2 = [x for x in _print(b, c2, small, 58).out if x.text.startswith("TOTAL")][0]
    assert t2.text == "TOTAL Rs.90" and t2.big and t2.align == 1  # big + centred when it fits
    assert p.has("PAID (CASH)") and not p.has("GSTIN") and not p.has("TAX INVOICE")
    assert all(len(t) <= 32 for t in p.texts)
    assert p.paper().width == 384


def test_walkin_bill_has_no_customer_line(web, db):
    b = biz(db)
    c = credit.cash_sale_contact(db, b)
    bill = bills.create_invoice(db, b, c, [LineIn("Tape", "1", 3000)], paid=True, at=NOW)
    p = _print(b, c, bill, 58)
    assert not any(t.startswith("To:") for t in p.texts)


def test_gst_invoice_80mm_has_tax_fields_and_cut(db):
    b = gst_shop(db, "regular")
    b.address, b.legal_name = "12 MG Road, Bengaluru", "Ganesh Hardware Pvt Ltd"
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "2", 250000, "8467", "pcs", 1800, ("pct", 1000)),
                                           LineIn("Screws", "3", 9950, "7318", "box", 1200)],
                                paid=False, at=NOW, buyer={"gstin": "29AAACR5055K1Z5", "company": "Ramesh Traders"})
    p = _print(b, c, bill, 80)
    assert p.cut and all(len(t) <= 48 for t in p.texts)
    assert p.has("TAX INVOICE") and p.has(f"GSTIN: {b.gstin}") and p.has(f"No: {bill.invoice_no}")
    assert p.has("Ganesh Hardware Pvt Ltd") and p.has("Ganesh Hardware") and p.has("12 MG Road")
    assert p.has("GSTIN: 29AAACR5055K1Z5") and p.has("Ramesh Traders") and p.has("Place of supply: Karnataka (29)")
    assert p.has("HSN 8467, GST 18%") and p.has("HSN 7318, GST 12%") and p.has("Discount") and p.has("-500.00")
    # tax summary per rate = the bill's own figures
    c9 = sum(it["cgst_paise"] for it in bill.items if it["gst_bp"] == 1800)
    c6 = sum(it["cgst_paise"] for it in bill.items if it["gst_bp"] == 1200)
    assert c9 + c6 == bill.cgst_paise
    assert any(t.startswith("CGST @9%") and t.endswith(receipt._n(c9)) for t in p.texts)
    assert any(t.startswith("SGST @6%") and t.endswith(receipt._n(c6)) for t in p.texts)
    assert any(t.startswith("Taxable value") and t.endswith(receipt._n(bill.taxable_paise)) for t in p.texts)
    total = [x for x in p.out if x.text.startswith("TOTAL")][0]
    assert total.big and total.text.endswith(receipt._rs(bill.total_paise)) and len(total.text) == 24
    assert p.has("Rupees") and p.has("reverse charge: No")
    assert p.has("Balance due") and not p.has("PAID")


def test_igst_for_another_state_and_bill_of_supply(db):
    b = gst_shop(db, "regular")
    c = credit.create_contact(db, b, "Kumar")
    bill = bills.create_invoice(db, b, c, [LineIn("Pump", "1", 500000, "8413", "pcs", 1800)], paid=True, at=NOW,
                                buyer={"gstin": "33AAACR5055K1ZB"})
    p = _print(b, c, bill, 58)
    assert bill.igst_paise and p.has("IGST @18%") and not p.has("CGST")
    comp = gst_shop(db, "composition", wa="919000000032")
    c2 = credit.create_contact(db, comp, "Kumar")
    bos = bills.create_invoice(db, comp, c2, [LineIn("Pump", "1", 500000, "8413", "pcs", 1800)], paid=True, at=NOW)
    p2 = _print(comp, c2, bos, 58)
    assert p2.has("BILL OF SUPPLY") and p2.has("Composition") and not p2.has("CGST") and not p2.has("HSN")


def test_tamil_and_hindi_print_as_pictures(web, db):
    b = biz(db)
    c, bill = _plain_bill(db, b, name="ரமேஷ்", lines=[LineIn("सीमेंट", "2", 42000), LineIn("Pipe", "1", 9900)])
    for width in (58, 80):
        p = _print(b, c, bill, width)
        assert len(p.images) == 2  # customer line, Hindi item name; everything else stays text
        assert all(im.width == receipt.DOTS[width] for im in p.images)
        assert all(0 < sum(1 for px in im.getdata() if px == 0) for im in p.images)  # not blank
        assert not p.has("To:") and p.has("Pipe") and p.has("2 x 420.00")
    # the shaped Tamil text uses the Tamil font: wider than one glyph per letter of tofu boxes
    img = receipt.row_image(receipt.Row("To: ரமேஷ்"), 58)
    assert img.height == receipt.CHAR_H + 6


def test_long_names_wrap_and_unpaid_bill_gets_upi_qr(web, db):
    b = biz(db)
    long = "Havells Crabtree Athena 16A 3 pin heavy duty switch socket combined white"
    c, bill = _plain_bill(db, b, paid=False, lines=[LineIn(long, "100", 1234567)])
    p = _print(b, c, bill, 58)
    assert all(len(t) <= 32 for t in p.texts)
    total = [x for x in p.out if x.text.startswith("TOTAL")][0]
    assert not total.big and total.text.endswith("Rs.12,34,567") and len(total.text) == 32  # too long for big
    joined = " ".join(t.strip() for t in p.texts)
    assert long in joined and "12,34,567.00" in joined
    assert p.has("Pay by UPI: shop@okaxis") and p.has("Balance due")
    qr = p.images[-1]
    assert qr.width == 384 and qr.height > 100
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    from app.payments.upi import upi_uri

    text = cv2.QRCodeDetector().detectAndDecode(np.array(p.paper()))[0]  # scan the printed paper
    assert text == upi_uri("shop@okaxis", b.name, bill.total_paise, f"Bill {bill.number}")


def test_cancelled_bill_says_so_and_no_qr(web, db):
    from app.engines import returns

    b = biz(db)
    c, bill = _plain_bill(db, b, paid=False)
    returns.cancel_bill(db, b, bill, at=NOW, reason="wrong customer")
    p = _print(b, c, bill, 58)
    assert p.has("*** CANCELLED ***") and not p.images


def test_preview_png_and_paper_width(web, db):
    b = biz(db)
    c, bill = _plain_bill(db, b, name="ரமேஷ்")
    for w in (58, 80):
        img = Image.open(io.BytesIO(receipt.preview(receipt.build(b, c, bill, w), w)))
        assert img.width == receipt.DOTS[w] + 32 and img.height > 300
    assert receipt.paper("80") == 80 and receipt.paper("57") == 58 and receipt.paper(None) == 58


def test_bill_page_has_print_card_and_endpoints(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    c, bill = _plain_bill(db, b)
    db.commit()
    page = web.get(f"/app/bills/{bill.id}")
    assert f'data-receipt="/app/bills/{bill.id}/receipt.bin?w=58&amp;style=simple"' in page.text
    assert "Print receipt" in page.text and "Print with RawBT app" in page.text and "Print or share" in page.text
    assert "bluetooth=(self)" in page.headers["Permissions-Policy"]
    r = web.get(f"/app/bills/{bill.id}/receipt.bin")
    assert r.status_code == 200 and r.headers["content-type"] == "application/octet-stream"
    assert Printer.mm(58).feed(r.content).has("Cement bag 50kg")
    r80 = web.get(f"/app/bills/{bill.id}/receipt.bin?w=80")
    assert Printer.mm(80).feed(r80.content).cut
    png = web.get(f"/app/bills/{bill.id}/receipt.png")
    assert png.headers["content-type"] == "image/png" and Image.open(io.BytesIO(png.content)).width == 416


def test_paper_width_setting_is_used(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    c, bill = _plain_bill(db, b)
    db.commit()
    form = web.get("/app/settings").text
    assert 'name="receipt_width"' in form and "58 mm" in form and "80 mm" in form
    data = {"csrf": page_csrf(web, "/app/settings"), "name": b.name, "city": b.city or "", "upi": b.upi_vpa or "",
            "language": "en", "gst_scheme": "unregistered", "receipt_width": "80"}
    web.post("/app/settings", data=data)
    assert biz(db).receipt_width == 80
    assert "receipt.bin?w=80&amp;style=simple" in web.get(f"/app/bills/{bill.id}").text
    Printer.mm(80).feed(web.get(f"/app/bills/{bill.id}/receipt.bin").content)  # 48 columns, 576-dot pictures
    web.post("/app/settings", data=data | {"receipt_width": "99", "csrf": page_csrf(web, "/app/settings")})
    assert biz(db).receipt_width == 58


def test_receipt_only_for_own_shop_and_staff_can_print(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    other = biz(db, OTHER)
    c = credit.create_contact(db, other, "X")
    theirs = bills.create_invoice(db, other, c, [LineIn("Tape", "1", 3000)], paid=True, at=NOW)
    b = biz(db)
    _, mine = _plain_bill(db, b)
    db.commit()
    assert web.get(f"/app/bills/{theirs.id}/receipt.bin").status_code == 404
    assert web.get(f"/app/bills/{theirs.id}/receipt.png").status_code == 404
    login(web, fake_wa, STAFF)
    assert web.get(f"/app/bills/{mine.id}/receipt.bin").status_code == 200
    web.cookies.clear()
    assert web.get(f"/app/bills/{mine.id}/receipt.bin", follow_redirects=False).status_code in (303, 401)
    assert db.scalar(select(type(b)).where(type(b).id == b.id)).receipt_width == 58


def test_item_detail_lines_are_indented(web, db):
    b = biz(db)
    c, bill = _plain_bill(db, b)
    p = _print(b, c, bill, 58)
    qty = [t for t in p.texts if "x 420.00" in t][0]
    assert qty.startswith("  2 bag x 420.00") and qty.endswith("840.00") and len(qty) == 32


def test_print_card_sits_above_the_items(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    _, bill = _plain_bill(db, b)
    db.commit()
    for url in (f"/app/bills/{bill.id}?made=1", f"/app/bills/{bill.id}"):
        page = web.get(url).text
        assert page.index("data-billout") < page.index("<table") and "data-print-bt" in page
    made = web.get(f"/app/bills/{bill.id}?made=1").text
    assert made.index("Next bill") < made.index("data-billout")
