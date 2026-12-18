"""GST: GSTIN check digit, tax maths (CGST/SGST vs IGST), discounts, round-off, words, invoice numbers, the web
invoice flow with item master and customer details, and the tax-invoice PDF."""

from datetime import date

from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, csrf_of, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import gst
from app.engines.gst import LineIn
from app.models import Bill, Contact, Item, LedgerEntry

SHOP_GSTIN = "33AAPFU0939F1Z2"


def valid(first14):
    return first14 + gst.gstin_checksum(first14)


# ---------------- engine ----------------

def test_gstin_checks():
    assert gst.clean_gstin("27aapfu0939f1zv") == "27AAPFU0939F1ZV"  # GSTN's published sample
    assert gst.clean_gstin("27AAPFU0939F1ZX") is None  # wrong check digit
    assert gst.clean_gstin("99AAPFU0939F1ZV") is None and gst.clean_gstin("ABC") is None
    assert gst.clean_gstin(valid("33AAPFU0939F1Z")) == SHOP_GSTIN


def test_intra_state_tax_discounts_and_round_off():
    t = gst.compute([LineIn("Drill", "2", 95000, "8467", gst_bp=1800, discount=("pct", 1000)),
                     LineIn("Bits", "3", 3333, "8207", gst_bp=1200)], bill_discount=5000, intra=True)
    assert (t.gross, t.discount, t.taxable) == (199999, 24000, 175999)
    assert t.lines[0]["discount_paise"] == 19000 + 4724 and t.lines[1]["discount_paise"] == 276  # exact split
    assert (t.cgst, t.sgst, t.igst) == (15548, 15548, 0)
    assert t.total == 207100 and t.round_off == 5 and t.total % 100 == 0
    assert {h["hsn"] for h in t.hsn_summary} == {"8467", "8207"}


def test_inter_state_is_igst_and_untaxed_bill_keeps_paise():
    t = gst.compute([LineIn("Grinder", "1", 250050, gst_bp=1800)], intra=False)
    assert (t.cgst, t.sgst, t.igst) == (0, 0, 45009) and t.total == 295100
    plain = gst.compute([LineIn("Tape", "1.5", 4050, discount=("amt", 75))], taxed=False)
    assert plain.total == 6000 and plain.round_off == 0 and plain.cgst == 0


def test_discount_and_rate_parsing():
    assert gst.parse_discount("10%") == ("pct", 1000) and gst.parse_discount("₹50") == ("amt", 5000)
    assert gst.parse_discount("") == ("amt", 0) and gst.parse_discount("abc") is None
    assert gst.parse_discount("120%") is None
    assert gst.parse_rate("18") == 1800 and gst.parse_rate("2.5%") == 250 and gst.parse_rate("41") is None
    big = gst.compute([LineIn("X", "1", 1000, discount=("amt", 99999))], taxed=False)
    assert big.total == 0  # discount never makes a line negative


def test_words_and_numbers():
    assert gst.amount_in_words(207100) == "Rupees Two Thousand Seventy One Only"
    assert gst.amount_in_words(1_23_45_678_50) == ("Rupees One Crore Twenty Three Lakh Forty Five Thousand Six "
                                                    "Hundred Seventy Eight and Fifty Paise Only")
    assert gst.fy_of(date(2027, 3, 31)) == "2026-27" and gst.fy_of(date(2027, 4, 1)) == "2027-28"
    assert gst.invoice_no("kt-1", "2026-27", 7) == "KT1/26-27/0007"
    assert len(gst.invoice_no("ABCDEFG", "2026-27", 9999)) <= 16


# ---------------- web ----------------

def gst_shop(web, db, fake_wa):
    login(web, fake_wa, OWNER)
    r = web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "name": "Sri Lakshmi Stores",
                                         "legal_name": "Sri Lakshmi Traders", "gstin": SHOP_GSTIN.lower(),
                                         "address": "12 Main Rd, Madurai", "invoice_prefix": "sl"})
    assert r.status_code == 200
    b = biz(db)
    assert b.gstin == SHOP_GSTIN and b.state_code == "33" and b.invoice_prefix == "SL"
    return b


def test_settings_refuse_bad_gstin(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gstin": "33AAPFU0939F1ZX"})
    assert "check code" in r.text and biz(db).gstin is None


def test_gst_invoice_from_web_with_item_master_and_buyer(web, fake_wa, db):
    b = gst_shop(web, db, fake_wa)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Bosch Drill GSB 500",
                                 "hsn": "8467", "unit": "pcs", "gst_rate": "18", "price": "2,500"})
    assert db.scalar(select(Item).where(Item.business_id == b.id)).price_paise == 250000
    page = web.get("/app/bills/new").text
    assert 'name="print_style"' in page and 'name="hsn0"' in page  # GST bill (the top bar now says "Sales bill")
    buyer_gstin = valid("29ABCDE1234F1Z")  # Karnataka: inter-state
    r = web.post("/app/bills/new", data={
        "csrf": csrf_of(page), "new_name": "Kumar", "b_company": "Kumar Hardware", "b_gstin": buyer_gstin,
        "b_address": "MG Road, Bengaluru", "item0": "Bosch Drill GSB 500", "qty0": "2", "disc0": "10%",
        "item1": "Fitting charges", "rate1": "300", "gst1": "18", "hsn1": "9987", "bill_disc": "100"},
        follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    bill = db.scalar(select(Bill))
    assert bill.invoice_no == "SL/26-27/0001" and bill.fy == "2026-27" and bill.place_of_supply == "29"
    assert bill.cgst_paise == 0 and bill.igst_paise > 0
    expect = gst.compute([LineIn("Bosch Drill GSB 500", "2", 250000, "8467", "pcs", 1800, ("pct", 1000)),
                          LineIn("Fitting charges", "1", 30000, "9987", "", 1800)], 10000, intra=False)
    assert bill.total_paise == expect.total and bill.items[0]["hsn"] == "8467"
    kumar = db.scalar(select(Contact).where(Contact.name == "Kumar"))
    assert kumar.gstin == buyer_gstin and kumar.company == "Kumar Hardware" and kumar.state_code == "29"
    entry = db.scalar(select(LedgerEntry).where(LedgerEntry.contact_id == kumar.id))
    assert entry.amount_paise == bill.total_paise and "SL/26-27/0001" in entry.note
    pdf = web.get(f"/app/bills/{bill.id}.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_second_invoice_numbers_up_and_intra_state_splits(web, fake_wa, db):
    gst_shop(web, db, fake_wa)
    for _ in range(2):
        web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Local",
                                         "item0": "Cable", "rate0": "100", "gst0": "18"})
    db.expire_all()
    bills = db.scalars(select(Bill).order_by(Bill.id)).all()
    assert [x.invoice_no for x in bills] == ["SL/26-27/0001", "SL/26-27/0002"]
    assert bills[0].cgst_paise == bills[0].sgst_paise == 900 and bills[0].total_paise == 11800


def test_bad_lines_and_gstin_give_the_form_back(web, fake_wa, db):
    gst_shop(web, db, fake_wa)
    page = page_csrf(web, "/app/bills/new")
    r = web.post("/app/bills/new", data={"csrf": page, "new_name": "X", "item0": "Cable", "rate0": "100",
                                         "gst0": "55"})
    assert "check the lines" in r.text and 'value="Cable"' in r.text
    r = web.post("/app/bills/new", data={"csrf": page, "new_name": "X", "item0": "Cable", "rate0": "100",
                                         "b_gstin": "33AAPFU0939F1ZX"})
    assert "valid" in r.text and db.scalar(select(Bill)) is None


def test_shop_without_gstin_gets_simple_bill_with_discount(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    page = web.get("/app/bills/new").text
    assert "Tax invoice" not in page and 'name="hsn0"' not in page and 'name="disc_pct0"' in page
    web.post("/app/bills/new", data={"csrf": csrf_of(page), "new_name": "Ravi", "item0": "Rice", "qty0": "2",
                                     "rate0": "60", "disc0": "10", "bill_disc": "5"})
    db.expire_all()
    bill = db.scalar(select(Bill))
    assert bill.invoice_no is None and bill.total_paise == 12000 - 1000 - 500 and bill.cgst_paise == 0


def test_customer_details_saved_from_customer_page(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.client_chat = web.chat.say("Ravi 100")
    db.commit()
    c = db.scalar(select(Contact).where(Contact.name == "Ravi"))
    g = valid("33ABCDE1234F1Z")
    web.post(f"/app/customers/{c.id}/details", data={"csrf": page_csrf(web, f"/app/customers/{c.id}"),
                                                      "company": "Ravi Electricals", "gstin": g})
    db.expire_all()
    c = db.get(Contact, c.id)
    assert c.company == "Ravi Electricals" and c.gstin == g and c.state_code == "33"


def test_staff_cannot_change_items(web, fake_wa, db):
    from test_web import STAFF

    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Mani", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    assert web.get("/app/items").status_code == 200
    r = web.post("/app/items", data={"csrf": page_csrf(web), "name": "X", "price": "1"})
    assert r.status_code == 403 and db.scalar(select(Item)) is None


def test_quantities_print_as_plain_numbers():
    """Decimal('10').normalize() is '1E+1': bills showed 'Qty 1E+1' for 10 bags."""
    from decimal import Decimal

    from app.ai.bill_photo import _qty

    assert [gst.qty_text(Decimal(x)) for x in ("10", "100", "2.50", "0.5", "12.000", "1E+3")] == \
        ["10", "100", "2.5", "0.5", "12", "1000"]
    assert (_qty("10"), _qty("1,000"), _qty("2.5")) == ("10", "1000", "2.5")
