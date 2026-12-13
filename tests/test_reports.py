"""Profit and loss, balance sheet, cash / bank book and supplier ageing from the double-entry books."""

from datetime import date, timedelta

from conftest import NOW
from test_flow import OWNER
from test_gst_scheme import KA, TN, _shop
from test_stock import _item
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, books, credit, purchases, reports, stock
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseIn

DAY = date(2026, 12, 10)


def _trade(db):
    b = _shop(db, "regular")
    _item(db, b)  # 10 drills at 2,000 = 20,000 opening stock
    books.post_opening(db, b, cash=500000, stock_value=2000000, at=NOW)
    c = credit.create_contact(db, b, "Ramesh")
    bills.create_invoice(db, b, c, [LineIn("Drill", "3", 250000, "8467", "pcs", 1800)], paid=False, at=NOW)
    purchases.record(db, b, PurchaseIn("purchase", "KA Supplier", "P1", DAY,
                                       [LineIn("Drill", "10", 230000, "8467", "pcs", 1800)],
                                       supplier_gstin="29AAGCB7383J1Z4"), at=NOW)
    credit.add_entry(db, b, c, "payment", 100000, at=NOW + timedelta(minutes=1))
    s = purchases.find_supplier(db, b, "KA Supplier")
    purchases.pay(db, b, s, 400000, via="cash", at=NOW + timedelta(minutes=2))
    return b


def test_profit_and_loss(db):
    b = _trade(db)
    p = reports.pnl(db, b, DAY, DAY)
    assert sum(x.amount for x in p.sales) == 750000  # net of GST
    assert sum(x.amount for x in p.purchases) == 2300000
    assert p.opening_stock == 2000000
    assert p.closing_stock == stock.closing_value(db, b, DAY)
    assert p.gross_profit == 750000 + p.closing_stock - 2000000 - 2300000
    assert p.net_profit == p.gross_profit  # no running expenses or round-off here


def test_balance_sheet_balances(db):
    b = _trade(db)
    bs = reports.balance_sheet(db, b, DAY)
    assert bs.balanced, (bs.total_assets, bs.total_liabilities)
    names = {x.name: x.amount for x in bs.assets}
    assert names["Cash"] == 500000 + 100000 - 400000
    assert names["Sundry Debtors (customers)"] == 3 * 295000 - 100000
    assert {x.name: x.amount for x in bs.liabilities}["Sundry Creditors (suppliers)"] == 2714000 - 400000
    assert bs.profit == reports.pnl(db, b, DAY, DAY).net_profit
    assert "Stock-in-Hand" not in names  # replaced by the closing stock valuation


def test_balance_sheet_balances_without_stock_or_gst(db):
    b = _shop(db, "unregistered", gstin=None)
    c = credit.create_contact(db, b, "Walk")
    credit.add_entry(db, b, c, "credit", 50000, at=NOW)
    purchases.record(db, b, PurchaseIn("purchase", "X", "A", DAY, [LineIn("Cement", "2", 40000, "", "bag", 2800)],
                                       supplier_gstin=TN), at=NOW)
    assert reports.balance_sheet(db, b, DAY).balanced


def test_cash_book_running_balance(db):
    b = _trade(db)
    opening, rows = reports.money_book(db, b, "cash", DAY, DAY)
    assert opening == 0
    assert [r.amount for r in rows] == [500000, 100000, -400000]
    assert [r.running for r in rows] == [500000, 600000, 200000]
    opening, rows = reports.money_book(db, b, "cash", DAY + timedelta(days=1), DAY + timedelta(days=5))
    assert opening == 200000 and rows == []


def test_payables_age_fifo(db):
    b = _shop(db, "regular", gstin=KA)
    line = [LineIn("Drill", "1", 100000, "8467", "pcs", 1800)]
    purchases.record(db, b, PurchaseIn("purchase", "Far", "P1", date(2026, 10, 1), line, supplier_gstin=TN), at=NOW)
    purchases.record(db, b, PurchaseIn("purchase", "Far", "P2", date(2026, 12, 9), line, supplier_gstin=TN), at=NOW)
    purchases.pay(db, b, purchases.find_supplier(db, b, "Far"), 50000, at=NOW)
    [p] = reports.payables(db, b, DAY)
    assert p.total == 186000 and p.oldest == date(2026, 10, 1)
    assert p.buckets == {"0-30": 118000, "31-60": 0, "61-90": 68000, "90+": 0}


def test_web_reports(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    b.gstin = KA
    db.commit()
    web.post("/app/books/enable", data={"csrf": page_csrf(web, "/app/books")})
    assert "Profit and loss" in web.get("/app/books").text
    page = web.get("/app/books/pnl").text
    assert "Net profit" in page
    page = web.get("/app/books/balance-sheet").text
    assert "the books balance" in page
    assert "Opening balance" in web.get("/app/books/cashbook?acc=bank&start=bad").text
    assert web.get("/app/suppliers").status_code == 200
    c = credit.create_contact(db, b, "Ramesh")
    db.commit()
    assert "Make a bill instead" in web.get(f"/app/customers/{c.id}").text
