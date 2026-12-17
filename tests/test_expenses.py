"""Founder (2026-12-17), from the study of the leading billing apps: record rent, salary, electricity, transport...
in a few taps. Each expense is a payment voucher (Dr expense ledger, Cr Cash or Bank), so the P&L and cash book
show it; delete takes it out on its own date."""

from datetime import date

from sqlalchemy import select
from test_flow import OWNER
from test_purchases import _web_shop
from test_web import OTHER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import books, expenses, reports
from app.engines.expenses import ExpenseError
from app.models import Account, Voucher


def _add(web, **extra):
    data = {"csrf": page_csrf(web, "/app/expenses"), "amount": "12000", "cat": "rent", "via": "cash",
            "day": "2026-12-05", "note": "December rent"} | extra
    return web.post("/app/expenses", data=data, follow_redirects=False)


def test_expense_posts_a_payment_voucher_and_lowers_profit(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    page = web.get("/app/expenses").text
    assert "Add an expense" in page and "Electricity" in page and "Tea &amp; food" in page
    before = reports.pnl(db, b, date(2026, 12, 1), date(2026, 12, 31)).net_profit
    r = _add(web)
    assert r.status_code == 303 and "month=2026-12" in r.headers["location"]
    db.expire_all()
    v = db.scalar(select(Voucher).where(Voucher.vtype == "payment"))
    assert v.on == date(2026, 12, 5) and v.narration == "Expense: Rent - December rent"
    rent = db.scalar(select(Account).where(Account.key == "exp_rent"))
    assert rent.group == "indirect_expenses" and books.balance(db, rent) == 1200000
    assert books.balance(db, books.system(db, b, "cash")) == -1200000
    assert reports.pnl(db, b, date(2026, 12, 1), date(2026, 12, 31)).net_profit == before - 1200000
    _add(web, amount="850", cat="power", via="upi", note="")
    db.expire_all()
    assert books.balance(db, books.system(db, b, "bank")) == -85000
    html = web.get("/app/expenses?month=2026-12").text
    assert "Expense saved" not in html and "₹12,850" in html and "December rent" in html and "Bank / UPI" in html
    rows = expenses.rows(db, b, date(2026, 12, 1), date(2026, 12, 31))
    assert [(e.account.key, e.amount, e.via, e.note) for e in rows] == [
        ("exp_power", 85000, "bank", ""), ("exp_rent", 1200000, "cash", "December rent")]  # newest first
    assert "₹0" in web.get("/app/expenses?month=2026-11").text


def test_new_category_and_delete(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _add(web, cat="new", new_cat="Packing material", amount="300")
    db.expire_all()
    acc = db.scalar(select(Account).where(Account.name == "Packing material"))
    assert acc.group == "indirect_expenses" and acc.key is None
    assert f'value="a{acc.id}"' in web.get("/app/expenses").text
    _add(web, cat=f"a{acc.id}", amount="200")
    e = expenses.rows(db, b, date(2026, 12, 1), date(2026, 12, 31))[0]
    r = web.post(f"/app/expenses/{e.voucher.id}/delete", data={"csrf": page_csrf(web, "/app/expenses")})
    assert "Expense deleted" in r.text
    db.expire_all()
    rev = db.scalar(select(Voucher).where(Voucher.reverses_id == e.voucher.id))
    assert rev.on == e.voucher.on and books.balance(db, acc) == 30000
    r = web.post(f"/app/expenses/{e.voucher.id}/delete", data={"csrf": page_csrf(web, "/app/expenses")})
    assert 'class="alert"' in r.text  # already deleted
    assert "₹300" in web.get("/app/expenses").text


def test_refusals(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    for extra, words in (({"amount": "abc"}, "Please enter an amount"), ({"day": "2026-12-31"}, "after today"),
                         ({"day": "2024-01-01"}, "too far back"), ({"cat": "new", "new_cat": ""}, "new category"),
                         ({"cat": "xyz"}, "what the expense was for")):
        r = _add(web, **extra)
        assert r.status_code == 200 and words in r.text, extra
        assert 'value="December rent"' in r.text  # what was typed is kept
    assert db.scalar(select(Voucher).where(Voucher.vtype == "payment")) is None
    # a supplier/customer ledger or a system ledger like Round Off can't be used as an expense
    with __import__("pytest").raises(ExpenseError):
        expenses.add(db, b, books.system(db, b, "round_off"), 100, "cash", date(2026, 12, 1), at=None)
    other = biz(db, OTHER)
    books.start_for_new_shop(db, other, None)
    db.commit()
    acc = expenses.ledger(db, other, "rent")
    db.commit()
    assert "what the expense was for" in _add(web, cat=f"a{acc.id}").text  # another shop's ledger


def test_owner_only_and_links(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    assert 'href="/app/expenses"' in web.get("/app").text and 'href="/app/expenses"' in web.get("/app/more").text
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    assert web.get("/app/expenses").status_code == 403
    assert 'href="/app/expenses"' not in web.get("/app/more").text
