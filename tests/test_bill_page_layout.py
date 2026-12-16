"""Saved bill page (founder: "long scroll, Edit bill is at the bottom, I don't see the GST split"): share / print /
Edit come first, size + format and return / cancel are folded away, and a GST bill shows taxable value with CGST +
SGST (or IGST for another state) on screen, per line and in total. A bill without GST says why."""

from conftest import NOW
from test_receipt import _plain_bill
from test_web import OWNER, biz, login
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit
from app.engines.gst import LineIn
from app.money import format_inr


def _gst(db, buyer_gstin=None):
    b = biz(db)
    b.gstin, b.state_code, b.gst_scheme = "29AAACR5055K1Z5", "29", "regular"
    c = credit.create_contact(db, b, "Ramesh")
    buyer = {"gstin": buyer_gstin, "company": "Ramesh Traders"} if buyer_gstin else None
    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "2", 250000, "8467", "pcs", 1800)], paid=True, at=NOW,
                                buyer=buyer)
    db.commit()
    return bill


def test_actions_first_and_extras_folded(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    bill = _gst(db)
    for url in (f"/app/bills/{bill.id}?made=1", f"/app/bills/{bill.id}"):
        page = web.get(url).text
        edit, table = page.index("data-edit-bill"), page.index("<table")
        assert page.index("data-share-file") < edit < table and page.index("data-print-bt") < table
        fmt = page.index("<details class=\"more\"")
        assert fmt < page.index('name="size"') and page.index("Size and format") > edit
        folded = page.index("more-actions")
        assert folded < page.index("/return") and folded < page.rindex("/delete")  # Delete also by the title
        assert page.count("/edit\"") == 1  # no second Edit at the bottom


def test_gst_split_on_screen_same_state(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    bill = _gst(db)
    page = web.get(f"/app/bills/{bill.id}").text
    split = page[page.index("data-gst-split"):]
    assert "CGST" in split and "SGST" in split and "IGST" not in split[:split.index("</ul>")]
    assert format_inr(bill.cgst_paise) in split and format_inr(bill.taxable_paise) in split
    assert "HSN 8467" in page and "GST 18%" in page


def test_gst_split_on_screen_other_state(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    bill = _gst(db, buyer_gstin="33AAACR5055K1ZB")
    assert bill.igst_paise
    split = web.get(f"/app/bills/{bill.id}").text
    split = split[split.index("data-gst-split"):]
    split = split[:split.index("</ul>")]
    assert "IGST" in split and format_inr(bill.igst_paise) in split and "CGST" not in split


def test_plain_bill_says_why_there_is_no_gst(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _, bill = _plain_bill(db, biz(db))
    db.commit()
    page = web.get(f"/app/bills/{bill.id}").text
    assert "data-no-gst" in page and "had no GSTIN" in page and "data-gst-split" not in page
    assert bills.bill_format(biz(db), bill)[1] == "simple"
