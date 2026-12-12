"""GST is optional: unregistered shops make plain bills and pay GST as cost; regular dealers make tax invoices
and take input credit only from registered suppliers; composition dealers make bills of supply without GST.
Plus the Rule 46 checks (HSN for B2B, address above Rs 50,000 for unregistered buyers)."""

from datetime import date

import pypdf
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, books, credit, gst, purchases
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseIn
from app.models import Bill, Business

KA = "29ABCDE1234F1Z" + gst.gstin_checksum("29ABCDE1234F1Z")
TN = "33PQRSX5678K1Z" + gst.gstin_checksum("33PQRSX5678K1Z")


def _shop(db, scheme, gstin=KA, wa="919000000031"):
    b = Business(owner_wa_id=wa, name="Ganesh Hardware", onboarding_step="done", gst_scheme=scheme,
                 gstin=gstin, state_code="29")
    db.add(b)
    db.flush()
    books.enable(db, b, at=NOW)
    return b


def _text(pdf: bytes) -> str:
    import io
    return pypdf.PdfReader(io.BytesIO(pdf)).pages[0].extract_text()


# ---------------- scheme ----------------

def test_scheme_defaults_from_gstin():
    assert gst.scheme_of(Business(gstin=None)) == "unregistered"
    assert gst.scheme_of(Business(gstin=KA)) == "regular"  # shops saved before the scheme existed
    assert gst.scheme_of(Business(gstin=KA, gst_scheme="composition")) == "composition"
    assert gst.scheme_of(Business(gstin=None, gst_scheme="regular")) == "unregistered"  # no GSTIN, no GST


# ---------------- sales ----------------

def test_regular_dealer_makes_tax_invoice_with_reverse_charge_line(db):
    b = _shop(db, "regular")
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "1", 10000, "8467", "pcs", 1800)], paid=True, at=NOW)
    assert bill.doc_kind == "tax_invoice" and bill.cgst_paise == 900 and bill.total_paise == 11800
    text = _text(bills.render_pdf(b, c, bill))
    assert "TAX INVOICE" in text and "reverse charge: No" in text


def test_composition_dealer_makes_bill_of_supply_without_gst(db):
    b = _shop(db, "composition")
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "1", 10050, "8467", "pcs", 1800)], paid=False, at=NOW)
    assert bill.doc_kind == "bill_of_supply" and bill.invoice_no == "INV/26-27/0001"
    assert bill.cgst_paise == bill.sgst_paise == bill.igst_paise == 0 and bill.total_paise == 10100  # rounded
    text = _text(bills.render_pdf(b, c, bill))
    assert "BILL OF SUPPLY" in text and "not eligible to collect tax" in text and "CGST" not in text
    tb = books.trial_balance(db, b)
    assert tb.balanced and books.balance(db, books.system(db, b, "cgst_out")) == 0


def test_unregistered_shop_makes_plain_bill(db):
    b = _shop(db, "unregistered", gstin=None)
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Soap", "2", 4050, "", "", 1800)], paid=True, at=NOW)
    assert bill.invoice_no is None and bill.doc_kind is None and bill.total_paise == 8100


# ---------------- purchases: input credit ----------------

def _buy(db, b, supplier_gstin="", doc="A1"):
    return purchases.record(db, b, PurchaseIn("purchase", "Big Distributor", doc, date(2026, 12, 9),
                                              [LineIn("Soap", "10", 4000, "3401", "pcs", 1800)],
                                              supplier_gstin=supplier_gstin), at=NOW)


def test_regular_dealer_takes_input_credit_from_registered_supplier(db):
    b = _shop(db, "regular")
    pb = _buy(db, b, TN)
    assert pb.itc and pb.igst_paise == 7200
    assert books.balance(db, books.system(db, b, "igst_in")) == 7200
    assert books.balance(db, books.system(db, b, "purchase")) == 40000


def test_no_input_credit_from_supplier_without_gstin(db):
    b = _shop(db, "regular")
    pb = _buy(db, b)
    assert not pb.itc and pb.cgst_paise == 3600  # tax as printed, but it is cost
    assert books.balance(db, books.system(db, b, "cgst_in")) == 0
    assert books.balance(db, books.system(db, b, "purchase")) == 47200
    assert books.trial_balance(db, b).balanced


def test_unregistered_and_composition_shops_get_no_input_credit(db):
    for i, (scheme, gstin) in enumerate((("unregistered", None), ("composition", KA))):
        b = _shop(db, scheme, gstin=gstin, wa=f"91900000004{i}")
        pb = _buy(db, b, TN)
        assert not pb.itc and books.balance(db, books.system(db, b, "igst_in")) == 0
        assert books.balance(db, books.system(db, b, "purchase")) == 47200


def test_supplier_credit_note_without_credit_reverses_cost(db):
    b = _shop(db, "unregistered", gstin=None)
    _buy(db, b, TN)
    purchases.record(db, b, PurchaseIn("return", "Big Distributor", "CN1", date(2026, 12, 9),
                                       [LineIn("Soap", "1", 4000, "3401", "pcs", 1800)], supplier_gstin=TN), at=NOW)
    assert books.balance(db, books.system(db, b, "purchase")) == 47200 - 4720
    assert books.trial_balance(db, b).balanced


# ---------------- invoice checks ----------------

def test_invoice_problems():
    reg, unreg = Business(gstin=KA, gst_scheme="regular"), Business(gstin=None)
    no_hsn = [LineIn("Drill", "1", 100, "", "", 1800)]
    assert gst.invoice_problem(reg, no_hsn, {"gstin": TN}, 118) == "hsn_needed"
    assert gst.invoice_problem(reg, no_hsn, {}, 118) is None  # B2C: HSN optional for small shops
    assert gst.invoice_problem(reg, no_hsn, {}, 5_000_100) == "address_needed"
    assert gst.invoice_problem(reg, no_hsn, {"address": "MG Road"}, 5_000_100) is None
    assert gst.invoice_problem(unreg, no_hsn, {"gstin": TN}, 5_000_100) is None


# ---------------- web ----------------

def test_settings_scheme_needs_gstin_and_composition_form(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular"})
    assert "need their GSTIN" in r.text and biz(db).gstin is None
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "composition",
                                    "gstin": KA})
    db.expire_all()
    b = biz(db)
    assert b.gst_scheme == "composition" and b.gstin == KA and b.state_code == "29"
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Local",
                                     "item0": "Cable", "rate0": "100"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    assert bill.doc_kind == "bill_of_supply" and bill.total_paise == 10000
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "unregistered",
                                    "gstin": KA, "state": "33"})
    db.expire_all()
    assert biz(db).gstin is None and biz(db).state_code == "33"


def test_web_b2b_invoice_needs_hsn(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA})
    r = web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Dealer",
                                         "b_gstin": TN, "item0": "Cable", "rate0": "100", "gst0": "18"})
    assert "HSN/SAC" in r.text and db.scalar(select(Bill)) is None
