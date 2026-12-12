"""Reading bills from digital documents WITHOUT AI (Excel, CSV, Word, text PDF), and AI only for photos."""

import io

from conftest import NOW
from fpdf import FPDF
from sqlalchemy import select
from test_bill_photo import SALES, FakeAI, png, send_photo, xlsx
from test_bill_photo import shop as shop  # noqa: F401 - fixture
from test_flow import OWNER
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.ai import bill_photo
from app.billing import plans
from app.engines import doc_reader
from app.main import app
from app.models import UsageCounter
from app.web.pages import get_bill_ai

INVOICE_CSV = (
    "Tax Invoice\nBill To,Sharma Electricals\nPhone,98400 12345\n\n"
    "Sl,Item Description,HSN,Qty,Unit,Rate,GST %,CGST,SGST,Amount\n"
    "1,Havells Wire 1.5mm,8544,5,roll,1450,18,652.50,652.50,7250\n"
    "2,Anchor Switch 6A,8536,40,pcs,32.50,18,117,117,1300\n"
    ",,,,,,,,Sub Total,8550\n,,,,,,,,CGST,769.50\n,,,,,,,,Grand Total,10089\n")


def pdf_bill() -> bytes:
    """A text PDF laid out like billing software prints it (columns, an empty Disc. column, totals)."""
    p = FPDF()
    p.add_page()
    p.set_font("Helvetica", size=10)
    for line in ("TAX INVOICE", "Lakshmi Hardware", "GSTIN: 33AAPFU0939F1Z2", "Bill to:", "Ramesh Traders",
                 "Phone 98765 43210"):
        p.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    widths = (8, 60, 20, 20, 25, 15, 30)
    for row in (("#", "Item", "HSN", "Qty", "Rate", "Disc.", "Amount"),
                ("1", "Cement 50kg", "2523", "10 bag", "Rs. 400", "", "Rs. 4,000"),
                ("2", "TMT bar 12mm", "7214", "25 kg", "Rs. 65.50", "", "Rs. 1,637.50")):
        for w, text in zip(widths, row, strict=True):
            p.cell(w, 7, text)
        p.ln(7)
    p.cell(0, 7, "Grand Total   Rs. 5,637.50")
    return bytes(p.output())


# ---------------- the reader ----------------

def test_csv_invoice_with_header_and_totals():
    raw = doc_reader.read(INVOICE_CSV, "csv")
    assert [(i["name"], i["qty"], i["unit"], i["rate"], i["hsn"], i["gst_rate"]) for i in raw["items"]] == [
        ("Havells Wire 1.5mm", "5", "roll", "1450", "8544", "18"),
        ("Anchor Switch 6A", "40", "pcs", "32.50", "8536", "18")]
    assert raw["party"]["phone"] == "9840012345" and raw["total"] == "10089"
    d = bill_photo.to_draft(raw)
    assert d.total_paise == 5 * 145000 + 40 * 3250  # our code adds up, before tax


def test_text_pdf_from_billing_software():
    content = bill_photo.prepare(pdf_bill(), "invoice.pdf")
    assert content.kind == "pdf" and "Cement" in content.text
    raw = bill_photo.read_free(content, own_gstin="33AAPFU0939F1Z2", own_phone="919000000001")
    assert [(i["name"], i["qty"], i["unit"], i["rate"]) for i in raw["items"]] == [
        ("Cement 50kg", "10", "bag", "400"), ("TMT bar 12mm", "25", "kg", "65.50")]
    assert raw["party"]["name"] == "Ramesh Traders" and raw["party"]["gstin"] == ""  # own GSTIN is not the buyer's
    assert raw["party"]["phone"] == "9876543210"


def test_plain_lines_need_qty_times_rate_to_agree():
    raw = doc_reader.read("M/s Lakshmi Hardware\n1. Asian Paints Apex 20L   2   5400   10800\n"
                          "2. Putty 40kg 6 850 5100\nOld balance 2500\nTotal 15900\n")
    assert [(i["name"], i["qty"], i["rate"]) for i in raw["items"]] == [
        ("Asian Paints Apex 20L", "2", "5400"), ("Putty 40kg", "6", "850")]
    assert raw["party"]["name"] == "Lakshmi Hardware" and raw["total"] == "15900"
    assert doc_reader.read("Thank you for your business.\nSee you soon.") is None


def test_photo_and_scanned_pdf_are_not_read_free():
    assert bill_photo.read_free(bill_photo.prepare(png(), "bill.jpg")) is None
    blank = FPDF()
    blank.add_page()
    assert bill_photo.read_free(bill_photo.prepare(bytes(blank.output()), "scan.pdf")) is None


def test_read_uses_ai_only_when_needed():
    calls = []
    ai = FakeAI(SALES)
    allow = lambda: calls.append(1) or True  # noqa: E731
    d, how = bill_photo.read(bill_photo.prepare(xlsx(), "o.xlsx"), "Shop", "", "", ai, allow)
    assert how == "free" and calls == [] and not getattr(ai, "contents", None) and d.items
    d, how = bill_photo.read(bill_photo.prepare(png(), "b.jpg"), "Shop", "", "", ai, allow)
    assert how == "ai" and calls == [1] and d.items
    assert bill_photo.read(bill_photo.prepare(png(), "b.jpg"), "Shop", "", "", None, allow)[1] == "needs_ai"
    assert bill_photo.read(bill_photo.prepare(png(), "b.jpg"), "Shop", "", "", ai, lambda: False)[1] == "ai_limit"


# ---------------- web ----------------

def test_upload_works_without_ai(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    page = web.get("/app/bills/photo").text
    assert 'type="file"' in page and "read free" in page and "need AI reading" in page
    assert "data-camera" not in page  # no camera button when photos can't be read
    r = web.post("/app/bills/photo", data={"csrf": page_csrf(web, "/app/bills/photo")},
                 files={"photo": ("invoice.csv", INVOICE_CSV.encode(), "text/csv")})
    assert 'value="Havells Wire 1.5mm"' in r.text and 'value="1450"' in r.text
    r = web.post("/app/bills/photo", data={"csrf": page_csrf(web, "/app/bills/photo")},
                 files={"photo": ("bill.jpg", png(), "image/jpeg")})
    assert "need AI reading" in r.text
    assert db.scalar(select(UsageCounter).where(UsageCounter.kind == "doc_ai")) is None


def test_ai_photo_reads_have_a_monthly_allowance(web, fake_wa, db):
    ai = FakeAI(SALES)
    app.dependency_overrides[get_bill_ai] = lambda: ai
    try:
        login(web, fake_wa, OWNER)
        b = biz(db)
        b.plan, b.paid_until = "basic", NOW.replace(year=NOW.year + 1)
        db.commit()
        assert "10 of 10 left this month" in web.get("/app/bills/photo").text
        for _ in range(10):
            web.post("/app/bills/photo", data={"csrf": page_csrf(web, "/app/bills/photo")},
                     files={"photo": ("bill.jpg", png(), "image/jpeg")})
        assert plans.usage(db, biz(db), "doc_ai", NOW) == (10, 10)
        r = web.post("/app/bills/photo", data={"csrf": page_csrf(web, "/app/bills/photo")},
                     files={"photo": ("bill.jpg", png(), "image/jpeg")})
        assert "AI photo reads are used up" in r.text and len(ai.contents) == 10
        r = web.post("/app/bills/photo", data={"csrf": page_csrf(web, "/app/bills/photo")},
                     files={"photo": ("invoice.csv", INVOICE_CSV.encode(), "text/csv")})
        assert 'value="Havells Wire 1.5mm"' in r.text  # digital files: still free after the limit
        assert "Bill photos read by AI" in web.get("/app/plan").text
    finally:
        app.dependency_overrides.pop(get_bill_ai, None)


# ---------------- WhatsApp ----------------

def test_whatsapp_pdf_bill_read_without_ai(shop):  # noqa: F811 - fixture
    reply = send_photo(shop, None, data=pdf_bill(), filename="invoice.pdf")
    assert "Cement 50kg" in reply and "Ramesh Traders" in reply  # the usual Yes/No before anything is saved


def test_whatsapp_photo_without_ai_explains(shop):  # noqa: F811 - fixture
    assert "AI reading isn't switched on" in send_photo(shop, None)


def test_xlsx_helper_unchanged():
    assert io.BytesIO(xlsx()).read(2) == b"PK"
