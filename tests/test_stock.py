"""Stock moves only with documents (bills, credit notes, purchases, supplier credit notes, cancels), valued at
weighted average cost; low-stock warnings; opening cash/bank/stock and supplier dues as opening vouchers."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import TN, _shop
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, books, credit, purchases, returns, stock
from app.engines.books import BooksError
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseError, PurchaseIn
from app.models import Item


def _item(db, b, name="Drill", opening="10", cost=200000, reorder=None):
    it = Item(business_id=b.id, name=name, hsn="8467", unit="pcs", gst_bp=1800, price_paise=250000,
              purchase_paise=cost, opening_stock=opening, reorder_level=reorder)
    db.add(it)
    db.flush()
    return it


def _row(db, b, name="Drill"):
    return next(r for r in stock.summary(db, b) if r.item.name == name)


def test_sales_purchases_returns_and_average_cost(db):
    b = _shop(db, "regular")
    _item(db, b)
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("drill", "3", 250000, "8467", "pcs", 1800),
                                           LineIn("Fitting charges", "1", 30000, "9987", "", 1800)], paid=False, at=NOW)
    assert _row(db, b).qty == 7  # names match case-insensitively; the service line moves nothing
    purchases.record(db, b, PurchaseIn("purchase", "TN Supplier", "P1", date(2026, 12, 9),
                                       [LineIn("Drill", "10", 230000, "8467", "pcs", 1800)], supplier_gstin=TN), at=NOW)
    r = _row(db, b)
    assert r.qty == 17 and r.avg_paise == (10 * 200000 + 10 * 230000) // 20  # opening + bought, ITC taken
    returns.credit_note(db, b, bill, [Decimal(1), Decimal(0)], at=NOW)
    assert _row(db, b).qty == 18
    assert _row(db, b).value_paise == 18 * r.avg_paise


def test_cancels_put_stock_back(db):
    b = _shop(db, "regular")
    _item(db, b)
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "4", 250000, "8467", "pcs", 1800)], paid=False, at=NOW)
    returns.cancel_bill(db, b, bill, at=NOW)
    assert _row(db, b).qty == 10
    bill2 = bills.create_invoice(db, b, c, [LineIn("Drill", "2", 250000, "8467", "pcs", 1800)], paid=False, at=NOW)
    assert credit.undo_last(db, b, NOW + timedelta(minutes=1)).bill_id == bill2.id
    assert _row(db, b).qty == 10
    pb = purchases.record(db, b, PurchaseIn("purchase", "X", "P9", date(2026, 12, 9),
                                            [LineIn("Drill", "5", 230000, "8467", "pcs", 1800)]), at=NOW)
    assert _row(db, b).qty == 15
    purchases.cancel(db, b, pb, at=NOW)
    r = _row(db, b)
    assert r.qty == 10 and r.avg_paise == 200000


def test_cost_includes_gst_without_input_credit_and_low_stock(db):
    b = _shop(db, "unregistered", gstin=None)
    _item(db, b, opening="0", cost=0, reorder="2")
    purchases.record(db, b, PurchaseIn("purchase", "Big Dist", "A1", date(2026, 12, 9),
                                       [LineIn("Drill", "2", 100000, "8467", "pcs", 1800)], supplier_gstin=TN), at=NOW)
    r = _row(db, b)
    assert r.avg_paise == 118000 and r.low  # 2 on hand, warn at 2
    purchases.record(db, b, PurchaseIn("return", "Big Dist", "CN1", date(2026, 12, 9),
                                       [LineIn("Drill", "1", 100000, "8467", "pcs", 1800)], supplier_gstin=TN), at=NOW)
    assert _row(db, b).qty == 1


def test_opening_balances(db):
    b = _shop(db, "regular")
    _item(db, b)  # 10 x 2,000 = 20,000
    assert stock.opening_value(db, b) == 2000000
    books.post_opening(db, b, cash=500000, bank=-100000, stock_value=2000000, at=NOW)
    assert books.balance(db, books.system(db, b, "stock")) == 2000000
    assert books.balance(db, books.system(db, b, "bank")) == -100000
    with pytest.raises(BooksError):
        books.post_opening(db, b, cash=1, at=NOW)
    purchases.opening_due(db, b, "Old Supplier", "", 750000, at=NOW)
    s = purchases.find_supplier(db, b, "Old Supplier")
    assert purchases.owed(db, s) == 750000
    with pytest.raises(PurchaseError):
        purchases.opening_due(db, b, "Old Supplier", "", 1, at=NOW)
    assert books.trial_balance(db, b).balanced


def test_web_stock_items_and_opening(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Bulb", "gst_rate": "12",
                                 "price": "50", "purchase": "30", "opening": "5", "reorder": "6"})
    db.expire_all()
    assert db.scalar(select(Item)).reorder_level == "6"
    page = web.get("/app/stock").text
    assert "Bulb" in page and "1 items low on stock" in page and "₹150" in page
    assert "low on stock" in web.get("/app").text
    web.post("/app/books/enable", data={"csrf": page_csrf(web, "/app/books")})
    page = web.get("/app/books/opening").text
    assert "Opening stock from your item list: ₹150" in page
    web.post("/app/books/opening", data={"csrf": page_csrf(web, "/app/books/opening"), "cash": "2,000",
                                         "stock": "1", "s_name0": "Havells Dealer", "s_amt0": "900"})
    db.expire_all()
    b = biz(db)
    assert books.balance(db, books.system(db, b, "cash")) == 200000
    assert books.balance(db, books.system(db, b, "stock")) == 15000
    page = web.get("/app/books/opening").text
    assert 'name="cash"' not in page
    r = web.post("/app/books/opening", data={"csrf": page_csrf(web, "/app/books/opening"),
                                             "s_name0": "Havells Dealer", "s_amt0": "1"})
    assert "already in the books" in r.text
    item = db.scalar(select(Item))
    assert "Bulb" in web.get(f"/app/stock/{item.id}").text
