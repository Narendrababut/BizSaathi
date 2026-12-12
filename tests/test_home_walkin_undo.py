"""Home shows New bill, sales and money in (paid bills count, credit-note returns don't); walk-in cash sales share
one "Cash sale" customer and must be paid; Undo on a customer page undoes only that customer's last entry."""

from datetime import timedelta

from conftest import NOW
from sqlalchemy import func, select
from test_flow import OWNER
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import credit
from app.main import app
from app.models import Bill, Contact, LedgerEntry
from app.web.deps import get_now


def _bill(web, **kw):
    data = {"csrf": page_csrf(web, "/app/bills/new"), "item0": "Cable", "rate0": "100"} | kw
    return web.post("/app/bills/new", data=data)


def test_home_has_new_bill_sales_and_money_in(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _bill(web, contact_id="walkin", pay="cash")
    _bill(web, new_name="Ravi", pay="credit", rate0="300")
    db.expire_all()
    ravi = db.scalar(select(Contact).where(Contact.name == "Ravi"))
    web.post(f"/app/customers/{ravi.id}/entry", data={"csrf": page_csrf(web, f"/app/customers/{ravi.id}"),
                                                       "kind": "payment", "amount": "50", "via": "upi"})
    page = web.get("/app").text
    assert 'href="/app/bills/new"' in page and "Sales today" in page
    assert "₹400" in page  # sales: 100 + 300
    assert "₹150" in page  # money in: 100 cash bill + 50 UPI


def test_walkin_must_pay_and_shares_one_contact(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _bill(web, contact_id="walkin", pay="credit")
    assert "must be paid now" in r.text
    _bill(web, contact_id="walkin", pay="upi")
    _bill(web, contact_id="walkin", pay="cash")
    db.expire_all()
    assert db.scalar(select(func.count(Contact.id)).where(Contact.name == credit.CASH_SALE)) == 1
    assert db.scalar(select(func.count(Bill.id)).where(Bill.paid.is_(True))) == 2
    assert db.scalar(select(func.count(LedgerEntry.id))) == 0  # nothing owed


def test_undo_on_a_customer_page_is_only_that_customer(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    ravi, sita = credit.create_contact(db, b, "Ravi"), credit.create_contact(db, b, "Sita")
    credit.add_entry(db, b, ravi, "credit", 50000, "cement", at=NOW)
    credit.add_entry(db, b, sita, "credit", 20000, "paint", at=NOW + timedelta(minutes=1))
    db.commit()
    app.dependency_overrides[get_now] = lambda: NOW + timedelta(minutes=5)
    page = web.get(f"/app/customers/{ravi.id}").text
    assert "Undo: cement ₹500" in page
    web.post(f"/app/customers/{ravi.id}/undo", data={"csrf": page_csrf(web, f"/app/customers/{ravi.id}")})
    db.expire_all()
    assert credit.balance(db, ravi) == 0 and credit.balance(db, sita) == 20000
    assert "Undo:" not in web.get(f"/app/customers/{ravi.id}").text
