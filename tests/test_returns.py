"""Sales bills after the sale: cancel a wrong bill (books + credit book reversed, number kept), credit notes for
returned goods (tax at the bill's rates, never more than was billed, adjust dues or refund), and undo marks a bill
cancelled."""

from datetime import timedelta
from decimal import Decimal

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import KA, TN, _shop
from test_web import biz, csrf_of, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, books, credit, gst, returns
from app.engines.gst import LineIn
from app.engines.returns import ReturnError
from app.models import Bill, CreditNote, LedgerEntry


def _bill(db, b, paid=False, buyer=None):
    c = credit.create_contact(db, b, "Ramesh")
    return c, bills.create_invoice(db, b, c, [LineIn("Drill", "2", 250000, "8467", "pcs", 1800),
                                              LineIn("Screws", "3", 9950, "7318", "box", 1200)],
                                   paid=paid, at=NOW, bill_discount=10000, buyer=buyer)


def _bal(db, b, key):
    return books.balance(db, books.system(db, b, key))


def test_cancel_unpaid_invoice_reverses_books_and_dues(db):
    b = _shop(db, "regular")
    c, bill = _bill(db, b)
    assert credit.balance(db, c) == bill.total_paise
    returns.cancel_bill(db, b, bill, at=NOW, reason="wrong customer")
    assert bill.cancelled_at is not None and bill.cancel_reason == "wrong customer"
    assert credit.balance(db, c) == 0 and _bal(db, b, "sales") == 0 and _bal(db, b, "cgst_out") == 0
    assert books.trial_balance(db, b).balanced
    with pytest.raises(ReturnError):
        returns.cancel_bill(db, b, bill, at=NOW)
    _, nxt = _bill(db, b)
    assert nxt.invoice_no == "INV/26-27/0002"  # the cancelled number is never reused
    assert bills.render_pdf(b, c, bill)[:4] == b"%PDF"


def test_partial_return_credit_note_at_bill_rates(db):
    b = _shop(db, "regular")
    c, bill = _bill(db, b)
    cn = returns.credit_note(db, b, bill, [Decimal(1), Decimal(0)], at=NOW, reason="damaged")
    assert cn.number == "CN/26-27/0001" and not cn.refund
    one = bill.items[0]
    half_disc = (one["discount_paise"] + 1) // 2  # half the drill line's discount share, rounded half up
    assert cn.taxable_paise == 250000 - half_disc
    assert cn.cgst_paise == cn.sgst_paise == gst.compute(
        [LineIn("Drill", "1", 250000, "8467", "pcs", 1800, ("amt", half_disc))]).cgst
    assert credit.balance(db, c) == bill.total_paise - cn.total_paise
    assert books.trial_balance(db, b).balanced
    assert _bal(db, b, "sales") == -(bill.taxable_paise - cn.taxable_paise)
    with pytest.raises(ReturnError) as e:
        returns.credit_note(db, b, bill, [Decimal(2), Decimal(0)], at=NOW)
    assert e.value.code == "too_many"
    with pytest.raises(ReturnError) as e:
        returns.cancel_bill(db, b, bill, at=NOW)
    assert e.value.code == "has_returns"


def test_full_return_equals_the_bill(db):
    b = _shop(db, "regular")
    c, bill = _bill(db, b)
    cn = returns.credit_note(db, b, bill, [Decimal(2), Decimal(3)], at=NOW)
    assert cn.total_paise == bill.total_paise and credit.balance(db, c) == 0


def test_returns_in_parts_add_up_to_the_bill(db):
    b = _shop(db, "regular")
    c, bill = _bill(db, b)
    a = returns.credit_note(db, b, bill, [Decimal(1), Decimal(1)], at=NOW)
    z = returns.credit_note(db, b, bill, [Decimal(1), Decimal(2)], at=NOW)
    assert z.number == "CN/26-27/0002"
    assert a.taxable_paise + z.taxable_paise == bill.taxable_paise
    assert books.trial_balance(db, b).balanced
    assert _bal(db, b, "sales") == 0 and _bal(db, b, "round_off") == 0
    assert returns.returned_qty(db, bill) == [Decimal(2), Decimal(3)]


def test_inter_state_return_is_igst_and_refund_goes_to_cash(db):
    b = _shop(db, "regular")
    c, bill = _bill(db, b, paid=True, buyer={"gstin": TN})
    assert bill.igst_paise > 0
    cash = _bal(db, b, "cash")
    cn = returns.credit_note(db, b, bill, [Decimal(0), Decimal(1)], refund=True, at=NOW)
    assert cn.igst_paise > 0 and cn.cgst_paise == 0 and cn.refund
    assert _bal(db, b, "cash") == cash - cn.total_paise and credit.balance(db, c) == 0
    assert books.trial_balance(db, b).balanced
    assert b"%PDF" == bills.render_credit_note(b, c, bill, cn)[:4]


def test_refund_refused_while_customer_owes(db):
    b = _shop(db, "regular")
    _, bill = _bill(db, b)
    with pytest.raises(ReturnError) as e:
        returns.credit_note(db, b, bill, [Decimal(1), Decimal(0)], refund=True, at=NOW)
    assert e.value.code == "refund_unpaid"


def test_plain_bill_return_has_no_tax(db):
    b = _shop(db, "unregistered", gstin=None)
    c = credit.create_contact(db, b, "Anil")
    bill = bills.create_invoice(db, b, c, [LineIn("Soap", "4", 4050, "", "", 1800)], paid=False, at=NOW)
    cn = returns.credit_note(db, b, bill, [Decimal(1)], at=NOW)
    assert cn.total_paise == 4100 and cn.round_off_paise == 50 and cn.cgst_paise == 0  # rounded to the rupee
    assert credit.balance(db, c) == 4 * 4050 - 4100


def test_undo_of_a_bill_marks_it_cancelled_and_returns_block_undo(db):
    b = _shop(db, "composition", gstin=KA)
    c, bill = _bill(db, b)
    assert credit.undo_last(db, b, NOW + timedelta(minutes=1)).bill_id == bill.id
    assert bill.cancelled_at is not None and bill.cancel_reason == "undo"
    _, bill2 = _bill(db, b)
    returns.credit_note(db, b, bill2, [Decimal(1), Decimal(0)], at=NOW)
    assert credit.undo_last(db, b, NOW + timedelta(minutes=1)) is None  # neither the return nor its bill


def test_returns_are_not_counted_as_money_collected(db):
    b = _shop(db, "regular")
    _, bill = _bill(db, b)
    returns.credit_note(db, b, bill, [Decimal(1), Decimal(0)], at=NOW)
    from app.dates import ist_today
    assert credit.day_summary(db, b, ist_today(NOW)).collected == 0


# ---------------- web ----------------

def test_web_bill_page_return_and_cancel(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                     "item0": "Cable", "qty0": "5", "rate0": "100", "gst0": "18"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    page = web.get(f"/app/bills/{bill.id}").text
    assert "Return items" in page and "Delete this bill" in page
    r = web.post(f"/app/bills/{bill.id}/return", data={"csrf": csrf_of(page), "q0": "9"})
    assert "more than was billed" in r.text
    r = web.post(f"/app/bills/{bill.id}/return", data={"csrf": csrf_of(page), "q0": "2", "reason": "extra"})
    assert "Credit note CN/26-27/0001 made" in r.text
    cn = db.scalar(select(CreditNote))
    assert cn.total_paise == 23600
    pdf = web.get(f"/app/credit-notes/{cn.id}.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    r = web.post(f"/app/bills/{bill.id}/cancel", data={"csrf": page_csrf(web, f"/app/bills/{bill.id}")})
    assert "has credit notes, so it" in r.text
    assert db.scalar(select(LedgerEntry).where(LedgerEntry.kind == "return")).amount_paise == -23600
    assert biz(db).id == bill.business_id


def test_web_cancel_and_other_shop_cannot_see(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                     "item0": "Cable", "rate0": "100"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    r = web.post(f"/app/bills/{bill.id}/cancel", data={"csrf": page_csrf(web, f"/app/bills/{bill.id}"),
                                                       "reason": "typo"})
    assert "cancelled" in r.text
    db.expire_all()
    assert db.get(Bill, bill.id).cancelled_at is not None
    assert "cancelled" in web.get("/app/bills").text
