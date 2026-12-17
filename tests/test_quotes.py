"""Founder (2026-12-17), from the study of the leading billing apps: quotations (estimates) that are shared as a PDF
and turned into a bill with one tap. A quotation moves nothing (no voucher, stock or dues); the bill made from it
has the same lines and total, and the quotation is then marked as billed."""

import io
import re

import pypdf
from sqlalchemy import func, select
from test_flow import OWNER
from test_purchases import _web_shop
from test_web import OTHER, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.models import Bill, LedgerEntry, Quote, StockMove, Voucher


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)


def _quote(web, **extra):
    data = {"csrf": page_csrf(web, "/app/quotes/new"), "new_name": "Ramesh", "item0": "Cement bag", "qty0": "10",
            "rate0": "350", "valid_days": "15", "qnote": "Delivery in 3 days"} | extra
    return web.post("/app/quotes/new", data=data, follow_redirects=False)


def _counts(db):
    return [db.scalar(select(func.count(m.id))) for m in (Bill, LedgerEntry, StockMove, Voucher)]


def test_quotation_saves_nothing_but_itself_and_makes_a_pdf(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    form = web.get("/app/quotes/new").text
    assert "New quotation" in form and 'name="valid_days"' in form and 'value="walkin"' not in form
    assert 'name="pay"' not in form and 'name="bill_date"' not in form and "Save quotation" in form
    before = _counts(db)
    r = _quote(web)
    q = db.scalar(select(Quote))
    assert r.status_code == 303 and r.headers["location"].startswith(f"/app/quotes/{q.id}?made=1")
    assert _counts(db) == before  # no bill, dues, stock or voucher
    assert q.total_paise == 350000 and q.status == "open" and q.number == "QT/26-27/0001"
    assert (q.valid_until - q.created_at.date()).days in (15, 16)
    page = web.get(r.headers["location"]).text
    assert "Quotation saved" in page and "Make bill from this quotation" in page and "₹3,500" in page
    assert f'data-share-file="/app/quotes/{q.id}.pdf"' in page and "https://wa.me/?text=Quotation" in page
    text = _text(web.get(f"/app/quotes/{q.id}.pdf").content)
    assert "QUOTATION" in text and "QT/26-27/0001" in text and "Prices valid until" in text
    assert "Delivery in 3 days" in text and "Added to your account" not in text and "BILL" not in text
    assert "Quotations: 1" in web.get("/app/quotes").text
    assert 'href="/app/quotes/new"' in web.get("/app").text and 'href="/app/quotes"' in web.get("/app/bills").text


def test_gst_quotation_pdf_is_not_a_tax_invoice(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    _quote(web, gst0="18")
    q = db.scalar(select(Quote))
    assert q.doc_kind == "tax_invoice" and q.cgst_paise + q.sgst_paise > 0
    text = _text(web.get(f"/app/quotes/{q.id}.pdf").content)
    assert "QUOTATION" in text and "Quotation no: QT/26-27/0001" in text
    assert "TAX INVOICE" not in text and "reverse charge" not in text and "Scan to pay" not in text
    assert "CGST" in web.get(f"/app/quotes/{q.id}").text


def test_make_bill_from_quotation(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _quote(web, qty1="2", item1="Sand", rate1="1000", disc_pct1="10")
    q = db.scalar(select(Quote))
    html = web.get(f"/app/quotes/{q.id}/bill").text
    assert f'name="from_quote" value="{q.id}"' in html and "Filled in from quotation QT/26-27/0001" in html
    assert 'value="Cement bag"' in html and 'value="Sand"' in html and "Make bill" in html
    assert f'name="contact_id" value="{q.contact_id}"' in html
    rows = dict(re.findall(r'name="([a-z_]+\d+)"[^>]*value="([^"]*)"', html))
    data = {"csrf": page_csrf(web, "/app/bills/new"), "contact_id": str(q.contact_id), "pay": "credit",
            "from_quote": str(q.id)} | rows
    r = web.post("/app/bills/new", data=data, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    bill = db.scalar(select(Bill))
    q = db.get(Quote, q.id)
    assert bill.total_paise == q.total_paise == 350000 + 180000
    assert q.status == "billed" and q.bill_id == bill.id
    assert "is marked as billed" in web.get(r.headers["location"]).text
    page = web.get(f"/app/quotes/{q.id}").text
    assert "Make bill from this quotation" not in page and f'href="/app/bills/{bill.id}"' in page
    assert web.get(f"/app/quotes/{q.id}/bill").url.path == f"/app/quotes/{q.id}"  # can't bill twice
    data["csrf"] = page_csrf(web, "/app/bills/new")
    web.post("/app/bills/new", data=data)  # a second bill posted with the same quote: the quote keeps the first
    db.expire_all()
    assert db.get(Quote, q.id).bill_id == bill.id


def test_lost_reopen_errors_and_other_shops(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _quote(web, valid_days="0")
    assert r.status_code == 200 and "from 1 to 180" in r.text and 'value="Cement bag"' in r.text
    assert "Pick the customer" in _quote(web, new_name="").text
    r = _quote(web, item0="")
    assert r.status_code == 200 and 'class="alert"' in r.text and db.scalar(select(Quote)) is None
    _quote(web)
    q = db.scalar(select(Quote))
    web.post(f"/app/quotes/{q.id}/lost", data={"csrf": page_csrf(web, f"/app/quotes/{q.id}")})
    db.expire_all()
    assert db.get(Quote, q.id).status == "lost"
    assert "Lost" in web.get("/app/quotes?status=lost").text and "No quotations" in web.get("/app/quotes").text
    web.post(f"/app/quotes/{q.id}/reopen", data={"csrf": page_csrf(web, f"/app/quotes/{q.id}")})
    db.expire_all()
    assert db.get(Quote, q.id).status == "open"
    login(web, fake_wa, OTHER)
    assert web.get(f"/app/quotes/{q.id}").status_code == 404
    assert web.get(f"/app/quotes/{q.id}.pdf").status_code == 404
    assert "QT/26-27" not in web.get("/app/quotes?status=all").text
