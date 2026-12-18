"""Year-end closing, stock adjustments and price changes (founder: "year end closing, stock adjustment, price
adjustment"):
- Year-end: summary of the financial year, closing balances and stock carry into the next year, the closed year is
  locked (bills, purchases, vouchers, deletes, stock undo), years close in order and only after 31 March, reopen.
- Stock adjustment: damaged / expired / lost / free / own use / found, valued at average cost, never more than in
  stock, undo, history, year-end "written off".
- Price changes: many items at once by % / Rs / margin on cost, rounding on the price the customer pays, MRP guard,
  per-kg and batch prices follow, undo leaves later edits alone.
"""

from datetime import date, datetime
from decimal import Decimal

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import KA, _shop
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import (
    bills,
    books,
    credit,
    purchases,
    reports,
    repricing,
    returns,
    stock,
    stockadjust,
    stockcount,
    yearend,
)
from app.engines.books import BooksError
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseError, PurchaseIn
from app.engines.repricing import PriceError, Rule, Which
from app.engines.stockcount import CountError
from app.models import AuditLog, Item, PriceChange, StockBatch, StockCount, StockMove

MAR = bills.bill_time(date(2026, 3, 10), NOW)  # last financial year (NOW = 10 Dec 2026)


def _item(db, b, name="Drill", opening="10", cost=200000, price=250000, category=None, brand=None, mrp=None):
    it = Item(business_id=b.id, name=name, hsn="8467", unit="pcs", gst_bp=1800, price_paise=price,
              purchase_paise=cost, opening_stock=opening, category=category, brand=brand, mrp_paise=mrp)
    db.add(it)
    db.flush()
    return it


def _qty(db, b, name="Drill"):
    return next(r for r in stock.summary(db, b) if r.item.name == name).qty


def _last_year(db):
    """A GST shop with a sale and a purchase in 2025-26."""
    b = _shop(db, "regular")
    _item(db, b)
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "4", 250000, "8467", "pcs", 1800)], paid=False, at=MAR)
    purchases.record(db, b, PurchaseIn("purchase", "KA Supplier", "P1", date(2026, 2, 5),
                                       [LineIn("Drill", "2", 190000, "8467", "pcs", 1800)], supplier_gstin=KA),
                     at=NOW)
    return b, c, bill


# ---------------- year-end ----------------

def test_year_summary_and_carry_forward(db):
    b, c, bill = _last_year(db)
    s = yearend.summary(db, b, "2025-26")
    assert s.sales == 4 * 250000 and s.purchases == 2 * 190000
    assert s.gst_collected == bill.cgst_paise + bill.sgst_paise + bill.igst_paise > 0
    assert s.customers_owe == bill.total_paise and s.closing_stock == stock.closing_value(db, b, date(2026, 3, 31))
    assert s.balanced
    p_next = reports.pnl(db, b, date(2026, 4, 1), date(2027, 3, 31))
    assert p_next.opening_stock == s.closing_stock  # closing stock carries in as next year's opening
    assert yearend.to_close(db, b) == "2025-26"
    assert yearend.years(db, b, date(2026, 12, 10)) == ["2026-27", "2025-26"]


def test_close_locks_the_year(db):
    b, c, bill = _last_year(db)
    with pytest.raises(yearend.YearError) as e:
        yearend.close(db, b, "2026-27", at=NOW)
    assert e.value.code == "not_over"
    yc = yearend.close(db, b, "2025-26", at=NOW)
    assert b.books_closed_upto == date(2026, 3, 31) and yc.summary["sales"] == 1000000
    with pytest.raises(yearend.YearError):
        yearend.close(db, b, "2025-26", at=NOW)
    # nothing new, changed or deleted in the closed year
    assert bills.date_problem(date(2026, 3, 20), NOW, b) == "year_closed_date"
    assert bills.date_problem(date(2026, 4, 2), NOW, b) is None
    assert bills.earliest_bill_date(NOW, b) == date(2026, 4, 1)
    with pytest.raises(returns.ReturnError) as e:
        returns.cancel_bill(db, b, bill, at=NOW)
    assert e.value.code == "year_closed"
    with pytest.raises(returns.ReturnError):
        returns.edit_bill(db, b, bill, [LineIn("Drill", "1", 250000, "8467", "pcs", 1800)], at=NOW)
    with pytest.raises(PurchaseError) as e:
        purchases.record(db, b, PurchaseIn("purchase", "KA Supplier", "P2", date(2026, 3, 1),
                                           [LineIn("Drill", "1", 190000, "8467", "pcs", 1800)]), at=NOW)
    assert e.value.code == "year_closed"
    with pytest.raises(BooksError) as e:
        books.post(db, b, "journal", [(books.system(db, b, "cash"), 100), (books.system(db, b, "capital"), -100)],
                   NOW, on=date(2026, 1, 5))
    assert e.value.code == "year_closed"
    # this year goes on as usual; a return of last year's bill is made today
    bills.create_invoice(db, b, c, [LineIn("Drill", "1", 250000, "8467", "pcs", 1800)], paid=True, at=NOW)
    cn = returns.credit_note(db, b, bill, [Decimal(1)], at=NOW)
    assert cn.total_paise > 0
    bs = reports.balance_sheet(db, b, date(2026, 12, 10))
    assert bs.closed_upto == date(2026, 3, 31) and bs.earlier_profit == reports.profit_upto(db, b, date(2026, 3, 31))
    assert bs.balanced


def test_reopen_and_close_in_order(db):
    b, c, bill = _last_year(db)
    yearend.close(db, b, "2025-26", at=NOW)
    yc = yearend.reopen(db, b, "2025-26", at=NOW)
    assert yc.reopened_at is not None and b.books_closed_upto is None
    returns.cancel_bill(db, b, bill, at=NOW)  # open again: the mistake can be put right
    yearend.close(db, b, "2025-26", at=NOW)
    later = datetime(2027, 4, 2, 6, 0, tzinfo=NOW.tzinfo)
    with pytest.raises(yearend.YearError) as e:
        yearend.reopen(db, b, "2024-25", at=later)
    assert e.value.code == "not_last"
    yearend.close(db, b, "2026-27", at=later)
    assert b.books_closed_upto == date(2027, 3, 31)
    yearend.reopen(db, b, "2026-27", at=later)
    assert b.books_closed_upto == date(2026, 3, 31)  # the earlier closed year stays closed


def test_web_year_end_page_close_and_reopen(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    if not books.is_on(b):
        books.enable(db, b, at=NOW)
    _item(db, b, "Cable", opening="20")
    c = credit.create_contact(db, b, "Ravi")
    bills.create_invoice(db, b, c, [LineIn("Cable", "5", 10000, "", "pcs", 0)], paid=True, at=MAR)
    db.commit()
    page = web.get("/app/books/year-end").text
    assert "📅 2025-26" in page and "Close year 2025-26" in page and "opening balances of 2026-27" in page
    assert "/app/books/year-end" in web.get("/app/books").text
    x = web.get("/app/books/year-end.xlsx?fy=2025-26")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    r = web.post("/app/books/year-end/close", data={"csrf": page_csrf(web, "/app/books/year-end"), "fy": "2025-26"})
    assert "is closed" in r.text
    db.expire_all()
    assert biz(db).books_closed_upto == date(2026, 3, 31)
    assert db.scalar(select(AuditLog).where(AuditLog.action == "year_closed")) is not None
    page = web.get("/app/books/year-end?fy=2025-26").text
    assert "Reopen 2025-26" in page
    r = web.post("/app/books/year-end/reopen", data={"csrf": page_csrf(web, "/app/books/year-end?fy=2025-26"),
                                                     "fy": "2025-26", "reason": ""})
    assert "why you are reopening" in r.text
    r = web.post("/app/books/year-end/reopen", data={"csrf": page_csrf(web, "/app/books/year-end?fy=2025-26"),
                                                     "fy": "2025-26", "reason": "missed purchase"})
    db.expire_all()
    assert biz(db).books_closed_upto is None


# ---------------- stock adjustment ----------------

def test_adjust_damaged_and_found(db):
    b = _shop(db, "regular")
    it = _item(db, b)
    sc = stockadjust.record(db, b, "damaged", {it.id: Decimal(3)}, at=NOW, note="fell")
    assert sc.kind == "adjust" and sc.reason == "damaged" and _qty(db, b) == 7
    assert sc.lines[0]["qty"] == "-3" and sc.lines[0]["value"] == -3 * 200000 and stockadjust.value_of(sc) == -600000
    assert stock.closing_value(db, b) == 7 * 200000
    with pytest.raises(CountError) as e:
        stockadjust.record(db, b, "lost", {it.id: Decimal(8)}, at=NOW)
    assert e.value.code == "adj_more"
    stockadjust.record(db, b, "found", {it.id: Decimal(2)}, at=NOW)
    assert _qty(db, b) == 9
    assert {m.kind for m in db.scalars(select(StockMove))} == {"adjust"}
    stockcount.cancel(db, b, sc, NOW)
    assert _qty(db, b) == 12
    assert stockcount.recent(db, b) == []  # adjustments are not counts
    assert len(stockcount.recent(db, b, kind="adjust")) == 2
    with pytest.raises(CountError) as e:
        stockadjust.record(db, b, "nonsense", {it.id: Decimal(1)}, at=NOW)
    assert e.value.code == "adj_reason"


def test_adjust_dates_and_year_end(db):
    b, c, bill = _last_year(db)
    it = db.scalar(select(Item).where(Item.name == "Drill"))
    with pytest.raises(CountError) as e:
        stockadjust.record(db, b, "expired", {it.id: Decimal(1)}, at=NOW, on=date(2026, 12, 20))
    assert e.value.code == "adj_date"
    sc = stockadjust.record(db, b, "expired", {it.id: Decimal(1)}, at=NOW, on=date(2026, 3, 31))
    s = yearend.summary(db, b, "2025-26")
    assert s.written_off == -sc.lines[0]["value"] > 0
    yearend.close(db, b, "2025-26", at=NOW)
    with pytest.raises(CountError) as e:
        stockcount.cancel(db, b, sc, NOW)
    assert e.value.code == "year_closed"
    with pytest.raises(CountError):
        stockadjust.record(db, b, "expired", {it.id: Decimal(1)}, at=NOW, on=date(2026, 3, 31))


def test_web_stock_adjust_flow(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    it = _item(db, b, "Paint 1L", opening="12")
    db.commit()
    page = web.get("/app/stock/adjust").text
    assert "Add / remove" in page and f'name="c{it.id}"' in page and "Expired" in page
    assert "/app/stock/count" in web.get("/app/stock").text  # one menu: count + adjust
    tok = page_csrf(web, "/app/stock/adjust")
    r = web.post("/app/stock/adjust", data={"csrf": tok, "reason": "expired", "on": "", f"c{it.id}": "2",
                                            "step": "check"})
    assert "Check the adjustment" in r.text and "comes off" in r.text
    r = web.post("/app/stock/adjust", data={"csrf": tok, "reason": "expired", "on": "2026-12-10",
                                            f"c{it.id}": "2", "step": "save", "note": "old batch"})
    assert "Adjustment saved" in r.text
    db.expire_all()
    sc = db.scalar(select(StockCount).where(StockCount.kind == "adjust"))
    assert _qty(db, b, "Paint 1L") == 10 and sc.note == "old batch"
    assert "Stock adjustment" in web.get(f"/app/stock/{it.id}").text
    assert web.get(f"/app/stock/counts/{sc.id}", follow_redirects=False).headers["location"].endswith(
        f"/app/stock/adjust/{sc.id}")
    r = web.post("/app/stock/adjust", data={"csrf": tok, "reason": "lost", f"c{it.id}": "50", "step": "check"})
    assert "More than is in stock" in r.text
    r = web.post(f"/app/stock/adjust/{sc.id}/undo", data={"csrf": tok})
    assert "Adjustment undone" in r.text
    db.expire_all()
    assert _qty(db, b, "Paint 1L") == 12


# ---------------- price changes ----------------

def test_price_up_percent_rounded_on_gst_price(db):
    b = _shop(db, "regular")
    fan = _item(db, b, "Fan 48in", price=200000, category="Fans")  # Rs 2,000 before GST = Rs 2,360 with GST
    _item(db, b, "Wire 1mm", price=100000, category="Wires")
    ch = repricing.preview(db, b, Which(category="Fans"), Rule("sale", "up_pct", Decimal(5), 1000))
    assert [c.item.name for c in ch] == ["Fan 48in"]
    c = ch[0]
    assert c.old_shown == 236000 and c.new_shown == 248000  # 2,478 -> nearest Rs 10
    assert c.new == repricing.stored(b, fan, 248000) and abs(repricing.shown(b, fan, c.new) - 248000) <= 1
    pc = repricing.record(db, b, Which(category="Fans"), Rule("sale", "up_pct", Decimal(5), 1000), {fan.id}, at=NOW)
    assert fan.price_paise == c.new and pc.lines[0]["old"] == 200000
    fan.price_paise = 222200  # changed again by hand
    wire = db.scalar(select(Item).where(Item.name == "Wire 1mm"))
    pc2 = repricing.record(db, b, Which(category="Wires"), Rule("sale", "down_amt", Decimal(10)), None, at=NOW)
    assert wire.price_paise == repricing.stored(b, wire, repricing.shown(b, wire, 100000) - 1000)
    back, left = repricing.undo(db, b, pc, NOW)
    assert (back, left) == (0, 1) and fan.price_paise == 222200
    repricing.undo(db, b, pc2, NOW)
    assert wire.price_paise == 100000 and fan.price_paise == 222200
    with pytest.raises(PriceError):
        repricing.undo(db, b, pc2, NOW)


def test_price_margin_mrp_guard_alt_and_batches(db):
    b = _shop(db, "unregistered", gstin=None)
    gas = _item(db, b, "R32 gas 10kg", price=500000, cost=400000, mrp=520000)
    gas.alt_unit, gas.alt_per, gas.alt_price_paise = "kg", "10", 55000
    plain = _item(db, b, "Plain", price=10000, cost=0)
    plain.purchase_paise = None
    batch = StockBatch(business_id=b.id, item_id=gas.id, cost_paise=420000, sell_paise=510000,
                       first_on=date(2026, 12, 1))
    db.add(batch)
    db.flush()
    db.add(StockMove(business_id=b.id, item_id=gas.id, kind="purchase", qty="3", value_paise=1260000,
                     batch_id=batch.id, on=date(2026, 12, 1)))
    db.flush()
    ch = {c.item.name: c for c in repricing.preview(db, b, Which(), Rule("sale", "margin", Decimal(25), 100))}
    assert "R32 gas 10kg" not in ch  # 4,000 + 25% = 5,000: no change, not listed
    ch = {c.item.name: c for c in repricing.preview(db, b, Which(), Rule("sale", "margin", Decimal(40), 100))}
    g = ch["R32 gas 10kg"]
    assert g.new == 560000 and g.above_mrp and g.new_alt == 56000
    assert g.batches and g.batches[0][2] == 588000  # the batch's own cost 4,200 + 40%
    assert ch["Plain"].problem == "no_cost"
    assert repricing.record(db, b, Which(), Rule("sale", "margin", Decimal(40), 100), None, at=NOW) is None
    pc = repricing.record(db, b, Which(), Rule("sale", "margin", Decimal(40), 100), {gas.id}, at=NOW)
    assert gas.price_paise == 560000 and gas.alt_price_paise == 56000 and batch.sell_paise == 588000
    repricing.undo(db, b, pc, NOW)
    assert gas.price_paise == 500000 and gas.alt_price_paise == 55000 and batch.sell_paise == 510000
    m = repricing.preview(db, b, Which(), Rule("mrp", "up_amt", Decimal(20)))
    assert [(c.item.name, c.new) for c in m] == [("R32 gas 10kg", 522000)]
    for bad in (Rule("mrp", "margin", Decimal(10)), Rule("sale", "down_pct", Decimal(100)),
                Rule("sale", "up_pct", Decimal(0)), Rule("sale", "up_pct", Decimal(5), 300)):
        with pytest.raises(PriceError):
            repricing.preview(db, b, Which(), bad)


def test_web_price_change_flow(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    a = _item(db, b, "Switch 6A", price=5000, category="Switches", brand="Anchor")
    _item(db, b, "Fan", price=200000, category="Fans")
    db.commit()
    page = web.get("/app/prices").text
    assert "Change prices" in page and "Switches" in page and "Anchor" in page
    assert "/app/prices" in web.get("/app/items").text and "/app/prices" in web.get("/app/more").text
    tok = page_csrf(web, "/app/prices")
    form = {"csrf": tok, "cat": "Switches", "brand": "", "supplier": "", "q": "", "field": "sale", "how": "up_pct",
            "value": "10", "rounding": "100"}
    r = web.post("/app/prices", data=form | {"step": "check"})
    assert "Check the new prices" in r.text and f'name="on{a.id}"' in r.text and "Fan" not in r.text.split("Check")[1]
    r = web.post("/app/prices", data=form | {"step": "save", f"on{a.id}": "1", "note": "Anchor rate list Dec"})
    assert "New prices saved for 1 items" in r.text
    db.expire_all()
    pc = db.scalar(select(PriceChange))
    assert db.get(Item, a.id).price_paise == pc.lines[0]["new"] != 5000 and pc.note == "Anchor rate list Dec"
    r = web.post("/app/prices", data=form | {"value": "abc", "step": "check"})
    assert "as a number" in r.text
    r = web.post(f"/app/prices/{pc.id}/undo", data={"csrf": tok})
    assert "Old prices back on 1 items" in r.text
    db.expire_all()
    assert db.get(Item, a.id).price_paise == 5000
