"""GST returns data: GSTR-1 tables (B2B, B2CL, B2CS, credit notes, nil, HSN split, documents), GSTR-3B summary with
input credit only where allowed, composition turnover, registers, and the Excel / JSON downloads."""

import io
import json
from datetime import date
from decimal import Decimal

from conftest import NOW
from openpyxl import load_workbook
from test_flow import OWNER
from test_gst_scheme import KA, TN, _shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit, gst_reports, purchases, returns
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseIn

MH_BUYER = {"state_code": "27"}  # Maharashtra, no GSTIN


def _month(db):
    b = _shop(db, "regular")
    c = credit.create_contact(db, b, "Buyer")
    drill = [LineIn("Drill", "1", 100000, "8467", "pcs", 1800)]
    b2b = bills.create_invoice(db, b, c, drill, paid=False, at=NOW, buyer={"gstin": TN, "company": "TN Traders"})
    bills.create_invoice(db, b, c, drill + [LineIn("Rice", "2", 5000, "1006", "kg", 0)], paid=True, at=NOW)
    big = bills.create_invoice(db, b, c, [LineIn("Generator", "1", 12000000, "8502", "pcs", 1800)], paid=True,
                               at=NOW, buyer=MH_BUYER)
    small_mh = bills.create_invoice(db, b, c, drill, paid=True, at=NOW, buyer=MH_BUYER)
    wrong = bills.create_invoice(db, b, c, drill, paid=False, at=NOW)
    returns.cancel_bill(db, b, wrong, at=NOW)
    returns.credit_note(db, b, b2b, [Decimal(1)], at=NOW)
    returns.credit_note(db, b, small_mh, [Decimal(1)], refund=True, at=NOW)
    purchases.record(db, b, PurchaseIn("purchase", "TN Supplier", "P1", date(2026, 12, 5),
                                       [LineIn("Drill", "5", 60000, "8467", "pcs", 1800)], supplier_gstin=TN), at=NOW)
    purchases.record(db, b, PurchaseIn("purchase", "Local", "P2", date(2026, 12, 6),
                                       [LineIn("Sand", "1", 10000, "", "", 1800)]), at=NOW)
    return b, big


def test_gstr1_sections(db):
    b, big = _month(db)
    rep = gst_reports.report(db, b, "2026-12")
    r1 = rep["gstr1"]
    assert [(x["invoice_no"], x["gstin"], x["igst_paise"]) for x in r1["b2b"]] == [("INV/26-27/0001", TN, 18000)]
    assert [(x["invoice_no"], x["pos"]) for x in r1["b2cl"]] == [(big.invoice_no, "27")]
    b2cs = {(x["pos"], x["gst_bp"]): x for x in r1["b2cs"]}
    assert b2cs[("29", 1800)]["cgst_paise"] == 9000  # one intra drill bill (the cancelled one is out)
    assert b2cs[("27", 1800)]["igst_paise"] == 0  # the Maharashtra drill came back in full
    assert [x["invoice_no"] for x in r1["cdnr"]] == ["INV/26-27/0001"] and r1["cdnur"] == []
    assert r1["nil"] == {"intra_unreg": 10000}
    assert {x["hsn"] for x in r1["hsn_b2b"]} == {"8467"} and r1["hsn_b2b"][0]["qty"] == 0
    assert r1["docs"][0] == {"kind": "Invoices for outward supply", "from": "INV/26-27/0001",
                             "to": "INV/26-27/0005", "total": 5, "cancelled": 1}
    assert r1["docs"][1]["total"] == 2


def test_gstr3b_input_credit_only_from_registered_supplier(db):
    b, big = _month(db)
    g = gst_reports.report(db, b, "2026-12")["gstr3b"]
    assert g["outward"]["igst_paise"] == big.igst_paise  # B2B drill returned, Maharashtra drill returned
    assert g["outward"]["cgst_paise"] == 9000 and g["nil_rated_paise"] == 10000
    assert g["itc"]["igst_paise"] == 54000 and g["itc"]["cgst_paise"] == 0
    assert g["itc_not_claimed"]["cgst_paise"] == 900  # supplier without GSTIN
    assert g["net"]["igst_paise"] == big.igst_paise - 54000


def test_other_months_and_schemes(db):
    b, _ = _month(db)
    assert gst_reports.report(db, b, "2026-11")["gstr1"]["b2b"] == []
    comp = _shop(db, "composition", gstin=KA, wa="919000000051")
    c = credit.create_contact(db, comp, "X")
    bills.create_invoice(db, comp, c, [LineIn("Tea", "2", 5000, "0902", "kg", 500)], paid=True, at=NOW)
    rep = gst_reports.report(db, comp, "2026-12")
    assert "gstr1" not in rep and rep["composition"]["turnover_paise"] == 10000
    plain = _shop(db, "unregistered", gstin=None, wa="919000000052")
    rep = gst_reports.report(db, plain, "2026-12")
    assert "gstr1" not in rep and "composition" not in rep and rep["sales_register"] == []


def test_downloads(db):
    b, _ = _month(db)
    rep = gst_reports.report(db, b, "2026-12")
    wb = load_workbook(io.BytesIO(gst_reports.to_xlsx(rep)))
    assert {"Summary", "B2B", "B2CS", "HSN B2B", "HSN B2C", "Docs", "Sales register"} <= set(wb.sheetnames)
    heads = [c.value for c in wb["B2B"][1]]
    assert "igst (Rs)" in heads and wb["B2B"].cell(2, heads.index("igst (Rs)") + 1).value == 180.0
    assert json.loads(gst_reports.to_json(rep))["gstr1"]["b2b"][0]["gstin"] == TN


def test_web_gst_page_and_export(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                     "item0": "Cable", "rate0": "100", "gst0": "18"})
    page = web.get("/app/gst?month=2026-12").text
    assert "GSTR-3B" in page and "₹9" in page
    x = web.get("/app/gst/2026-12.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert web.get("/app/gst/2026-12.exe").status_code == 404
    csv = web.get("/app/export.csv").text
    assert "bills" in csv and "INV/26-27/0001" in csv and "purchases" in csv
    assert "GST returns" in web.get("/app/more").text
