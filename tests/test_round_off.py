"""Founder (2026-12-18): "Invoice round off to the nearest value final total; price should be rounded off for all
the items". Every sales bill (tax invoice, bill of supply, simple bill, WhatsApp bill), quotation and credit note
ends on a whole rupee with the difference on a round-off line that the books post; item prices with GST are whole
rupees. Purchase bills keep exact paise (they are checked against the supplier's printed total)."""

from conftest import NOW
from test_flow import OWNER
from test_gst_scheme import _shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, books, credit, gst, pricing
from app.engines.gst import LineIn
from app.models import Bill, Business


def test_simple_bill_total_is_rounded_to_the_rupee(db):
    b = _shop(db, "unregistered", gstin=None)
    c = credit.create_contact(db, b, "Anil")
    bill = bills.create_invoice(db, b, c, [LineIn("Tape", "1.5", 4050, "", "", 0)], paid=False, at=NOW)
    assert bill.total_paise == 6100 and bill.round_off_paise == 25  # ₹60.75 -> ₹61
    assert credit.balance(db, c) == 6100 and books.trial_balance(db, b).balanced


def test_round_down_and_tax_invoice(db):
    b = _shop(db, "regular")
    c = credit.create_contact(db, b, "Ravi")
    bill = bills.create_invoice(db, b, c, [LineIn("Wire", "1", 10020, "8544", "m", 1800)], paid=True, at=NOW)
    assert bill.total_paise == 11800 and bill.round_off_paise == -24  # ₹118.24 -> ₹118
    assert books.trial_balance(db, b).balanced


def test_whatsapp_bill_is_rounded_and_books_balance(db):
    b = _shop(db, "unregistered", gstin=None)
    c = credit.create_contact(db, b, "Suresh")
    bill = bills.create_bill(db, b, c, [{"name": "Rope", "qty": "2.5", "price": 3330}], paid=False, at=NOW)
    assert bill.total_paise == 8300 and bill.round_off_paise == -25  # ₹83.25 -> ₹83
    assert credit.balance(db, c) == 8300 and books.trial_balance(db, b).balanced


def test_compute_rounds_unless_told_not_to():
    lines = [LineIn("Tape", "1", 4050, "", "", 0)]
    assert gst.compute(lines, taxed=False).total == 4100
    assert gst.compute(lines, taxed=False, round_rupee=False).total == 4050  # purchases, line workings


def test_item_prices_with_gst_are_whole_rupees():
    for before, gst_bp in ((8500, 1800), (8475, 1800), (12345, 1200), (999, 500)):
        assert pricing.with_gst(before, gst_bp) % 100 == 0
    shop = Business(gstin="29ABCDE1234F1Z5", gst_scheme="regular", prices_incl_gst=False)
    assert pricing.sale_prices(8500, 1800, shop) == (8500, 10000)
    assert pricing.for_bill(8500, 1800, shop, True) == 10000  # filled on a GST-inclusive bill as ₹100


def test_new_bill_form_shows_round_off(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    data = {"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ramesh", "pay": "credit",
            "item0": "Tape", "qty0": "1.5", "rate0": "40.50"}
    r = web.post("/app/bills/new", data=data, follow_redirects=False)
    assert r.status_code == 303
    bill = db.query(Bill).order_by(Bill.id.desc()).first()
    assert bill.total_paise == 6100 and bill.round_off_paise == 25
    html = web.get(r.headers["location"]).text
    assert "Round off" in html and "₹61" in html
    form = web.get("/app/bills/new").text
    assert 'data-totals data-round' in form and 'data-row="round"' in form
