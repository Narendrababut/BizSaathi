"""Double-entry books: chart of accounts, balanced vouchers only, number series per type per FY, cancel by
reversal, trial balance, switching on (opening voucher from the credit book) and mirroring of the credit book,
bills, GST invoices, UPI payments and undo."""

from datetime import UTC, date, datetime

import pytest
from conftest import NOW
from sqlalchemy import func, select
from test_flow import chat as chat  # noqa: F401 - fixture
from test_flow import shop as shop  # noqa: F401 - fixture
from test_web import OTHER, OWNER, biz, csrf_of, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, books, credit
from app.engines.books import BooksError
from app.engines.gst import LineIn
from app.models import Account, Business, Contact, Voucher, VoucherLine


def _biz(db, wa="919000000009", gstin=None, state="33"):
    b = Business(owner_wa_id=wa, name="Tools Co", onboarding_step="done", gstin=gstin, state_code=state)
    db.add(b)
    db.flush()
    return b


def _tb_ok(db, b):
    tb = books.trial_balance(db, b)
    assert tb.balanced, (tb.debit, tb.credit)
    return tb


def _bal(db, b, key):
    return books.balance(db, books.system(db, b, key))


# ---------------- engine ----------------

def test_chart_seeded_once(db):
    b = _biz(db)
    books.seed_chart(db, b)
    books.seed_chart(db, b)
    keys = set(db.scalars(select(Account.key).where(Account.business_id == b.id)))
    assert keys == set(books.SYSTEM_ACCOUNTS)
    for _, (_, group) in books.SYSTEM_ACCOUNTS.items():
        assert group in books.GROUPS


def test_only_balanced_vouchers_are_saved(db):
    b = _biz(db)
    books.seed_chart(db, b)
    cash, sales = books.system(db, b, "cash"), books.system(db, b, "sales")
    for lines, code in (([(cash, 100), (sales, -99)], "unbalanced"),
                        ([(cash, 100)], "too_few_lines"),
                        ([(cash, 100), (sales, -100), (sales, 0)], "zero_line"),
                        ([(cash, 1.5), (sales, -1.5)], "not_paise")):
        with pytest.raises(BooksError) as e:
            books.post(db, b, "journal", lines, NOW)
        assert e.value.code == code
    with pytest.raises(BooksError):
        books.post(db, b, "nonsense", [(cash, 1), (sales, -1)], NOW)
    assert db.scalar(select(func.count(Voucher.id))) == 0


def test_accounts_of_another_business_are_refused(db):
    a, other = _biz(db), _biz(db, "919000000008")
    books.seed_chart(db, a)
    books.seed_chart(db, other)
    with pytest.raises(BooksError) as e:
        books.post(db, a, "journal", [(books.system(db, a, "cash"), 100), (books.system(db, other, "sales"), -100)])
    assert e.value.code == "wrong_business"
    c = credit.create_contact(db, other, "Ravi")
    with pytest.raises(BooksError):
        books.party(db, a, c)


def test_numbers_per_type_per_financial_year(db):
    b = _biz(db)
    cash, cap = books.system(db, b, "cash"), books.system(db, b, "capital")
    v1 = books.post(db, b, "receipt", [(cash, 500), (cap, -500)], NOW)
    v2 = books.post(db, b, "receipt", [(cash, 500), (cap, -500)], NOW)
    j1 = books.post(db, b, "journal", [(cash, 500), (cap, -500)], NOW)
    april = books.post(db, b, "receipt", [(cash, 500), (cap, -500)], datetime(2027, 4, 1, 5, 0, tzinfo=UTC))
    assert (v1.number, v2.number, j1.number) == ("RCT/26-27/0001", "RCT/26-27/0002", "JRN/26-27/0001")
    assert april.number == "RCT/27-28/0001" and april.on == date(2027, 4, 1)


def test_cancel_is_a_reversal_once(db):
    b = _biz(db)
    cash, cap = books.system(db, b, "cash"), books.system(db, b, "capital")
    v = books.post(db, b, "journal", [(cash, 70000), (cap, -70000)], NOW)
    r = books.cancel(db, b, v, reason="typo")
    assert r.reverses_id == v.id and r.narration == f"Cancels {v.number}: typo"
    assert books.balance(db, cash) == 0 and db.scalar(select(func.count(VoucherLine.id))) == 4
    for target in (v, r):
        with pytest.raises(BooksError):
            books.cancel(db, b, target)


def test_trial_balance_and_ledger(db):
    b = _biz(db)
    cash, cap = books.system(db, b, "cash"), books.system(db, b, "capital")
    rent = books.create_account(db, b, "Shop Rent", "indirect_expenses")
    books.post(db, b, "receipt", [(cash, 1_00_000_00), (cap, -1_00_000_00)], NOW, "owner capital")
    books.post(db, b, "payment", [(rent, 25_000_00), (cash, -25_000_00)], NOW, "December rent")
    tb = _tb_ok(db, b)
    assert tb.debit == 1_00_000_00 and {r.account.name for r in tb.rows} == {"Cash", "Capital", "Shop Rent"}
    led = books.ledger(db, cash)
    assert [x.running for x in led] == [1_00_000_00, 1_00_000_00 - 25_000_00]
    with pytest.raises(BooksError) as e:
        books.create_account(db, b, "Shop Rent", "indirect_expenses")
    assert e.value.code == "name_taken"
    with pytest.raises(BooksError):
        books.create_account(db, b, "Ravi", "sundry_debtors")  # parties come from customers/suppliers


def test_big_amounts_fit(db):
    b = _biz(db)
    big = 50_00_00_000_00  # ₹50 crore in paise: more than a 32-bit integer holds
    books.post(db, b, "journal", [(books.system(db, b, "bank"), big), (books.system(db, b, "capital"), -big)], NOW)
    db.commit()
    assert _bal(db, b, "bank") == big


# ---------------- switching on + mirroring ----------------

def test_off_by_default_nothing_posted(db):
    b = _biz(db)
    c = credit.create_contact(db, b, "Ravi")
    credit.add_entry(db, b, c, "credit", 50000, at=NOW)
    bills.create_bill(db, b, c, [{"name": "nails", "qty": "1", "price": 1000}], paid=True, at=NOW)
    assert db.scalar(select(func.count(Voucher.id))) == 0


def test_enable_posts_opening_balances(db):
    b = _biz(db)
    ravi, mani, zero = (credit.create_contact(db, b, n) for n in ("Ravi", "Mani", "Zero"))
    credit.add_entry(db, b, ravi, "credit", 50000, at=NOW)
    credit.add_entry(db, b, mani, "credit", 30000, at=NOW)
    credit.add_entry(db, b, mani, "payment", 10000, at=NOW)
    credit.add_entry(db, b, zero, "credit", 5000, at=NOW)
    credit.add_entry(db, b, zero, "payment", 5000, at=NOW)
    v = books.enable(db, b, at=NOW)
    assert b.books_from == date(2026, 12, 10) and v.vtype == "opening"
    assert books.balance(db, books.party(db, b, ravi)) == 50000
    assert books.balance(db, books.party(db, b, mani)) == 20000
    assert _bal(db, b, "opening") == -70000
    assert db.scalar(select(func.count(Account.id)).where(Account.contact_id == zero.id)) == 0
    _tb_ok(db, b)
    with pytest.raises(BooksError):
        books.enable(db, b, at=NOW)


def test_credit_book_mirrored_and_undo_cancels(db):
    b = _biz(db)
    books.enable(db, b, at=NOW)
    ravi = credit.create_contact(db, b, "Ravi")
    credit.add_entry(db, b, ravi, "credit", 80000, "cement", at=NOW)
    credit.add_entry(db, b, ravi, "payment", 30000, at=NOW)
    credit.add_entry(db, b, ravi, "payment", 20000, "UPI (confirmed)", at=NOW, via="bank")
    acc = books.party(db, b, ravi)
    assert books.balance(db, acc) == credit.balance(db, ravi) == 30000
    assert (_bal(db, b, "cash"), _bal(db, b, "bank"), _bal(db, b, "sales")) == (30000, 20000, -80000)
    credit.undo_last(db, b, NOW)  # undoes the UPI payment
    assert books.balance(db, acc) == credit.balance(db, ravi) == 50000 and _bal(db, b, "bank") == 0
    _tb_ok(db, b)


def test_bills_paid_and_unpaid(db):
    b = _biz(db)
    books.enable(db, b, at=NOW)
    ravi = credit.create_contact(db, b, "Ravi")
    bills.create_bill(db, b, ravi, [{"name": "pipe", "qty": "2", "price": 15000}], paid=False, at=NOW)
    bills.create_bill(db, b, ravi, [{"name": "tape", "qty": "1", "price": 4000}], paid=True, at=NOW)
    assert books.balance(db, books.party(db, b, ravi)) == credit.balance(db, ravi) == 30000
    assert _bal(db, b, "cash") == 4000 and _bal(db, b, "sales") == -34000
    assert db.scalar(select(func.count(Voucher.id)).where(Voucher.vtype == "sales")) == 2  # not doubled
    credit.undo_last(db, b, NOW)  # undo the unpaid bill's credit row -> its sales voucher is cancelled
    assert books.balance(db, books.party(db, b, ravi)) == 0 and _bal(db, b, "sales") == -4000
    _tb_ok(db, b)


@pytest.mark.parametrize("buyer_state, intra", [("33", True), ("29", False)])
def test_gst_invoice_posts_tax_and_round_off(db, buyer_state, intra):
    b = _biz(db, gstin="33AAPFU0939F1Z2")
    books.enable(db, b, at=NOW)
    ravi = credit.create_contact(db, b, "Ravi")
    lines = [LineIn("Drill", "2", 95000, "8467", gst_bp=1800, discount=("pct", 1000)),
             LineIn("Bits", "3", 3333, "8207", gst_bp=1200)]
    bill = bills.create_invoice(db, b, ravi, lines, paid=False, at=NOW, bill_discount=5000,
                                buyer={"state_code": buyer_state})
    assert bill.invoice_no and bill.round_off_paise
    assert books.balance(db, books.party(db, b, ravi)) == bill.total_paise
    assert _bal(db, b, "sales") == -bill.taxable_paise
    if intra:
        assert _bal(db, b, "cgst_out") == -bill.cgst_paise and _bal(db, b, "sgst_out") == -bill.sgst_paise
    else:
        assert _bal(db, b, "igst_out") == -bill.igst_paise and _bal(db, b, "cgst_out") == 0
    assert _bal(db, b, "round_off") == -bill.round_off_paise
    _tb_ok(db, b)


def test_bot_flow_keeps_books_in_step(shop):  # noqa: F811
    b = shop.db.scalar(select(Business))
    assert books.is_on(b) and b.books_from == NOW.date()  # new shops start with the books on
    shop.say("Ramesh 500 rice")
    shop.say("Ramesh paid 200")
    shop.say("bill Ramesh: rice 2x60, oil 180")
    shop.say("undo")  # the bill's credit row
    shop.db.expire_all()
    ramesh = shop.contact("Ramesh")
    assert books.balance(shop.db, books.party(shop.db, b, ramesh)) == credit.balance(shop.db, ramesh) == 30000
    _tb_ok(shop.db, b)


# ---------------- web ----------------

def _web_on(web, fake_wa, db):
    biz(db).books_from = None  # a shop from before books were on by default: the owner switches them on
    db.commit()
    login(web, fake_wa, OWNER)
    assert "Start accounting" in web.get("/app/books").text
    assert web.get("/app/books/trial", follow_redirects=False).status_code == 303  # off: back to start page
    web.post("/app/customers/new", data={"name": "Ramesh", "csrf": page_csrf(web)})
    c = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    web.post(f"/app/customers/{c.id}/entry", data={"kind": "credit", "amount": "700", "csrf": page_csrf(web)})
    web.post("/app/books/enable", data={"csrf": page_csrf(web, "/app/books")})
    b = biz(db)
    assert books.is_on(b)
    return b, c


def test_web_books_enable_voucher_cancel(web, fake_wa, db):
    b, c = _web_on(web, fake_wa, db)
    home = web.get("/app/books").text
    assert "Sundry Debtors" in home and "Ramesh" in home and "₹700" in home
    web.post("/app/books/accounts", data={"name": "Shop Rent", "group": "indirect_expenses",
                                          "csrf": page_csrf(web, "/app/books")})
    rent = db.scalar(select(Account).where(Account.business_id == b.id, Account.name == "Shop Rent"))
    cash = books.system(db, b, "cash")
    form = web.get("/app/books/voucher/new?vtype=payment").text
    assert f'value="{books.party(db, b, c).id}"' not in form  # customer ledgers only via the customer page
    data = {"csrf": csrf_of(form), "vtype": "payment", "on": "2026-12-10", "narration": "Dec rent",
            "acc0": str(rent.id), "dr0": "5,000", "acc1": str(cash.id), "cr1": "4999"}
    r = web.post("/app/books/voucher", data=data, follow_redirects=False)
    assert r.status_code == 303 and db.scalar(select(func.count(Voucher.id)).where(Voucher.vtype == "payment")) == 0
    data["cr1"] = "5000"
    web.post("/app/books/voucher", data=data)
    v = db.scalar(select(Voucher).where(Voucher.vtype == "payment"))
    assert v.number == "PMT/26-27/0001" and v.actor == "owner"
    assert books.balance(db, rent) == 500000
    book = web.get("/app/books/daybook").text
    assert "PMT/26-27/0001" in book and "Dec rent" in book
    web.post(f"/app/books/voucher/{v.id}/cancel", data={"csrf": csrf_of(book)})
    db.expire_all()
    assert books.balance(db, rent) == 0 and books.is_cancelled(db, v)
    trial = web.get("/app/books/trial").text
    assert "Debits and credits match" in trial
    assert "Shop Rent" in web.get(f"/app/books/accounts/{rent.id}").text


def test_web_books_refuses_party_rows_future_dates_and_linked_cancel(web, fake_wa, db):
    b, c = _web_on(web, fake_wa, db)
    cash, cap = books.system(db, b, "cash"), books.system(db, b, "capital")
    party_acc = books.party(db, b, c)
    form = web.get("/app/books/voucher/new").text
    base = {"csrf": csrf_of(form), "vtype": "journal", "acc0": str(cash.id), "dr0": "100", "acc1": str(cap.id),
            "cr1": "100"}
    for bad in ({"acc1": str(party_acc.id)}, {"on": "2026-12-11"}, {"dr1": "100"}):
        web.post("/app/books/voucher", data=base | bad)
    assert db.scalar(select(func.count(Voucher.id)).where(Voucher.vtype == "journal")) == 0
    opening = db.scalar(select(Voucher).where(Voucher.vtype == "opening"))
    web.post(f"/app/books/voucher/{opening.id}/cancel", data={"csrf": page_csrf(web)})
    assert not books.is_cancelled(db, opening)
    # another shop's owner can't see or touch these books
    login(web, fake_wa, OTHER)
    assert web.get(f"/app/books/accounts/{cash.id}", follow_redirects=False).status_code == 303
    web.post("/app/books/enable", data={"csrf": page_csrf(web, "/app/books")})
    other = biz(db, OTHER)
    form = web.get("/app/books/voucher/new").text
    web.post("/app/books/voucher", data={"csrf": csrf_of(form), "vtype": "journal", "acc0": str(cash.id),
                                         "dr0": "100", "acc1": str(cap.id), "cr1": "100"})
    assert db.scalar(select(func.count(Voucher.id)).where(Voucher.business_id == other.id)) == 0
