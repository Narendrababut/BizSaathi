"""Bill formats: 58 mm / 80 mm / A5 / A4, simple (final prices only) or with GST (CGST+SGST for a customer in the
shop's state, IGST for another state). The shop picks a default in Settings (used for WhatsApp bills); each bill
page can print or share any format. Make bill / Save stays on screen at the bottom of the long forms."""

import io

import pypdf
from conftest import NOW
from escpos_sim import Printer
from test_gst_scheme import _shop as gst_shop
from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit, receipt
from app.engines.gst import LineIn

MM = 72 / 25.4


def _pages(pdf: bytes):
    return pypdf.PdfReader(io.BytesIO(pdf)).pages


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in _pages(pdf))


def _width_mm(pdf: bytes) -> float:
    return round(float(_pages(pdf)[0].mediabox.width) / MM)


def _gst_bill(db, other_state=False):
    b = gst_shop(db, "regular")
    b.legal_name = "Ganesh Hardware Pvt Ltd"
    c = credit.create_contact(db, b, "Ramesh")
    buyer = {"gstin": "33AAACR5055K1ZB" if other_state else "29AAACR5055K1Z5", "company": "Ramesh Traders"}
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "2", 250000, "8467", "pcs", 1800, ("pct", 1000)),
                                           LineIn("Screws", "3", 9950, "7318", "box", 1200)],
                                paid=False, at=NOW, buyer=buyer)
    return b, c, bill


def test_default_format_follows_the_bill_and_the_shop(db):
    b, c, bill = _gst_bill(db)
    assert bills.bill_format(b, bill) == ("a4", "gst")
    b.bill_size, b.bill_style = "58", "simple"
    assert bills.bill_format(b, bill) == ("58", "simple")
    assert bills.bill_format(b, bill, "a5", "gst") == ("a5", "gst")  # asked on the bill page wins
    assert bills.bill_format(b, bill, "x9", "fancy") == ("58", "simple")  # junk -> the shop's default
    b.bill_size = b.bill_style = None
    from test_receipt import _plain_bill

    shop = gst_shop(db, "unregistered", gstin=None, wa="919000000039")
    _, plain = _plain_bill(db, shop)
    assert bills.bill_format(shop, plain) == ("a5", "simple")
    assert bills.bill_format(shop, plain, "a4", "gst") == ("a4", "simple")  # a plain bill has no GST to show


def test_every_size_and_style_makes_a_pdf_of_that_size(db):
    b, c, bill = _gst_bill(db)
    widths = {"58": 58, "80": 80, "a5": 148, "a4": 210}
    for size, mm in widths.items():
        for style in ("simple", "gst"):
            pdf = bills.render_pdf(b, c, bill, size=size, style=style)
            assert pdf.startswith(b"%PDF") and _width_mm(pdf) == mm, (size, style)
            text = " ".join(_text(pdf).split())
            assert "Ganesh Hardware Pvt Ltd" in text and bill.invoice_no in text and b.gstin in text
            if style == "gst":
                assert "CGST" in text and "SGST" in text and "IGST" not in text and "8467" in text
            else:
                assert "CGST" not in text and "8467" not in text and "include GST" in text


def test_simple_bill_shows_final_prices_only(db):
    b, c, bill = _gst_bill(db)
    drill = bill.items[0]
    # 2 x 2,500 less 10% = 4,500 taxable + 18% = 5,310 -> 2,655 a piece, as the customer pays it
    assert drill["total_paise"] == 531000 and bills.final_unit(drill) == 265500
    text = _text(bills.render_pdf(b, c, bill, size="a5", style="simple"))
    assert "2,655" in text and "5,310" in text and "2,500" not in text  # no rate before discount/GST
    assert "Ramesh Traders" in text and "29AAACR5055K1Z5" in text
    p = Printer.mm(58).feed(receipt.escpos(receipt.build(b, c, bill, 58, style="simple"), 58))
    assert p.has("INVOICE") and not p.has("TAX INVOICE") and not p.has("CGST") and p.has("2 pcs x 2,655.00")
    assert p.has("5,310.00") and p.has("Prices include GST")


def test_other_state_customer_gets_igst(db):
    b, c, bill = _gst_bill(db, other_state=True)
    assert bill.igst_paise and not bill.cgst_paise
    for size in ("a4", "a5", "80"):
        text = _text(bills.render_pdf(b, c, bill, size=size, style="gst"))
        assert "IGST" in text and "CGST" not in text and "SGST" not in text


def test_long_a5_gst_names_and_scaled_columns_fit(db):
    b, c, bill = _gst_bill(db)
    pdf = bills.render_pdf(b, c, bill, size="a5", style="gst")
    page = _pages(pdf)[0]
    assert round(float(page.mediabox.width) / MM) == 148 and "TAX INVOICE" in _text(pdf)


def test_bill_page_offers_every_format_and_links_work(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    b.gstin, b.state_code, b.gst_scheme = "29AAACR5055K1Z5", "29", "regular"
    c = credit.create_contact(db, b, "Ramesh")
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "1", 250000, "8467", "pcs", 1800)], paid=True, at=NOW)
    db.commit()
    page = web.get(f"/app/bills/{bill.id}").text
    for key in ("58", "80", "a5", "a4", "simple", "gst"):
        assert f'value="{key}"' in page
    assert 'value="a4" checked' in page and 'value="gst" checked' in page and "WhatsApp / share PDF" in page
    for size in ("58", "80", "a5", "a4"):
        r = web.get(f"/app/bills/{bill.id}.pdf?size={size}&style=simple")
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    r = web.get(f"/app/bills/{bill.id}/receipt.bin?w=58&style=simple")
    assert Printer.mm(58).feed(r.content).has("INVOICE")
    assert Printer.mm(58).feed(web.get(f"/app/bills/{bill.id}/receipt.bin?w=58&style=gst").content).has("CGST @9%")


def test_settings_default_format_is_used_for_whatsapp_bills(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    data = {"csrf": page_csrf(web, "/app/settings"), "name": b.name, "city": b.city or "", "upi": b.upi_vpa or "",
            "language": "en", "gst_scheme": "unregistered", "bill_shown": "1", "bill_size": "80", "bill_style": ""}
    form = web.get("/app/settings").text
    assert 'name="bill_size"' in form and 'name="bill_style"' not in form  # no GST, no style choice
    web.post("/app/settings", data=data)
    b = biz(db)
    assert b.bill_size == "80" and b.bill_style is None
    c = credit.create_contact(db, b, "Ravi")
    bill = bills.create_invoice(db, b, c, [LineIn("Tape", "2", 4500)], paid=True, at=NOW)
    assert _width_mm(bills.render_pdf(b, c, bill)) == 80  # what WhatsApp sending uses
    db.commit()
    web.post("/app/settings", data=data | {"csrf": page_csrf(web, "/app/settings"), "bill_size": ""})
    assert biz(db).bill_size is None
    # a save from an older page without the selects keeps the format
    b = biz(db)
    b.bill_size = "a4"
    db.commit()
    web.post("/app/settings", data={k: v for k, v in data.items() if not k.startswith("bill_")}
             | {"csrf": page_csrf(web, "/app/settings")})
    assert biz(db).bill_size == "a4"


def test_make_bill_and_save_purchase_stay_on_screen(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    page = web.get("/app/bills/new").text
    assert 'class="savebar"' in page and page.index("data-savebar") < page.index("</form>", page.index("data-billform"))
    assert "Make bill" in page[page.index("data-savebar"):]
    biz(db).books_from = NOW.date()
    db.commit()
    pur = web.get("/app/purchases/new").text
    assert "data-savebar" in pur


def test_gst_bill_shows_the_shop_city_when_no_address_is_set(db):
    """Phone pass 2026-12-17: the A4/A5 tax invoice had no place for the shop at all when Settings had a city but
    no address (the simple bill and receipts showed the city)."""
    b, c, bill = _gst_bill(db)
    b.address, b.city = None, "Madurai"
    assert "Madurai" in _text(bills.render_pdf(b, c, bill, size="a4", style="gst"))
    b.address = "12 Main Road, Madurai"
    assert "12 Main Road" in _text(bills.render_pdf(b, c, bill, size="a4", style="gst"))
