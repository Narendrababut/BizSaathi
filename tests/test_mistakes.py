"""Fixing mistakes (founder: "delete the mistake so sales and stock reverse", "change the date to enter missed old
bills", "reset stock to what is really there"):
- Delete a sales bill / purchase: a confirm page lists what it takes back, a reason is kept; the reversal is dated
  the document's own day, so that month's sales, GST report, P&L and stock history show neither.
- Bill date: missed bills back to the start of last financial year; GST month, books and stock follow the date;
  a saved bill's date can be changed within its financial year.
- Stock count: counted qty -> stock set to it (count moves), undo, sheet upload, valued at average cost.
"""

from datetime import date
from decimal import Decimal

from conftest import NOW
from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import KA, TN, _shop
from test_web import biz, csrf_of, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.dates import to_ist
from app.engines import bills, books, credit, gst_reports, purchases, reports, returns, stock, stockcount
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseIn
from app.models import AuditLog, Bill, Item, PurchaseBill, StockCount, StockMove, Voucher

OCT = bills.bill_time(date(2026, 10, 15), NOW)  # an earlier month (NOW = 10 Dec 2026)


def _item(db, b, name="Drill", opening="10", cost=200000, category=None):
    it = Item(business_id=b.id, name=name, hsn="8467", unit="pcs", gst_bp=1800, price_paise=250000,
              purchase_paise=cost, opening_stock=opening, category=category)
    db.add(it)
    db.flush()
    return it


def _qty(db, b, name="Drill"):
    return next(r for r in stock.summary(db, b) if r.item.name == name).qty


# ---------------- delete a sales bill ----------------

def test_deleting_an_old_bill_takes_it_back_in_its_own_month(db):
    b = _shop(db, "regular")
    _item(db, b)
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "3", 250000, "8467", "pcs", 1800)], paid=False, at=OCT)
    assert _qty(db, b) == 7 and credit.balance(db, c) == bill.total_paise
    assert gst_reports.report(db, b, "2026-10")["totals"]["bills"]["count"] == 1
    returns.cancel_bill(db, b, bill, at=NOW, reason="made twice")
    assert _qty(db, b) == 10 and credit.balance(db, c) == 0 and books.trial_balance(db, b).balanced
    rev = db.scalar(select(Voucher).where(Voucher.reverses_id.is_not(None)))
    assert rev.on == date(2026, 10, 15)  # reversed on the bill's day, not today
    oct_tot = gst_reports.report(db, b, "2026-10")["totals"]
    assert oct_tot["bills"]["count"] == 0 and oct_tot["cancelled"] == 1
    for start, end in ((date(2026, 10, 1), date(2026, 10, 31)), (date(2026, 12, 1), date(2026, 12, 31))):
        assert reports.pnl(db, b, start, end).sales == [] or all(
            not getattr(x, "amount", 0) for x in reports.pnl(db, b, start, end).sales)
    back = db.scalars(select(StockMove).where(StockMove.cancels_id.is_not(None))).all()
    assert back and all(m.on == date(2026, 10, 15) for m in back)
    assert bill.cancel_reason == "made twice"


def test_web_delete_bill_confirm_page_reason_and_audit(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    b = biz(db)
    _item(db, b, "Cable", opening="20")
    db.commit()
    r = web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                         "item0": "Cable", "qty0": "5", "rate0": "100", "gst0": "18",
                                         "pay": "upi", "paid_amount": "100"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    page = web.get(f"/app/bills/{bill.id}").text
    assert f"/app/bills/{bill.id}/delete" in page and "Delete this bill (made by mistake)" in page
    conf = web.get(f"/app/bills/{bill.id}/delete").text
    assert "Delete bill INV/26-27/0001?" in conf
    assert "Cable: 5 pcs go back into stock" in conf and "taken off what Ravi owes you" in conf
    assert "already received stays in Ravi" in conf
    assert "shows as cancelled in GSTR-1" in conf and 'name="reason"' in conf and "required" in conf
    r = web.post(f"/app/bills/{bill.id}/cancel", data={"csrf": csrf_of(conf), "reason": "wrong customer"})
    assert "deleted: sale, stock and accounts are taken back" in r.text and "wrong customer" in r.text
    db.expire_all()
    assert _qty(db, b, "Cable") == 20
    a = db.scalar(select(AuditLog).where(AuditLog.action == "bill_cancelled"))
    assert "INV/26-27/0001 Ravi" in a.detail and "wrong customer" in a.detail and a.actor == "owner"
    again = web.get(f"/app/bills/{bill.id}/delete").text
    assert "already cancelled" in again and 'name="reason"' not in again
    assert "Delete this bill (made by mistake)" not in web.get(f"/app/bills/{bill.id}").text


# ---------------- delete a purchase ----------------

def test_web_delete_purchase_dated_on_its_day(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    b = biz(db)
    if not books.is_on(b):
        books.enable(db, b, at=NOW)
    _item(db, b, opening="0")
    pb = purchases.record(db, b, PurchaseIn("purchase", "TN Supplier", "P7", date(2026, 11, 20),
                                            [LineIn("Drill", "4", 200000, "8467", "pcs", 1800)],
                                            supplier_gstin=TN), at=NOW)
    db.commit()
    assert _qty(db, b) == 4
    conf = web.get(f"/app/purchases/{pb.id}/delete").text
    assert "Delete purchase entry P7?" in conf and "Drill: 4 pcs come out of stock" in conf
    assert "input GST leaves Nov 2026" in conf and "same bill number again" in conf
    r = web.post(f"/app/purchases/{pb.id}/cancel", data={"csrf": csrf_of(conf), "reason": "typed twice"})
    assert "Purchase deleted" in r.text and "typed twice" in r.text
    db.expire_all()
    pb = db.get(PurchaseBill, pb.id)
    assert pb.cancel_reason == "typed twice" and _qty(db, b) == 0
    rev = db.scalar(select(Voucher).where(Voucher.reverses_id == pb.voucher_id))
    assert rev.on == date(2026, 11, 20)
    assert gst_reports.report(db, b, "2026-11")["totals"]["purchases"]["count"] == 0


# ---------------- bill date ----------------

def test_missed_bill_from_last_year_counts_in_its_month(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    b = biz(db)
    _item(db, b, "Cable", opening="20")
    db.commit()
    form = web.get("/app/bills/new").text
    assert 'min="2025-04-01"' in form and "Missed an old bill?" in form
    assert form.index('name="bill_date"') < form.index('name="contact_id"')  # date is on top, not folded away
    r = web.post("/app/bills/new", data={"csrf": csrf_of(form), "new_name": "Ravi", "item0": "Cable", "qty0": "2",
                                         "rate0": "100", "gst0": "18", "bill_date": "2025-06-12"})
    assert "dated Jun 2025" in r.text and "GSTR-1" in r.text
    db.expire_all()
    bill = db.scalar(select(Bill))
    assert to_ist(bill.created_at).date() == date(2025, 6, 12) and bill.invoice_no == "INV/25-26/0001"
    assert db.scalar(select(Voucher).where(Voucher.bill_id == bill.id)).on == date(2025, 6, 12)
    assert {m.on for m in db.scalars(select(StockMove))} == {date(2025, 6, 12)}
    assert gst_reports.report(db, b, "2025-06")["totals"]["bills"]["count"] == 1
    assert gst_reports.report(db, b, "2026-12")["totals"]["bills"]["count"] == 0


def test_edit_moves_a_bill_to_its_real_date(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    b = biz(db)
    _item(db, b, "Cable", opening="20")
    db.commit()
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                     "item0": "Cable", "qty0": "2", "rate0": "100", "gst0": "18"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    form = web.get(f"/app/bills/{bill.id}/edit").text
    assert 'name="bill_date"' in form and 'value="2026-12-10"' in form
    data = {"csrf": csrf_of(form), "item0": "Cable", "qty0": "2", "rate0": "100", "gst0": "18"}
    r = web.post(f"/app/bills/{bill.id}/edit", data=data | {"bill_date": "2026-03-31"})
    assert "only move to a date in its own financial year" in r.text
    r = web.post(f"/app/bills/{bill.id}/edit", data=data | {"bill_date": "2026-11-03"})
    assert "dated Nov 2026" in r.text
    db.expire_all()
    bill = db.get(Bill, bill.id)
    assert to_ist(bill.created_at).date() == date(2026, 11, 3) and bill.invoice_no == "INV/26-27/0001"
    assert gst_reports.report(db, b, "2026-11")["totals"]["bills"]["count"] == 1
    assert gst_reports.report(db, b, "2026-12")["totals"]["bills"]["count"] == 0
    live = [v for v in db.scalars(select(Voucher).where(Voucher.bill_id == bill.id))
            if v.reverses_id is None and not books.is_cancelled(db, v)]
    assert [v.on for v in live] == [date(2026, 11, 3)] and books.trial_balance(db, b).balanced
    assert _qty(db, b, "Cable") == 18
    assert "date 10 Dec 2026 -> 03 Nov 2026" in db.scalar(
        select(AuditLog).where(AuditLog.action == "bill_edited")).detail


# ---------------- stock count ----------------

def test_count_sets_stock_and_undo_puts_it_back(db):
    b = _shop(db, "regular")
    drill, saw = _item(db, b), _item(db, b, "Saw", opening="5", cost=50000)
    c = credit.create_contact(db, b, "Ramesh")
    bills.create_invoice(db, b, c, [LineIn("Drill", "3", 250000, "8467", "pcs", 1800)], paid=True, at=NOW)
    before = stock.closing_value(db, b)
    sc = stockcount.record(db, b, {drill.id: Decimal(5), saw.id: Decimal(5)}, at=NOW, note="year end")
    assert _qty(db, b) == 5 and _qty(db, b, "Saw") == 5  # 7 in the app, 5 counted; saw unchanged
    assert [m.qty for m in db.scalars(select(StockMove).where(StockMove.count_id == sc.id))] == ["-2"]
    assert stock.closing_value(db, b) == before - 2 * 200000  # shortage valued at average cost
    assert sc.lines[0]["was"] == "7" and sc.lines[0]["counted"] == "5"
    assert stockcount.record(db, b, {drill.id: Decimal(5)}, at=NOW) is None  # nothing differs
    stockcount.cancel(db, b, sc, at=NOW)
    assert _qty(db, b) == 7 and sc.cancelled_at is not None


def test_count_more_than_in_app_and_batches(db):
    b = _shop(db, "regular")
    drill = _item(db, b, opening="0")
    c = credit.create_contact(db, b, "Ramesh")
    purchases.record(db, b, PurchaseIn("purchase", "TN Supplier", "P1", date(2026, 12, 1),
                                       [LineIn("Drill", "4", 200000, "8467", "pcs", 1800)], supplier_gstin=TN), at=NOW)
    bills.create_invoice(db, b, c, [LineIn("Drill", "6", 250000, "8467", "pcs", 1800)], paid=True, at=NOW)
    assert _qty(db, b) == -2  # sold more than the app knew
    stockcount.record(db, b, {drill.id: Decimal(3)}, at=NOW)
    assert _qty(db, b) == 3
    left = stock.left_by_batch(db, b, drill)
    assert all(q >= 0 for q in left.values()) and sum(left.values()) == 3


def test_web_count_check_save_sheet_and_other_shop(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    if not books.is_on(b):
        books.enable(db, b, at=NOW)
    drill = _item(db, b, category="Tools")
    _item(db, b, "Wire 1.5 mm", opening="100", cost=1000, category="Wires")
    db.commit()
    assert "/app/stock/count" in web.get("/app/stock").text
    page = web.get("/app/stock/count").text
    assert f'name="c{drill.id}"' in page and "Wire 1.5 mm" in page and "Tools" in page
    assert "Wire" not in web.get("/app/stock/count?cat=Tools").text.split("counttable")[1].split("</table>")[0]
    r = web.post("/app/stock/count", data={"csrf": csrf_of(page), f"c{drill.id}": "abc"})
    assert "Not a quantity: abc" in r.text
    r = web.post("/app/stock/count", data={"csrf": csrf_of(page)})
    assert "at least one item" in r.text
    check = web.post("/app/stock/count", data={"csrf": csrf_of(page), f"c{drill.id}": "8", "step": "check"}).text
    assert "1 of 1 counted items will change" in check and "-2" in check and 'value="save"' in check
    db.expire_all()
    assert db.scalar(select(StockCount)) is None  # checking saves nothing
    r = web.post("/app/stock/count", data={"csrf": csrf_of(check), f"c{drill.id}": "8", "step": "save",
                                           "note": "shelf A"})
    assert "1 item now matches what you counted" in r.text and "shelf A" in r.text
    db.expire_all()
    assert _qty(db, b) == 8
    sc = db.scalar(select(StockCount))
    assert db.scalar(select(AuditLog).where(AuditLog.action == "stock_count")) is not None
    assert "Stock count" in web.get(f"/app/stock/{drill.id}").text  # item ledger shows the count move
    # big count by sheet: download, fill Counted, upload
    xl = web.get("/app/stock/count.xlsx")
    assert xl.status_code == 200
    wb = load_workbook(__import__("io").BytesIO(xl.content))
    ws = wb.active
    heads = [c.value for c in ws[5]]
    assert heads == ["Item", "Category", "Unit", "In the app", "Counted"]
    for row in ws.iter_rows(min_row=6):
        if row[0].value == "Wire 1.5 mm":
            row[4].value = 90
    out = Workbook()
    o = out.active
    o.append(["Item", "Counted"])
    o.append(["Wire 1.5 mm", 90])
    o.append(["Not an item", 4])
    import io
    buf = io.BytesIO()
    out.save(buf)
    r = web.post("/app/stock/count/upload", data={"csrf": csrf_of(page)},
                 files={"file": ("count.xlsx", buf.getvalue(), "application/octet-stream")})
    assert "Not in the item list, skipped: Not an item" in r.text and "Wire 1.5 mm" in r.text
    r = web.post("/app/stock/count", data={"csrf": csrf_of(r.text), f"c{_wire(db, b).id}": "90", "step": "save"})
    db.expire_all()
    assert _qty(db, b, "Wire 1.5 mm") == 90
    # undo the first count
    view = web.get(f"/app/stock/counts/{sc.id}").text
    assert "Undo this count" in view
    r = web.post(f"/app/stock/counts/{sc.id}/undo", data={"csrf": csrf_of(view)})
    assert "Count undone" in r.text
    db.expire_all()
    assert _qty(db, b) == 10


def _wire(db, b):
    return db.scalar(select(Item).where(Item.business_id == b.id, Item.name == "Wire 1.5 mm"))


def test_count_of_another_shop_is_not_found(db):
    a = _shop(db, "regular")
    other = _shop(db, "regular", wa="919000000099")
    it = _item(db, a)
    sc = stockcount.record(db, a, {it.id: Decimal(1)}, at=NOW)
    try:
        stockcount.get(db, other, sc.id)
    except stockcount.CountError as e:
        assert e.code == "not_found"
    else:
        raise AssertionError("other shop saw the count")
    assert stockcount.changes(db, other, {it.id: Decimal(1)}) == []  # another shop's item ids are ignored
