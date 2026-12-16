"""Several months of a shop through the web app with synthetic data (2026-12-16 business-flow pass): import of
customers, suppliers and items, purchases and sales moving stock (gas per kg, cylinders per piece), returns both
ways, a cancelled bill, monthly GST figures matched against the invoices, a non-GST shop, every report downloaded.
Flaws this pass found are tested by name below."""

import csv
import io
import re
from datetime import UTC, date, datetime
from decimal import Decimal

from openpyxl import load_workbook
from sqlalchemy import select
from test_flow import OWNER
from test_web import STAFF, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import books, gst, gst_reports, importer, purchases, reports, stock
from app.main import app
from app.models import Bill, Business, Contact, CreditNote, Item, PurchaseBill, Supplier
from app.web.deps import get_now


def _gstin(first12: str) -> str:
    s = first12 + "1Z"
    return s + gst.gstin_checksum(s)


SHOP = _gstin("33ABCDE1234F")
KA_BUYER = _gstin("29AAACK1234M")  # Karnataka: IGST
TN_BUYER = _gstin("33AAACT5678N")
TN_SUP = _gstin("33AAPFS0939F")
MH_SUP = _gstin("27AAPFM1111K")
GAS, CYL, PIPE, RICE, ROD = ("Refrigrnt R32 40Kg", "Empty Cylinder 61kg MS R22", "Copper Pipe 1/4 inch",
                             "Rice Bag 25kg", "Brazing Rod 1kg")


def _on(y, m, d):
    """Move the app's clock (bills can only be dated in this month or the last)."""
    t = datetime(y, m, d, 5, 30, tzinfo=UTC)  # 11 am IST
    app.dependency_overrides[get_now] = lambda: t
    return t


def _shop(db, web, fake_wa, scheme="regular", start=date(2026, 9, 1)):
    db.expire_all()
    b = db.scalar(select(Business).where(Business.owner_wa_id == OWNER))
    if scheme == "regular":
        b.gstin, b.legal_name = SHOP, "Sri Lakshmi Cooling"
    b.gst_scheme, b.state_code = scheme, "33"
    books.start_for_new_shop(db, b, datetime.combine(start, datetime.min.time(), UTC))
    b.books_from = start  # the shop started on BizSaathi that day
    db.commit()
    _on(start.year, start.month, start.day)
    login(web, fake_wa, OWNER)
    return b


def _biz(db):
    db.expire_all()
    return db.scalar(select(Business).where(Business.owner_wa_id == OWNER))


def _qty(db, b, name):
    db.expire_all()
    return next(r.qty for r in stock.summary(db, b) if r.item.name == name)


def _post(web, path, data, page=None):
    return web.post(path, data={"csrf": page_csrf(web, page or path)} | data)


def _import(web, rows, name="file.csv"):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    r = web.post("/app/import", data={"csrf": page_csrf(web, "/app/import")},
                 files={"file": (name, out.getvalue().encode(), "text/csv")})
    assert r.status_code == 200, r.text
    batch = re.search(r"/app/import/(\d+)/apply", r.text).group(1)
    return r, _post(web, f"/app/import/{batch}/apply", {}, "/app/import")


def _buy(web, lines, s_name, s_gstin, doc_no, doc_date, kind="purchase", **extra):
    data = {"kind": kind, "s_name": s_name, "s_gstin": s_gstin, "doc_no": doc_no, "doc_date": doc_date,
            "price_mode": "excl", "set_prices": "1", "confirm_prices": "1"} | extra
    for i, ln in enumerate(lines):
        data |= {f"{k}{i}": v for k, v in ln.items()}
    r = _post(web, "/app/purchases", data, "/app/purchases/new")
    assert "/app/purchases/" in str(r.url), r.text[:3000]
    return r


def _sell(web, lines, contact_id, pay="credit", **extra):
    data = {"contact_id": str(contact_id), "pay": pay} | extra
    for i, ln in enumerate(lines):
        data |= {f"{k}{i}": v for k, v in ln.items()}
    r = _post(web, "/app/bills/new", data)
    assert "made" in r.text, r.text[:3000]
    return r


CUSTOMERS = [["Party Name", "Mobile", "Company", "GSTIN", "Address", "State", "Opening Balance"],
             ["Kumar Traders", "9845011111", "Kumar Traders Pvt Ltd", KA_BUYER, "Bengaluru", "Karnataka", "12000"],
             ["Tamil Refrigeration", "9840022222", "", TN_BUYER, "Chennai", "Tamil Nadu", "5,500.50"],
             ["Ravi", "9840033333", "", "", "Madurai", "Tamil Nadu", "800 Dr"],
             ["Selvam", "9840044444", "", "", "Madurai", "Tamil Nadu", "300 Cr"]]
ITEMS = [["Item Name", "HSN", "Unit", "GST Rate", "Sale Price", "Purchase Price", "Opening Stock"],
         [GAS, "29034990", "Nos", "18%", "45000", "38000", "4"],
         [CYL, "7311", "Nos", "18", "3500", "2800", "10"],
         [PIPE, "7411", "Mtr", "18", "250", "180", "100 Mtr"],
         [RICE, "1006", "Nos", "0", "1500", "1300", "1,020 Nos"]]


# ---------------- flaws found, one test each ----------------

def test_opening_stock_written_with_its_unit_is_counted():
    """'100 Mtr' in an item list's stock column was kept as text and counted as 0 on hand."""
    d = importer.parse(b"Item Name,HSN,Unit,GST Rate,Opening Stock\nPipe,7411,Mtr,18,100 Mtr\nRice,1006,Nos,0,"
                       b"\"1,020 Nos\"\nBolt,7318,pcs,18,\n", "items.csv")
    assert [(p.name, p.stock) for p in d.items] == [("Pipe", "100"), ("Rice", "1020"), ("Bolt", "")]


def test_imported_opening_stock_goes_into_the_books_once(web, fake_wa, db):
    """Customer dues went into the books on import but opening stock didn't: the first P&L counted the whole
    imported stock as profit (closing stock with no opening stock)."""
    b = _shop(db, web, fake_wa)
    _, r = _import(web, ITEMS)
    value = 4 * 3800000 + 10 * 280000 + 100 * 18000 + 1020 * 130000
    assert "Opening stock of ₹" in r.text
    b = _biz(db)
    acc = books.system(db, b, "stock")
    assert books.balance(db, acc) == value == stock.opening_value(db, b)
    assert books.has_opening(db, b, acc)  # the Opening balances page won't post it a second time
    assert books.trial_balance(db, b).balanced
    p = reports.pnl(db, b, date(2026, 9, 1), date(2026, 9, 30))
    assert p.opening_stock == p.closing_stock == value and p.gross_profit == 0
    assert "not in the books yet" not in web.get("/app/books/pnl").text
    # a second file with more stock of one item posts only the difference; the same file again posts nothing
    _import(web, [ITEMS[0], [PIPE, "7411", "Mtr", "18", "250", "180", "150"]])
    _import(web, [ITEMS[0], [PIPE, "7411", "Mtr", "18", "250", "180", "150"]])
    db.expire_all()
    assert books.balance(db, acc) == value + 50 * 18000 == stock.opening_value(db, b)


TALLY = f"""<ENVELOPE><BODY><IMPORTDATA><REQUESTDATA>
<TALLYMESSAGE><LEDGER NAME="Chennai Gas Agency"><PARENT>Sundry Creditors</PARENT>
  <PARTYGSTIN>{TN_SUP}</PARTYGSTIN><LEDSTATENAME>Tamil Nadu</LEDSTATENAME>
  <ADDRESS.LIST><ADDRESS>Guindy, Chennai</ADDRESS></ADDRESS.LIST><OPENINGBALANCE>25000.00</OPENINGBALANCE>
</LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Ravi Hardware"><PARENT>Sundry Debtors</PARENT>
  <OPENINGBALANCE>-5000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>""".encode()


def test_suppliers_import_from_tally_and_excel(web, fake_wa, db):
    """Suppliers could not be imported at all (only customers and items)."""
    d = importer.parse(TALLY, "Master.xml")
    assert [(p.name, p.balance) for p in d.suppliers] == [("Chennai Gas Agency", 2500000)]
    assert [(p.name, p.balance) for p in d.customers] == [("Ravi Hardware", 500000)]
    sheet = importer.parse(b"Supplier Name,GSTIN,Mobile,Opening Balance\nMumbai Metals," + MH_SUP.encode()
                           + b",9822012345,\"12,000 Cr\"\nLocal Welders,,9840055555,500 Dr\n", "vendors.csv")
    assert not sheet.customers and [(p.name, p.balance) for p in sheet.suppliers] == [
        ("Mumbai Metals", 1200000), ("Local Welders", -50000)]
    mixed = importer.parse(b"Party Name,Party Type,Balance\nKumar,Customer,1000\nAcme Tools,Supplier,4000\n", "p.csv")
    assert [p.name for p in mixed.customers] == ["Kumar"] and [(p.name, p.balance) for p in mixed.suppliers] == [
        ("Acme Tools", 400000)]

    b = _shop(db, web, fake_wa)
    r = web.post("/app/import", data={"csrf": page_csrf(web, "/app/import")},
                 files={"file": ("Master.xml", TALLY, "text/xml")})
    assert "Chennai Gas Agency" in r.text and "1 suppliers" in r.text
    batch = re.search(r"/app/import/(\d+)/apply", r.text).group(1)
    r = _post(web, f"/app/import/{batch}/apply", {}, "/app/import")
    assert "Suppliers: 1 new" in r.text
    _, r = _import(web, [["Supplier Name", "GSTIN", "Mobile", "Opening Balance"],
                         ["Mumbai Metals", MH_SUP, "9822012345", "12,000 Cr"],
                         ["Chennai Gas Agency", TN_SUP, "", "25000"]])  # already there: updated, not owed twice
    assert "/app/suppliers" in str(r.url) and "Suppliers: 1 new, 1 updated" in r.text
    b = _biz(db)
    owed = {s.name: purchases.owed(db, s) for s in db.scalars(select(Supplier).where(Supplier.business_id == b.id))}
    assert owed == {"Chennai Gas Agency": 2500000, "Mumbai Metals": 1200000}
    gas_agency = db.scalar(select(Supplier).where(Supplier.name == "Chennai Gas Agency"))
    assert (gas_agency.gstin, gas_agency.state_code, gas_agency.address) == (TN_SUP, "33", "Guindy, Chennai")
    assert not db.scalar(select(Contact).where(Contact.name == "Chennai Gas Agency"))  # never a customer
    assert books.trial_balance(db, b).balanced
    # a purchase from the imported supplier lands on the same ledger
    _buy(web, [{"item": GAS, "qty": "1", "rate": "38000", "gst": "18"}], "Chennai Gas Agency", TN_SUP, "CGA/1",
         "2026-09-01")
    assert purchases.owed(db, gas_agency) == 2500000 + 4484000


def test_hsn_summary_keeps_kg_and_cylinders_apart():
    """Gas sold per kg and per cylinder (same HSN) were added up as one quantity: 2 cylinders + 12 kg = 14 Nos."""
    b = Business(name="x", state_code="33", gstin=SHOP)
    lines = [{"name": GAS, "hsn": "29034990", "unit": "Nos", "qty": "2", "gst_bp": 1800, "taxable_paise": 9000000,
              "cgst_paise": 810000, "sgst_paise": 810000, "igst_paise": 0},
             {"name": GAS, "hsn": "29034990", "unit": "kg", "qty": "12", "per": "40", "gst_bp": 1800,
              "taxable_paise": 1500000, "cgst_paise": 135000, "sgst_paise": 135000, "igst_paise": 0}]
    bill = Bill(invoice_no="INV/26-27/0001", items=lines, total_paise=12390000, buyer={"name": "a"},
                place_of_supply="33", created_at=datetime(2026, 9, 10, tzinfo=UTC))
    p = gst_reports.Period(b, date(2026, 9, 1), date(2026, 10, 1), bills=[bill])
    rows = sorted((r["unit"], r["qty"], r["taxable_paise"]) for r in gst_reports.gstr1(p)["hsn_b2c"])
    assert rows == [("Nos", 2.0, 9000000), ("kg", 12.0, 1500000)]


def test_b2b_nil_rated_lines_are_in_table_8_not_b2b():
    """A 0 % line on a B2B invoice was a 0 % B2B row and missing from the nil table, while GSTR-3B counted it."""
    b = Business(name="x", state_code="33", gstin=SHOP)
    lines = [{"name": RICE, "hsn": "1006", "unit": "Nos", "qty": "3", "gst_bp": 0, "taxable_paise": 450000,
              "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0},
             {"name": CYL, "hsn": "7311", "unit": "Nos", "qty": "1", "gst_bp": 1800, "taxable_paise": 350000,
              "cgst_paise": 31500, "sgst_paise": 31500, "igst_paise": 0}]
    bill = Bill(invoice_no="INV/26-27/0001", items=lines, total_paise=863000, place_of_supply="33",
                buyer={"name": "T", "gstin": TN_BUYER}, created_at=datetime(2026, 9, 10, tzinfo=UTC))
    p = gst_reports.Period(b, date(2026, 9, 1), date(2026, 10, 1), bills=[bill])
    g1 = gst_reports.gstr1(p)
    assert [(r["gst_bp"], r["taxable_paise"], r["value_paise"]) for r in g1["b2b"]] == [(1800, 350000, 863000)]
    assert g1["nil"] == {"intra_reg": 450000} and gst_reports.gstr3b(p)["nil_rated_paise"] == 450000


def test_gstr3b_set_off_uses_credit_in_the_legal_order():
    out = {"igst_paise": 4185000, "cgst_paise": 171000, "sgst_paise": 171000}
    itc = {"igst_paise": 792000, "cgst_paise": 2178000, "sgst_paise": 2178000}
    cash, left = gst_reports.setoff(out, itc)
    # IGST credit pays IGST; CGST credit pays CGST then IGST; SGST credit pays SGST then the rest of IGST
    assert cash == {"igst_paise": 0, "cgst_paise": 0, "sgst_paise": 0}
    assert left == {"igst_paise": 0, "cgst_paise": 0, "sgst_paise": 621000}
    cash, left = gst_reports.setoff({"igst_paise": 0, "cgst_paise": 500, "sgst_paise": 500},
                                    {"igst_paise": 300, "cgst_paise": 0, "sgst_paise": 1000})
    assert cash == {"igst_paise": 0, "cgst_paise": 200, "sgst_paise": 0}  # SGST credit never pays CGST
    assert left == {"igst_paise": 0, "cgst_paise": 0, "sgst_paise": 500}
    cash, _ = gst_reports.setoff({"igst_paise": 0, "cgst_paise": 100, "sgst_paise": 100},
                                 {"igst_paise": 0, "cgst_paise": -300, "sgst_paise": -300})
    assert cash == {"igst_paise": 0, "cgst_paise": 400, "sgst_paise": 400}  # credit reversed: more to pay


def test_sale_beyond_stock_is_flagged(web, fake_wa, db):
    _shop(db, web, fake_wa)
    _import(web, ITEMS)
    r = _sell(web, [{"item": CYL, "qty": "11"}], "walkin", pay="cash")  # 10 on hand
    assert "Stock is below zero for " + CYL in r.text and 'class="num bad">-1' in r.text


# ---------------- the whole flow ----------------

def test_gst_shop_months_stock_returns_and_gst_match_the_invoices(web, fake_wa, db):
    b = _shop(db, web, fake_wa)
    _import(web, CUSTOMERS)
    _import(web, ITEMS)
    b = _biz(db)
    cid = {c.name: c.id for c in db.scalars(select(Contact).where(Contact.business_id == b.id))}
    opening = {GAS: Decimal(4), CYL: Decimal(10), PIPE: Decimal(100), RICE: Decimal(1020)}
    assert {n: _qty(db, b, n) for n in opening} == opening

    # September: buy (intra CGST+SGST, and inter-state IGST with a new item), then sell
    _on(2026, 9, 5)
    _buy(web, [{"item": GAS, "qty": "6", "rate": "38000", "gst": "18", "hsn": "29034990", "sell": "45000"},
               {"item": CYL, "qty": "5", "rate": "2800", "gst": "18", "hsn": "7311"}],
         "Chennai Gas Agency", TN_SUP, "CGA/101", "2026-09-05")
    _buy(web, [{"item": PIPE, "qty": "200", "rate": "175", "gst": "18", "hsn": "7411", "unit": "Mtr"},
               {"item": ROD, "qty": "10", "rate": "900", "gst": "18", "hsn": "8311", "sell": "1200"}],
         "Mumbai Metals", MH_SUP, "MM-55", "2026-09-04")
    assert (_qty(db, b, GAS), _qty(db, b, CYL), _qty(db, b, PIPE), _qty(db, b, ROD)) == (10, 15, 300, 10)
    _on(2026, 9, 10)
    _sell(web, [{"item": GAS, "qty": "2", "rate": "45000"}, {"item": PIPE, "qty": "30", "rate": "250"}],
          cid["Kumar Traders"])  # B2B inter-state
    _sell(web, [{"item": GAS, "qty": "12", "sunit": "alt", "rate": "1250"}, {"item": CYL, "qty": "1"}],
          cid["Tamil Refrigeration"])  # B2B intra, gas per kg, cylinder per piece at the item price
    _sell(web, [{"item": RICE, "qty": "3"}, {"item": "Labour charges", "qty": "1", "rate": "500", "gst": "18",
                                            "hsn": "9987"}], "walkin", pay="cash")  # B2C, nil-rated + service
    _sell(web, [{"item": GAS, "qty": "3", "rate": "45000"}], "", new_name="Arun Bangalore", pay="upi",
          b_state="29", b_address="Whitefield, Bengaluru")  # B2C large inter-state (B2CL)
    assert _qty(db, b, GAS) == Decimal("4.7")  # 10 - 2 - 12/40 - 3
    assert (_qty(db, b, CYL), _qty(db, b, PIPE), _qty(db, b, RICE)) == (14, 270, 1017)
    assert db.scalar(select(Contact).where(Contact.name == "Arun Bangalore")) is not None  # new customer made

    sept = gst_reports.report(db, _biz(db), "2026-09")
    bills_sept = list(db.scalars(select(Bill).where(Bill.business_id == b.id)))
    assert len(bills_sept) == 4
    t = sept["totals"]
    assert t["bills"]["total_paise"] == sum(x.total_paise for x in bills_sept) == 11505000 + 2183000 + 509000 + 15930000
    assert t["bills"]["taxable_paise"] == sum(x.taxable_paise for x in bills_sept)
    g1, g3 = sept["gstr1"], sept["gstr3b"]
    assert [r["invoice_no"] for r in g1["b2b"]] == ["INV/26-27/0001", "INV/26-27/0002"]
    assert [r["invoice_no"] for r in g1["b2cl"]] == ["INV/26-27/0004"]
    assert g1["b2cs"] == [{"pos": "33", "gst_bp": 1800, "taxable_paise": 50000, "igst_paise": 0, "cgst_paise": 4500,
                           "sgst_paise": 4500}]
    assert g1["nil"] == {"intra_unreg": 450000}
    # every rupee of tax on the invoices is in GSTR-1 once, and GSTR-3B says the same
    sections = g1["b2b"] + g1["b2cl"] + g1["b2cs"]
    for k in ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise"):
        on_bills = sum(ln[k] for x in bills_sept for ln in x.items if ln.get("gst_bp"))
        assert sum(r[k] for r in sections) == on_bills == g3["outward"][k]
    assert g3["outward"] == {"taxable_paise": 25150000, "igst_paise": 4185000, "cgst_paise": 171000,
                             "sgst_paise": 171000}
    assert g3["itc"] == {"taxable_paise": 28600000, "igst_paise": 792000, "cgst_paise": 2178000,
                         "sgst_paise": 2178000}
    hsn = {(r["hsn"], r["unit"]): r["qty"] for r in g1["hsn_b2b"]}
    assert hsn[("29034990", "Nos")] == 2 and hsn[("29034990", "kg")] == 12
    assert g1["docs"][0] == {"kind": "Invoices for outward supply", "from": "INV/26-27/0001",
                                  "to": "INV/26-27/0004", "total": 4, "cancelled": 0}

    # October: customer returns, a supplier return, more sales, one bill cancelled
    _on(2026, 10, 3)
    login(web, fake_wa, OWNER)
    by_no = {x.invoice_no: x for x in bills_sept}
    tr = by_no["INV/26-27/0002"].id
    r = _post(web, f"/app/bills/{tr}/return", {"q0": "4", "q1": "1"}, f"/app/bills/{tr}")  # 4 kg + 1 cylinder
    assert "CN/26-27/0001" in r.text
    walk = by_no["INV/26-27/0003"].id
    _post(web, f"/app/bills/{walk}/return", {"q0": "1", "refund": "1"}, f"/app/bills/{walk}")
    assert (_qty(db, b, GAS), _qty(db, b, CYL), _qty(db, b, RICE)) == (Decimal("4.8"), 15, 1018)
    _buy(web, [{"item": GAS, "qty": "1", "rate": "38000", "gst": "18", "hsn": "29034990"}], "Chennai Gas Agency",
         TN_SUP, "CGA/CN/7", "2026-10-03", kind="return", ref_no="CGA/101")
    assert _qty(db, b, GAS) == Decimal("3.8")
    _on(2026, 10, 12)
    _sell(web, [{"item": GAS, "qty": "1", "rate": "45000"}, {"item": ROD, "qty": "2"}], cid["Ravi"])
    _sell(web, [{"item": PIPE, "qty": "10"}], cid["Selvam"])
    wrong = db.scalar(select(Bill).where(Bill.invoice_no == "INV/26-27/0006"))
    _post(web, f"/app/bills/{wrong.id}/cancel", {"reason": "wrong customer"}, f"/app/bills/{wrong.id}")
    assert (_qty(db, b, GAS), _qty(db, b, ROD), _qty(db, b, PIPE)) == (Decimal("2.8"), 8, 270)  # cancel put pipe back

    octo = gst_reports.report(db, _biz(db), "2026-10")
    t = octo["totals"]
    notes = list(db.scalars(select(CreditNote).where(CreditNote.business_id == b.id)))
    oct_bills = [x for x in db.scalars(select(Bill).where(Bill.business_id == b.id)) if x.invoice_no in (
        "INV/26-27/0005", "INV/26-27/0006")]
    assert t["cancelled"] == 1 and t["bills"]["count"] == 1
    assert t["bills"]["total_paise"] == next(x.total_paise for x in oct_bills if not x.cancelled_at) == 5550000
    assert t["credit_notes"]["total_paise"] == -sum(cn.total_paise for cn in notes) == -(1003000 + 150000)
    assert t["net_sales"]["total_paise"] == 5550000 - 1153000
    assert t["purchases"]["total_paise"] == -4484000  # only the supplier credit note this month
    g1, g3 = octo["gstr1"], octo["gstr3b"]
    assert [(r["note_no"], r["invoice_no"]) for r in g1["cdnr"]] == [("CN/26-27/0001", "INV/26-27/0002")]
    assert g1["docs"][0]["cancelled"] == 1 and g1["docs"][1]["total"] == 2
    # output after the credit notes, plus the input credit given back on the supplier return; nothing to set off
    assert g3["outward"]["cgst_paise"] == 423305 - 76500 and g3["itc"]["cgst_paise"] == -342000
    assert g3["cash"] == {"igst_paise": 0, "cgst_paise": 688805, "sgst_paise": 688805}
    assert gst_reports.report(db, _biz(db), "2026-09")["totals"]["bills"]["count"] == 4  # September unchanged

    # the books agree with all of it
    b = _biz(db)
    assert books.trial_balance(db, b).balanced
    bs = reports.balance_sheet(db, b, date(2026, 10, 31))
    assert bs.balanced
    p = reports.pnl(db, b, date(2026, 9, 1), date(2026, 10, 31))
    assert p.opening_stock == stock.opening_value(db, b)
    assert p.closing_stock == stock.closing_value(db, b, date(2026, 10, 31))
    sales_taxable = sum(x.taxable_paise for x in db.scalars(select(Bill).where(Bill.business_id == b.id))
                        if not x.cancelled_at) - sum(cn.taxable_paise for cn in notes)
    assert sum(x.amount for x in p.sales) == sales_taxable
    bought = sum((1 if pb.kind == "purchase" else -1) * pb.taxable_paise
                 for pb in db.scalars(select(PurchaseBill).where(PurchaseBill.business_id == b.id)))
    assert sum(x.amount for x in p.purchases) == bought
    assert bs.profit == p.net_profit  # books started on 1 Sep: profit so far is these two months

    # every report downloads, and the files carry the same numbers as the pages
    for month in ("2026-09", "2026-10"):
        x = web.get(f"/app/gst/{month}.xlsx")
        wb = load_workbook(io.BytesIO(x.content))
        assert {"B2B", "B2CL", "B2CS", "CDNR", "HSN B2B", "HSN B2C", "Docs", "Nil", "Sales register",
                "Purchase register"} <= set(wb.sheetnames)
        summary = [r for r in wb["Summary"].iter_rows(values_only=True)]
        assert any(r[0] == "To pay in cash after set-off (Rs)" for r in summary)
        assert any(r[0] == "Bills (not cancelled)" for r in summary)
        assert web.get(f"/app/gst/{month}.json").json()["totals"]["bills"]["count"] in (4, 1)
    page = web.get("/app/gst?month=2026-10").text
    assert "Sales for the month" in page and "GST to pay in cash" in page and "₹43,970" in page
    _on(2026, 10, 31)
    login(web, fake_wa, OWNER)
    files = {"/app/stock.xlsx": "Stock", "/app/customers.xlsx": "Customer dues", "/app/suppliers.xlsx":
             "Supplier dues", "/app/books/pnl.xlsx?start=2026-09-01": "Profit and loss",
             "/app/books/balance-sheet.xlsx": "Balance sheet", "/app/books/trial.xlsx": "Trial balance",
             "/app/books/daybook.xlsx": "Day book", "/app/books/cashbook.xlsx?acc=bank&start=2026-09-01": "Bank book",
             "/app/books/cashbook.xlsx?acc=cash&start=2026-09-01": "Cash book"}
    for path, title in files.items():
        x = web.get(path)
        assert x.status_code == 200 and x.headers["content-type"].startswith("application/vnd.openxml"), path
        ws = load_workbook(io.BytesIO(x.content)).active
        assert ws.title == title, path
    cells = lambda path: [r for r in load_workbook(io.BytesIO(web.get(path).content)).active.iter_rows(  # noqa: E731
        values_only=True)]
    assert ("Net profit", p.net_profit / 100) in cells("/app/books/pnl.xlsx?start=2026-09-01")
    stock_rows = {r[0]: r for r in cells("/app/stock.xlsx")}
    assert stock_rows[GAS][4] == 2.8 and stock_rows[GAS][5] == "112 kg"
    assert stock_rows["Total"][7] == stock.closing_value(db, b) / 100
    day_rows = cells("/app/books/daybook.xlsx")
    assert any(r[1] == "SAL/26-27/0001" for r in day_rows)  # from the start of the books, not only the last 100
    assert ("Kumar Traders", "919845011111", "Kumar Traders Pvt Ltd", KA_BUYER, "29", 127050) in cells(
        "/app/customers.xlsx")
    for page_path in ("/app/stock", "/app/customers", "/app/suppliers", "/app/books/pnl", "/app/books/balance-sheet",
                      "/app/books/trial", "/app/books/daybook", "/app/books/cashbook"):
        assert "Download Excel" in web.get(page_path).text, page_path
    assert web.get("/app/export.csv").status_code == 200


def test_reports_downloads_are_for_the_owner_only(web, fake_wa, db):
    _shop(db, web, fake_wa)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    for path in ("/app/stock.xlsx", "/app/customers.xlsx", "/app/suppliers.xlsx", "/app/books/pnl.xlsx",
                 "/app/books/daybook.xlsx", "/app/gst/2026-09.xlsx"):
        assert web.get(path, follow_redirects=False).status_code in (303, 403), path
    assert "customers.xlsx" not in web.get("/app/customers").text


def test_non_gst_shop_months(web, fake_wa, db):
    """A shop without GST: plain bills, GST paid on purchases is part of the cost, the GST page still adds up the
    month's sales and purchases and downloads them."""
    b = _shop(db, web, fake_wa, scheme="unregistered", start=date(2026, 10, 1))
    _buy(web, [{"item": GAS, "qty": "4", "rate": "38000", "gst": "18", "hsn": "29034990", "sell": "48000"},
               {"item": "Gas Cylinder Domestic 14.2kg", "qty": "10", "rate": "900", "gst": "5", "sell": "1100"}],
         "Chennai Gas Agency", TN_SUP, "CGA/201", "2026-10-01")
    b = _biz(db)
    gas = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == GAS))
    assert (gas.cost_paise, gas.cost_incl_gst) == (4484000, True)  # no input credit: cost with GST
    assert not db.scalar(select(PurchaseBill)).itc
    _on(2026, 10, 5)
    _sell(web, [{"item": GAS, "qty": "10", "sunit": "alt", "rate": "1300"},
                {"item": "Gas Cylinder Domestic 14.2kg", "qty": "3", "sunit": "base"}], "walkin", pay="cash")
    _sell(web, [{"item": GAS, "qty": "1"}], "", new_name="Murugan")
    bills_ = list(db.scalars(select(Bill).where(Bill.business_id == b.id)))
    assert [(x.invoice_no, x.cgst_paise + x.sgst_paise + x.igst_paise) for x in bills_] == [(None, 0), (None, 0)]
    assert [x.total_paise for x in bills_] == [1630000, 4800000]
    assert _qty(db, b, GAS) == Decimal("2.75") and _qty(db, b, "Gas Cylinder Domestic 14.2kg") == 7
    _on(2026, 11, 2)
    login(web, fake_wa, OWNER)
    _post(web, f"/app/bills/{bills_[1].id}/return", {"q0": "1"}, f"/app/bills/{bills_[1].id}")
    assert _qty(db, b, GAS) == Decimal("3.75")
    rep = gst_reports.report(db, _biz(db), "2026-10")
    assert "gstr1" not in rep and rep["totals"]["bills"]["total_paise"] == 6430000
    assert rep["totals"]["purchases"]["total_paise"] == 18881000
    assert gst_reports.report(db, _biz(db), "2026-11")["totals"]["net_sales"]["total_paise"] == -4800000
    page = web.get("/app/gst?month=2026-10").text
    assert "₹64,300" in page and "registered for GST" in page
    wb = load_workbook(io.BytesIO(web.get("/app/gst/2026-10.xlsx").content))
    assert wb.sheetnames == ["Summary", "Sales register", "Purchase register"]
    p = reports.pnl(db, _biz(db), date(2026, 10, 1), date(2026, 10, 31))
    # profit = what was sold less what it cost with GST: 10 kg (1,121/kg), 1 cylinder (44,840), 3 domestic (945)
    assert p.gross_profit == (1300000 - 1121000) + (4800000 - 4484000) + (330000 - 283500)
    assert web.get("/app/books/pnl.xlsx").status_code == 200
