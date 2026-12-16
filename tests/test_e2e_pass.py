"""Fixes from the full phone-size test pass (2026-12-16)."""

import re
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from test_flow import OWNER
from test_purchases import _web_shop
from test_units import GAS, _buy_gas
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import stock
from app.models import Bill, CreditNote

STATIC = Path(__file__).resolve().parents[1] / "app" / "web" / "static"
TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "web" / "templates"


def _gas_qty(db, b):
    db.expire_all()
    return next(r.qty for r in stock.summary(db, b) if r.item.name == GAS)


def test_return_of_gas_sold_per_kg_puts_back_kg_not_cylinders(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _buy_gas(web, sell="45000")  # 3 cylinders of 40 kg
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "contact_id": "walkin", "pay": "cash",
                                     "item0": GAS, "qty0": "10", "rate0": "1100", "sunit0": "alt"})
    assert _gas_qty(db, b) == Decimal("2.75")
    bill = db.scalar(select(Bill))
    page = web.get(f"/app/bills/{bill.id}").text
    assert "<td>10 kg</td>" in page  # the return table says the qty is in kg
    r = web.post(f"/app/bills/{bill.id}/return", data={"csrf": page_csrf(web, f"/app/bills/{bill.id}"), "q0": "4",
                                                       "refund": "1"})
    assert r.status_code == 200
    cn = db.scalar(select(CreditNote))
    assert cn is not None and cn.lines[0]["per"] == "40"
    assert _gas_qty(db, b) == Decimal("2.85")  # 4 kg back = 0.1 cylinder, not 4 cylinders


def test_blank_gst_box_does_not_look_like_18_percent():
    """A blank GST % is worked out as 0 %: its hint must not show 18 (owners took it for a filled-in 18 %)."""
    for name in ("_lines.html", "items.html"):
        html = (TEMPLATES / name).read_text(encoding="utf-8")
        assert 'placeholder="18"' not in html, name


def test_books_buttons_wrap_on_a_phone():
    """The seven Books buttons sit in one .row2: it has to wrap, or the page scrolls sideways at 412 px."""
    css = next(STATIC.glob("*.css")).read_text(encoding="utf-8")
    assert ".row2{display:flex;gap:8px;flex-wrap:wrap}" in css


def test_purchase_form_profit_follows_the_supplier_gstin():
    """Profit on a blank purchase form must switch to the cost before GST once a supplier GSTIN is typed (input GST
    claimed back): app.js re-works the lines when s_gstin changes; a suggested price is selected on focus."""
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'form.querySelector("[name=s_gstin]")' in js and "itc = now" in js
    assert 'classList.contains("sugg")' in js


def test_web_reminder_without_upi_points_to_settings_not_a_bot_command(web, fake_wa, db):
    from conftest import NOW

    from app.engines import credit
    from app.models import Business, Contact

    b = db.scalar(select(Business).where(Business.owner_wa_id == OWNER))
    b.upi_vpa = None
    c = credit.create_contact(db, b, "Ramesh", "919876543210", opt_in_source="owner", at=NOW)
    credit.add_entry(db, b, c, "credit", 50000, at=NOW)
    db.commit()
    login(web, fake_wa, OWNER)
    r = web.post(f"/app/customers/{c.id}/remind", data={"csrf": page_csrf(web, f"/app/customers/{c.id}")})
    assert "Shop settings" in r.text and "*upi" not in r.text
    assert db.scalar(select(Contact).where(Contact.id == c.id)) is not None


def test_spoken_unit_after_the_name_is_not_an_item():
    from app.engines import spoken

    names = ["Cement 50kg", "Gas R32 40kg Cylinder"]
    got = [(ln.name, ln.qty, ln.said_unit) for ln in spoken.parse("2 cement bag", names).lines]
    assert got == [("Cement 50kg", "2", "bag")]  # before: a second line "1 × bag"
    got = [(ln.name, ln.qty, ln.said_unit) for ln in spoken.parse("gas 5 kg", names).lines]
    assert got == [("Gas R32 40kg Cylinder", "5", "kg")]


def test_voice_gas_5_kg_is_a_bill_for_5_kg_at_the_kg_price(web, fake_wa, db):
    """Before: "gas 5 kg" made a bill line for 5 whole cylinders at the cylinder price."""
    from test_voice import _say

    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _buy_gas(web, sell="45000")  # ₹45,000 a 40 kg cylinder with GST
    r = _say(web, "R32 5 kg")
    assert r.status_code == 200 and 'name="sunit0"' in r.text
    assert re.search(r'<option value="alt" selected\s*>kg</option>', r.text)
    gas = db.scalar(select(stock.Item).where(stock.Item.business_id == b.id, stock.Item.name == GAS))
    per_kg = f"{gas.price_paise / 40 / 100:.2f}"
    assert 'value="5"' in r.text
    assert f'value="{per_kg}"' in r.text  # the price of a kg, not of a cylinder


def test_spoken_model_codes_stay_whole():
    """"R32 5 kg" was read as an item called "R" with qty 32."""
    from app.engines import spoken

    names = ["Refrigrnt R32 40Kg", "M10 Bolt", "Sugar 1kg"]
    assert [(ln.name, ln.qty, ln.said_unit) for ln in spoken.parse("R32 5 kg", names).lines] == [
        ("Refrigrnt R32 40Kg", "5", "kg")]
    assert [(ln.name, ln.qty) for ln in spoken.parse("M10 bolt 20", names).lines] == [("M10 Bolt", "20")]
    assert [(ln.name, ln.qty, ln.rate) for ln in spoken.parse("sugar 2 x45", names).lines] == [("Sugar 1kg", "2", "45")]


def test_assistant_price_says_before_gst_for_a_gst_shop(db):
    """The item list keeps ₹381.36 before GST for an item the owner sells at ₹450: the assistant said only ₹381.36."""
    import json as _json

    from conftest import NOW

    from app.agent.tools import Toolbox
    from app.models import Business, Item

    b = Business(owner_wa_id="919800000099", name="GST Shop", gstin="33ABCDE1234F1Z7", state_code="33",
                 gst_scheme="regular", onboarding_step="done")
    db.add(b)
    db.flush()
    db.add(Item(business_id=b.id, name="Cement 50kg", price_paise=38136, gst_bp=1800))
    db.commit()
    box = Toolbox(db, b, NOW)
    found = _json.loads(box.run("find_items", {"query": "cement"}))
    assert found["items"][0]["selling_price"] == "₹381.36 before GST (₹450 with GST)"
    box.run("draft_price_change", {"item": "Cement 50kg", "new_price": "400"})
    assert box.proposals[-1].data["with_gst_paise"] == 47200


def test_day_book_entries_stack_on_a_phone():
    """Each day-book entry was a flex row (number | narration | lines table | cancel): 530 px wide on a 412 px phone."""
    html = (TEMPLATES / "books_daybook.html").read_text(encoding="utf-8")
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert '<li class="stack">' in html and "ul.list li.stack{display:block}" in css


def test_purchase_voucher_cannot_be_cancelled_from_the_day_book(web, fake_wa, db):
    """Cancelling a purchase's voucher in the day book left the stock and the purchase bill as if it still stood."""
    from app.models import PurchaseBill, Voucher

    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _buy_gas(web, sell="45000")
    pb = db.scalar(select(PurchaseBill))
    page = web.get("/app/books/daybook").text
    assert f"/app/books/voucher/{pb.voucher_id}/cancel" not in page
    r = web.post(f"/app/books/voucher/{pb.voucher_id}/cancel", data={"csrf": page_csrf(web, "/app/books/daybook")})
    assert "cancel or edit it on the purchase bill" in r.text
    assert db.scalar(select(Voucher).where(Voucher.reverses_id == pb.voucher_id)) is None
    assert _gas_qty(db, b) == Decimal(3)


def test_staff_on_an_owner_page_gets_home_with_a_message(web, fake_wa, db):
    """Staff saw "Import from your old software" on More and got a raw {"detail": ...} page; now the link is owner
    only and a browser that still reaches an owner page lands on Home with the message."""
    from test_web import STAFF

    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    assert 'href="/app/import"' not in web.get("/app/more").text
    r = web.get("/app/import", headers={"accept": "text/html,application/xhtml+xml"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/app?msg=Only%20the%20shop%20owner")
    assert web.get("/app/import").status_code == 403  # API-style callers still get the status
