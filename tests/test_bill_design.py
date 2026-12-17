"""Bill design per shop (founder: "bill format customise option as per the user requirements"; "make sure all the
fields are available for the bill handling"): every part of a bill can be switched on or off, the shop adds its own
heading, tagline, contact line, terms, closing line, logo and signature, text size and colour; it applies to A4/A5
PDFs, 58/80 mm receipts (PDF and ESC/POS); a GST tax invoice keeps what the law needs whatever is switched off."""

import io

import pypdf
from conftest import NOW
from escpos_sim import Printer
from PIL import Image
from test_bill_print_formats import _gst_bill
from test_web import OWNER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bill_design, bills, credit, receipt
from app.engines.gst import LineIn


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)


def _png(color=(200, 30, 30), size=(300, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _plain_bill(db, paid=False):
    b = biz(db)
    b.upi_vpa, b.bank_details, b.address = "shop@okaxis", "HDFC A/c 123", "1 Main Rd, Chennai"
    c = credit.create_contact(db, b, "Ramesh")
    c.wa_id, c.address = "919876500000", "5 Lake St"
    bill = bills.create_invoice(db, b, c, [LineIn("Cement bag", "2", 40000, "2523", "bag", 0, ("amt", 1000)),
                                           LineIn("Sand", "1", 120000, unit="load")], paid=paid, at=NOW)
    return b, c, bill


def test_defaults_print_what_bills_printed_before(web, db):
    b, c, bill = _plain_bill(db)
    text = _text(bills.render_pdf(b, c, bill, size="a5"))
    assert "BILL" in text and "Cement bag" in text and "Pay by UPI: shop@okaxis" in text
    assert "Sent with BizSaathi" in text and "Thank you! Visit again" in text
    assert "5 Lake St" not in text and "HSN" not in text  # off by default on simple bills


def test_every_switch_and_words_on_a_simple_bill(web, db):
    b, c, bill = _plain_bill(db)
    d = bill_design.clean({"title": "Estimate", "tagline": "Since 1998", "contact": "Ph 98400 00000",
                           "terms": "Goods once sold not taken back\nSubject to Chennai jurisdiction",
                           "footer": "Visit again!", "sign_label": "Proprietor",
                           "show": {k: True for k in bill_design.SHOW}})
    text = _text(bills.render_pdf(b, c, bill, size="a4", design=d))
    for want in ("Estimate", "Since 1998", "Ph 98400 00000", "5 Lake St", "Ph: 9876500000", "HSN", "2523", "Disc.",
                 "Terms & conditions", "1. Goods once sold not taken back", "Proprietor", "Visit again!",
                 "Rupees", "#"):
        assert want in text, want
    off = bill_design.clean({"show": {k: False for k in bill_design.SHOW}})
    text = _text(bills.render_pdf(b, c, bill, size="a5", design=off))
    for gone in ("1 Main Rd", "Ramesh", "Pay by UPI", "HDFC", "BizSaathi", "Thank you", "2 bag"):
        assert gone not in text, gone
    assert "Cement" in text and "Total" in text  # the bill itself never goes away


def test_gst_invoice_keeps_the_law_fields_whatever_is_off(web, db):
    b, c, bill = _gst_bill(db)
    off = bill_design.clean({"show": {k: False for k in bill_design.SHOW}, "terms": "No returns"})
    text = _text(bills.render_pdf(b, c, bill, size="a4", style="gst", design=off))
    for want in ("TAX INVOICE", b.gstin, "Place of supply", "8467", "Taxable", "CGST", "Rupees", "Authorised signatory",
                 "Ramesh Traders"):
        assert want in text, want
    assert "No returns" not in text and "BizSaathi" not in text  # optional parts did go
    on = bill_design.clean({"terms": "No returns", "footer": "Thanks"})
    text = _text(bills.render_pdf(b, c, bill, size="a5", style="gst", design=on))
    assert "No returns" in text and "Thanks" in text


def test_logo_signature_colour_and_font_on_pdf(web, db):
    b, c, bill = _plain_bill(db)
    d = bill_design.clean({"font": "large", "color": "blue", "show": {"signature": True}})
    d.logo, d.sign = bill_design.prepare_image(_png(), "logo"), bill_design.prepare_image(_png((0, 0, 0)), "sign")
    pdf = bills.render_pdf(b, c, bill, size="a4", design=d)
    reader = pypdf.PdfReader(io.BytesIO(pdf))
    images = sum(len(p.images) for p in reader.pages)
    assert images >= 3  # logo, signature, UPI QR
    plain = bills.render_pdf(b, c, bill, size="a4", design=bill_design.clean({}))
    assert pdf != plain and len(pypdf.PdfReader(io.BytesIO(plain)).pages[0].images) == 1  # only the QR


def test_receipt_follows_the_design(web, db):
    b, c, bill = _plain_bill(db)
    d = bill_design.clean({"title": "Cash memo", "tagline": "Since 1998", "terms": "No exchange",
                           "footer": "Come again", "show": {"buyer_phone": True, "serial": True, "upi_qr": False}})
    d.logo = bill_design.prepare_image(_png(), "logo")
    rows = receipt.build(b, c, bill, 58, style="simple", design=d)
    p = Printer.mm(58).feed(receipt.escpos(rows, 58))
    text = "\n".join(p.texts)
    for want in ("Cash memo", "Since 1998", "No exchange", "Come again", "1. Cement bag", "Ph: 9876500000"):
        assert want in text, want
    assert any(r.kind == "img" for r in rows) and not any(r.kind == "qr" for r in rows)
    assert "Cash memo" in _text(receipt.pdf(rows, 58))
    png = Image.open(io.BytesIO(receipt.preview(rows, 80)))
    assert png.width > 500


def test_clean_drops_junk_and_trims():
    d = bill_design.clean({"title": "x" * 99, "font": "huge", "color": "#fff", "logo_id": "abc",
                           "show": {"branding": False, "evil": True}, "terms": "\n".join(f"t{i}" for i in range(10))})
    assert len(d.title) == 30 and d.font == "normal" and d.color == "black" and d.logo_id is None
    assert "evil" not in d.show and d.show["branding"] is False and len(d.terms_lines()) == 6


def test_web_page_save_preview_reset(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    assert "/app/settings/bill" in web.get("/app/settings").text
    page = web.get("/app/settings/bill").text
    assert 'name="show_upi_qr"' in page and 'name="terms"' in page and 'formaction="/app/settings/bill/preview"' in page
    for key in bill_design.SHOW:
        assert f'name="show_{key}"' in page, key
    csrf = page_csrf(web, "/app/settings/bill")
    form = {"csrf": csrf, "title": "Estimate", "terms": "No returns", "footer": "Thanks", "font": "large",
            "color": "green", "show_hsn": "1", "show_branding": "1", "preview_size": "a5"}
    r = web.post("/app/settings/bill/preview", data=form, files={"logo": ("l.png", _png(), "image/png")})
    assert r.headers["content-type"] == "application/pdf" and "Estimate" in _text(r.content)
    db.expire_all()
    assert biz(db).bill_design is None  # preview saves nothing
    r = web.post("/app/settings/bill", data=form, files={"logo": ("l.png", _png(), "image/png")},
                 follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    d = bill_design.of(biz(db))
    assert d.title == "Estimate" and d.show["hsn"] and not d.show["upi_qr"] and d.logo and d.color == "green"
    assert web.get("/app/settings/bill/image/logo").headers["content-type"] == "image/png"
    r = web.post("/app/settings/bill", data={"csrf": csrf}, files={"sign": ("s.txt", b"not an image", "text/plain")},
                 follow_redirects=True)
    assert "be used" in r.text
    web.post("/app/settings/bill/reset", data={"csrf": csrf})
    db.expire_all()
    d = bill_design.of(biz(db))
    assert d.title == "" and d.show == bill_design.SHOW and d.logo  # logo kept


def test_saved_design_reaches_real_bills(web, fake_wa, db):
    b, c, bill = _plain_bill(db)
    b.bill_design = bill_design.clean({"title": "Estimate", "terms": "No returns"}).to_json()
    db.commit()
    login(web, fake_wa, OWNER)
    text = _text(web.get(f"/app/bills/{bill.id}.pdf?size=a5").content)
    assert "Estimate" in text and "No returns" in text
    raw = web.get(f"/app/bills/{bill.id}/receipt.bin?w=58").content
    assert b"No returns" in raw


def test_staff_cannot_change_the_design(web, fake_wa, db):
    login(web, fake_wa, STAFF)
    assert web.get("/app/settings/bill", follow_redirects=False).status_code in (302, 303, 403)
    r = web.post("/app/settings/bill/preview", data={"csrf": page_csrf(web, "/app/bills/new")},
                 follow_redirects=False)
    assert r.status_code in (302, 303, 403)


def test_other_shops_logo_is_never_used(web, db):
    from app.models import MediaAsset

    b, c, bill = _plain_bill(db)
    a = MediaAsset(business_id=b.id + 999, token="x" * 30, kind="logo", mime="image/png", data=_png(), created_at=NOW)
    db.add(a)
    db.flush()
    b.bill_design = {"logo_id": a.id}
    assert bill_design.of(b).logo is None
