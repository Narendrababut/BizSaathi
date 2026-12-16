"""How a bill was paid (cash / UPI / bank / part-paid) goes to the right book, payments on the customer page carry
their mode, and bills can be dated back to the 1st of last month (never ahead)."""

from datetime import date, timedelta

from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import KA, _shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.dates import to_ist
from app.engines import bills, books, credit
from app.engines.gst import LineIn
from app.models import Bill, Business, Contact


def _bal(db, b, key):
    return books.balance(db, books.system(db, b, key))


def _line():
    return [LineIn("Drill", "1", 100000, "8467", "pcs", 1800)]


def test_upi_paid_bill_goes_to_bank_and_cash_to_cash(db):
    b = _shop(db, "regular")
    c = credit.create_contact(db, b, "Ramesh")
    bills.create_invoice(db, b, c, _line(), paid=True, at=NOW, via="upi")
    bills.create_invoice(db, b, c, _line(), paid=True, at=NOW, via="cash")
    assert _bal(db, b, "bank") == 118000 and _bal(db, b, "cash") == 118000
    assert credit.balance(db, c) == 0


def test_part_paid_bill_leaves_the_rest_due(db):
    b = _shop(db, "regular")
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, _line(), paid=False, at=NOW, via="bank", paid_now=50000)
    assert not bill.paid and bill.paid_now_paise == 50000 and bill.paid_via == "bank"
    assert credit.balance(db, c) == 68000
    assert _bal(db, b, "bank") == 50000 and books.trial_balance(db, b).balanced
    assert b"%PDF" == bills.render_pdf(b, c, bill)[:4]


def test_bill_dates():
    today = to_ist(NOW).date()  # 10 Dec 2026
    assert bills.date_problem(today, NOW) is None
    assert bills.date_problem(date(2026, 11, 1), NOW) is None
    assert bills.date_problem(date(2025, 4, 1), NOW) is None  # missed bills: back to the start of last FY
    assert bills.date_problem(date(2025, 3, 31), NOW) == "bad_bill_date"
    assert bills.earliest_bill_date(NOW) == date(2025, 4, 1)
    assert bills.date_problem(today + timedelta(days=1), NOW) == "bad_bill_date"
    at = bills.bill_time(date(2026, 11, 30), NOW)
    assert to_ist(at).date() == date(2026, 11, 30) and bills.bill_time(today, NOW) == NOW


def test_web_bill_with_upi_part_payment_and_back_date(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    page = web.get("/app/bills/new").text
    assert 'name="pay"' in page and 'name="bill_date"' in page and 'value="2026-12-10"' in page
    r = web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                         "item0": "Cable", "rate0": "1000", "gst0": "18", "bill_date": "2025-03-31"})
    assert "before the start of last financial year" in r.text and db.scalar(select(Bill)) is None
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                     "item0": "Cable", "rate0": "1000", "gst0": "18", "bill_date": "2026-11-28",
                                     "pay": "upi", "paid_amount": "500"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    assert to_ist(bill.created_at).date() == date(2026, 11, 28) and bill.paid_now_paise == 50000
    ravi = db.scalar(select(Contact).where(Contact.name == "Ravi"))
    assert credit.balance(db, ravi) == 118000 - 50000


def test_web_payment_by_upi_goes_to_bank(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/books/enable", data={"csrf": page_csrf(web, "/app/books")})
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                     "item0": "Cable", "rate0": "1000", "pay": "credit"})
    db.expire_all()
    ravi = db.scalar(select(Contact).where(Contact.name == "Ravi"))
    web.post(f"/app/customers/{ravi.id}/entry", data={"csrf": page_csrf(web, f"/app/customers/{ravi.id}"),
                                                       "kind": "payment", "amount": "400", "via": "upi"})
    db.expire_all()
    assert credit.balance(db, ravi) == 60000
    shop = db.get(Business, ravi.business_id)
    assert books.balance(db, books.system(db, shop, "bank")) == 40000
