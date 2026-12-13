"""Prices that include GST (MRP): the customer pays exactly the typed price and the tax is taken out of it; and bill
PDFs print the rupee sign and names in Hindi, Tamil and Telugu."""

import io

import pypdf
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import KA, _shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit, gst
from app.engines.gst import LineIn
from app.models import Bill


def test_inclusive_price_is_what_the_customer_pays():
    t = gst.compute([LineIn("Tape", "1", 11800, "3919", "pcs", 1800, incl=True)])
    assert (t.taxable, t.cgst, t.sgst, t.total, t.round_off) == (10000, 900, 900, 11800, 0)
    assert t.lines[0]["price_paise"] == 10000 and t.lines[0]["mrp_paise"] == 11800


def test_inclusive_with_discounts_inter_state_and_odd_paise():
    t = gst.compute([LineIn("Bulb", "3", 9900, "8539", "", 1200, ("pct", 1000), incl=True)], intra=False)
    ln = t.lines[0]
    assert ln["taxable_paise"] + ln["igst_paise"] == 26730  # 3 x 99 less 10%
    assert ln["gross_paise"] - ln["discount_paise"] == ln["taxable_paise"]
    t = gst.compute([LineIn("Soap", "1", 4999, "3401", "", 1800, incl=True)], round_rupee=False)
    assert t.total == 4999 and t.cgst + t.sgst == 4999 - t.taxable


def test_untaxed_shop_ignores_inclusive():
    t = gst.compute([LineIn("Tape", "1", 11800, "", "", 1800, incl=True)], taxed=False)
    assert t.total == 11800 and t.taxable == 11800 and t.cgst == 0


def test_web_bill_with_rates_including_gst(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": KA, "prices_incl_gst": "1"})
    page = web.get("/app/bills/new").text
    assert 'name="incl" value="1" checked' in page
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi",
                                     "item0": "Tape", "rate0": "118", "gst0": "18", "incl": "1"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    assert bill.total_paise == 11800 and bill.cgst_paise == 900


def test_pdf_prints_rupee_and_indian_scripts(db):
    assert bills.UNICODE
    b = _shop(db, "regular")
    for name in ("मुरली", "முருகன்", "రాము"):
        c = credit.create_contact(db, b, name)
        bill = bills.create_invoice(db, b, c, [LineIn("Nails", "1", 10000, "7317", "kg", 1800)], paid=True, at=NOW)
        text = pypdf.PdfReader(io.BytesIO(bills.render_pdf(b, c, bill))).pages[0].extract_text()
        assert "₹118" in text and "?" not in text.split("Bill to:")[1].split("\n")[1]
