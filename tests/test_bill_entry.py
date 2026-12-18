"""Bill entry (founder request 2026-12-15): Bill type (purchase / sales), price per unit after discount, optional
MRP, a suggested selling price the owner reviews, less-used fields folded away, and lines that look like an item the
shop already has are matched to it instead of making a duplicate item."""

import re
from datetime import date

import supplier_doc as sd
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import TN, _shop
from test_purchases import _form_of, _upload, _web_shop
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit, doc_layout, doc_reader, matching, pricing, purchases, stock
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseIn
from app.models import Item, PurchaseBill
from app.web import lines

# ---------------- matching ----------------


def test_same_item_written_differently():
    have = ["Empty cylinder 61kg MS R22", "Havells Switch 6A", "Gas Can R134 400g"]
    assert matching.similar("EMPTY CYLINDER 61 KGS MS R-22", have) == matching.Match(have[0], True)
    assert matching.similar("Havells 6A switch", have).name == "Havells Switch 6A"
    assert matching.similar("Gas can R-134 400 gm", have).same
    close = matching.similar("Empty Cylindr 61kg MS R22", have)  # a typo: asked, not sure
    assert close.name == have[0] and not close.same


def test_different_sizes_or_models_never_match():
    have = ["Empty cylinder 61kg MS R22", "Havells Switch 6A"]
    assert matching.similar("Empty cylinder 45kg MS R22", have) is None
    assert matching.similar("Havells Switch 16A", have) is None
    assert matching.similar("Fan", have) is None
    assert matching.similar("havells switch 6a", have) is None  # exactly the item already: nothing to ask


def test_same_item_twice_on_one_bill():
    assert matching.repeats(["Fan 1", "Bulb", "fan-1"]) == {0, 2}


# ---------------- pricing ----------------


def test_price_per_unit_after_discount():
    n = pricing.net_of(LineIn("Coil", "5", 120000, gst_bp=1800, discount=("pct", 1000)))
    assert (n.unit, n.unit_tax) == (108000, 127440)
    n = pricing.net_of(LineIn("Coil", "4", 10000, gst_bp=1800, discount=("amt", 2000)))  # ₹20 off the line
    assert n.unit == 9500
    assert pricing.net_of(LineIn("x", "0", 100)) is None


def test_new_item_suggested_at_cost_plus_usual_margin_capped_at_mrp(db):
    b = _shop(db, "regular")
    p = pricing.Pricer(db, b)
    net = pricing.net_of(LineIn("Coil", "5", 120000, gst_bp=1800, discount=("pct", 1000)))
    s = p.suggest("Copper Coil", net, 1800)
    assert (s.paise, s.source) == (129600, "markup")  # 1,080 + 20 %
    capped = p.suggest("Copper Coil", net, 1800, mrp_paise=141600)  # MRP 1,416 incl. GST = 1,200 before GST
    assert capped.paise == 120000 and capped.capped
    b.prices_incl_gst = True  # the shop types GST-inclusive prices: suggestion includes GST, MRP is the cap
    p = pricing.Pricer(db, b)
    assert p.suggest("Copper Coil", net, 1800).paise == 152900  # 1,296 x 1.18 = 1,529.28
    assert p.suggest("Copper Coil", net, 1800, mrp_paise=141600).paise == 141600


def test_usual_margin_comes_from_the_item_list(db):
    b = _shop(db, "regular")
    for n, (sale, cost) in enumerate([(13000, 10000), (2600, 2000), (6500, 5000), (1, None)]):
        db.add(Item(business_id=b.id, name=f"Item {n}", price_paise=sale, purchase_paise=cost))
    db.flush()
    assert pricing.usual_margin_bp(db, b) == 3000


def test_known_item_keeps_last_bill_price_and_margin_when_cost_rises(db):
    b = _shop(db, "regular")
    stock.add_new_items(db, b, [LineIn("Havells Switch 6A", "20", 4500, "8536", "pcs", 1800)], NOW)
    purchases.record(db, b, PurchaseIn("purchase", "TN Supplier", "P1", date(2026, 12, 9),
                                       [LineIn("Havells Switch 6A", "20", 4500, "8536", "pcs", 1800)],
                                       supplier_gstin=TN), at=NOW)
    c = credit.create_contact(db, b, "Ramesh")
    bills.create_invoice(db, b, c, [LineIn("havells switch 6a", "2", 6000, "8536", "pcs", 1800)], paid=False, at=NOW)
    p = pricing.Pricer(db, b)
    same = pricing.net_of(LineIn("Havells Switch 6A", "10", 4500, gst_bp=1800))
    assert (p.suggest("Havells Switch 6A", same, 1800).paise, p.suggest("Havells Switch 6A", same, 1800).source) == (
        6000, "last_bill")
    dearer = pricing.net_of(LineIn("Havells Switch 6A", "10", 5400, gst_bp=1800))  # cost up 20 %
    s = p.suggest("Havells Switch 6A", dearer, 1800)
    assert (s.paise, s.source, s.old_paise) == (7200, "margin", 6000)


# ---------------- web ----------------


def test_purchase_form_shows_net_rate_and_suggested_price_then_saves_it(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    html = _upload(web, sd.pdf(sd.text_invoice())).text
    assert "Purchase bill" in html and "/app/bills/new" not in html  # no sales/purchase switch (2026-12-18)
    assert "Purchase price per piece: ₹1,274.40 with GST · ₹1,080 before GST" in html  # Copper Coil: 1,200 less 10 %
    # selling price shown with GST: 1,080 + 20 % = 1,296 before GST, 1,529 with GST (rupee)
    assert 'name="sell0"' in html and 'value="1529"' in html and "suggested: cost + 20%" in html
    assert "Profit ₹215.76 per piece (20%)" in html and "= 5 × ₹1,274.40" in html
    assert 'name="ltot0"' in html and 'value="6372"' in html  # line total field
    assert 'name="mrp0"' in html and "MRP (₹, optional)" in html
    assert '<details class="ln-more">' in html and "Supplier GSTIN, address, reference" in html
    form = _form_of(html)
    form["sell1"], form["mrp1"] = "450", "500"
    r = web.post("/app/purchases", data=form)
    assert "selling prices saved" in r.text
    db.expire_all()
    items = {i.name: i for i in db.scalars(select(Item).where(Item.business_id == b.id))}
    assert items["Copper Coil 9mm Soft"].price_paise == 129576  # 1,529 with GST, kept before GST like the shop's
    assert (items["Wall Bracket 40kg Steel"].price_paise, items["Wall Bracket 40kg Steel"].mrp_paise) == (38136, 50000)
    # the next bill of the same supplier suggests the price the owner saved
    again = _upload(web, sd.pdf(sd.text_invoice().replace("AC26INV0042", "AC26INV0043"))).text
    assert "your item list price ₹381.36" in again


def test_purchase_line_like_an_existing_item_is_asked_then_joins_it(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Copper coil 9 mm soft",
                                 "gst_rate": "18", "price": "1400", "opening": "2"})
    form = _form_of(_upload(web, sd.pdf(sd.text_invoice())).text)
    r = web.post("/app/purchases", data=form)
    assert "look like items you already have" in r.text and 'name="match0"' in r.text
    assert "Yes, same as “Copper coil 9 mm soft”" in r.text
    assert db.scalar(select(PurchaseBill)) is None  # nothing saved before the owner answers
    form["match0"] = "Copper coil 9 mm soft"
    r = web.post("/app/purchases", data=form)
    assert "Saved in the books" in r.text
    db.expire_all()
    names = [i.name for i in db.scalars(select(Item).where(Item.business_id == b.id))]
    assert "Copper Coil 9mm Soft" not in names and names.count("Copper coil 9 mm soft") == 1
    coil = next(r for r in stock.summary(db, b) if r.item.name == "Copper coil 9 mm soft")
    assert coil.qty == 7  # 2 opening + 5 bought


def test_owner_can_keep_a_similar_line_as_a_new_item(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Copper coil 9 mm soft",
                                 "gst_rate": "18"})
    form = _form_of(_upload(web, sd.pdf(sd.text_invoice())).text) | {"match0": ""}
    assert "Saved in the books" in web.post("/app/purchases", data=form).text
    db.expire_all()
    names = {i.name for i in db.scalars(select(Item).where(Item.business_id == b.id))}
    assert {"Copper coil 9 mm soft", "Copper Coil 9mm Soft"} <= names


def test_sales_bill_line_like_an_item_is_asked_first(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "LED Bulb 9W", "gst_rate": "12",
                                 "price": "120", "opening": "10"})
    data = {"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ramesh", "pay": "credit",
            "item0": "Led bulb 9 watt", "qty0": "2", "rate0": "120"}
    r = web.post("/app/bills/new", data=data)
    assert "look like items you already have" in r.text and "LED Bulb 9W" in r.text
    web.post("/app/bills/new", data=data | {"match0": "LED Bulb 9W"})
    db.expire_all()
    row = next(r for r in stock.summary(db, biz(db)) if r.item.name == "LED Bulb 9W")
    assert row.qty == 8


def test_item_list_refuses_the_same_item_twice(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/items")
    web.post("/app/items", data={"csrf": csrf, "name": "Empty cylinder 61kg MS R22", "gst_rate": "18"})
    r = web.post("/app/items", data={"csrf": csrf, "name": "EMPTY CYLINDER 61 KG MS R-22", "gst_rate": "18"})
    assert "You already have this item as “Empty cylinder 61kg MS R22”" in r.text
    assert len(db.scalars(select(Item)).all()) == 1


def test_bill_type_on_the_upload_page_decides_the_form(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    page = web.get("/app/bills/photo").text
    assert 'name="bill_type"' in page and "Purchase bill" in page
    doc = sd.pdf(sd.text_invoice())
    csrf = page_csrf(web, "/app/bills/photo")
    r = web.post("/app/bills/photo", data={"csrf": csrf, "bill_type": "purchase"},
                 files={"photo": ("invoice.pdf", doc, "application/pdf")})
    assert 'action="/app/purchases"' in r.text
    r = web.post("/app/purchases/upload", data={"csrf": csrf, "bill_type": "sales"},
                 files={"photo": ("invoice.pdf", doc, "application/pdf")})
    assert 'action="/app/bills/new"' in r.text and "You picked Sales bill" in r.text


# ---------------- four discount columns, HSN over two rows (founder's supplier, 2026-12-15) ----------------


def _read_4disc(layout=None):
    text = doc_reader.pdf_text(sd.pdf(sd.text_invoice_4disc()))
    return doc_reader.read(text, "text", sd.BUYER_GSTIN, "", sd.BUYER, layout_for=(lambda g, n: layout) if layout
                           else None, purchase=True)


EXPECTED_4DISC = [("25.00", "5308.00", "23950.00", "90328910"), ("10.00", "3454.80", "11548.00", "90328910"),
                  ("10.00", "1636.00", "1560.00", "85044040")]


def test_four_discount_columns_read_with_total_discount_hsn_and_gst():
    r = _read_4disc()
    assert [(i["qty"], i["rate"], i["discount"], i["hsn"]) for i in r["items"]] == EXPECTED_4DISC
    assert {i["gst_rate"] for i in r["items"]} == {"18"} and r["items"][0]["code"] == "39121041SD00167"


def test_layout_learned_from_a_bill_without_discounts_does_not_drop_them():
    """The same supplier's credit note had no discount and one line: the layout learned from it misses the
    discount and the HSN printed over two rows. The general reader's lines add up to the printed total, so they win."""
    cn = sd.text_credit_note()
    layout = doc_layout.learn(cn, [{"qty": "2", "rate": "350", "name": "Wall Bracket 40kg Steel", "unit": "NOS",
                                    "gst": "18"}])
    assert layout is not None
    r = _read_4disc(layout)
    assert [(i["qty"], i["rate"], i["discount"], i["hsn"]) for i in r["items"]] == EXPECTED_4DISC


def test_purchase_form_shows_per_unit_before_and_after_gst_and_bill_totals(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    html = _upload(web, sd.pdf(sd.text_invoice_4disc())).text
    assert "Purchase price per piece: ₹5,133 with GST · ₹4,350 before GST" in html  # 1,08,750 / 25
    assert "Purchase price per piece: ₹2,714 with GST · ₹2,300 before GST" in html  # 23,000 / 10
    assert "Discount ₹23,950 (18.05%) · Taxable ₹1,08,750 · CGST ₹9,787.50 · SGST ₹9,787.50 · Line total ₹1,28,325" \
        in html
    assert "Bill totals" in html and "Matches the printed total." in html


# ---------------- rates before GST / including GST / MRP less discount ----------------

def _one_line(form: dict, **line) -> dict:
    fields = r"(item|qty|rate|disc|disc_pct|disc_amt|gst|hsn|unit|code|vname|sell|mrp|match|cost|ltot)(_was)?\d+$"
    form = {k: v for k, v in form.items() if not re.match(fields, k)}
    form.pop("written", None)
    return form | {f"{k}0": v for k, v in line.items()}


def test_purchase_form_has_rate_modes_and_shows_rate_before_discount(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    html = _upload(web, sd.pdf(sd.text_invoice())).text
    assert "Rates on this bill are" in html and "Before GST (GST added on top)" in html
    assert "MRP, discount given on MRP" in html and "Basic rate per piece ₹ (before discount and GST)" in html
    assert "Before discount: ₹1,200 per unit before GST · ₹1,416 with GST" in html  # Copper Coil, 10 % off
    first = html.split('name="item0"')[1].split('<details class="ln-more">')[0]  # line 1 above its details
    assert 'name="gst0"' in first and 'name="qty0"' in first and 'name="cost0"' in first and 'name="sell0"' in first
    assert 'name="rate0"' not in first and 'name="mrp0"' not in first and 'name="disc_pct0"' not in first


def test_purchase_rates_including_gst(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    form = _one_line(_form_of(_upload(web, sd.pdf(sd.text_invoice())).text), item="Stabiliser 4kVA", qty="25",
                     rate="5133", disc="", gst="18", sell="")
    form["price_mode"] = "incl"
    assert "Saved in the books" in web.post("/app/purchases", data=form).text
    pb = db.scalar(select(PurchaseBill))
    assert (pb.taxable_paise, pb.total_paise) == (10875000, 12832500)  # 25 x 4,350 + GST = 25 x 5,133


def test_purchase_mrp_less_discount_keeps_the_mrp(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    form = _one_line(_form_of(_upload(web, sd.pdf(sd.text_invoice())).text), item="Ceiling Fan 1200mm", qty="2",
                     rate="6000", disc="10%", gst="18", sell="5900")
    form |= {"price_mode": "mrp", "set_prices": "1"}
    r = web.post("/app/purchases", data=form)
    assert "Saved in the books" in r.text
    pb = db.scalar(select(PurchaseBill))
    assert pb.total_paise == 1080000  # 2 x (6,000 less 10 %), GST inside
    db.expire_all()
    fan = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == "Ceiling Fan 1200mm"))
    assert (fan.mrp_paise, fan.price_paise) == (600000, 500000)  # 5,900 with GST shown = 5,000 kept before GST


def test_discount_has_percent_and_rupee_fields_and_sell_note_names_the_cost(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    html = _upload(web, sd.pdf(sd.text_invoice_4disc())).text
    assert 'name="disc_amt0"' in html and 'value="23950.00"' in html  # the bill's rupee discount, as printed
    assert 'name="disc_pct0"' in html and 'placeholder="18.05"' in html  # the same as a %, greyed
    assert "Discount %" in html and "Discount ₹ (whole line)" in html
    assert "cost ₹4,350 before GST (GST credit claimed)" in html  # suggestion says which cost it used
    # a typed % wins over the rupee amount
    data = lines.merge_disc({"disc_pct0": "10", "disc_amt0": "500", "disc_amt1": "50"})
    assert (data["disc0"], data["disc1"]) == ("10%", "50")


def test_purchase_rate_sets_the_discount_and_profit_is_on_cost():
    godrej = LineIn("Stabiliser 4kVA", "25", 530800, gst_bp=1800, discount=("amt", 2395000))
    assert pricing.line_for_cost(godrej, 513300) == (530800, 2395000)  # 25 x 5,133 with GST
    assert pricing.line_for_cost(godrej, 519200) == (530800, 2270000)  # costs more: less discount
    assert pricing.line_for_cost(godrej, 435000, cost_incl=False) == (530800, 2395000)  # before GST
    assert pricing.line_for_cost(godrej, 708000) == (600000, None)  # above the basic rate: the rate
    incl = LineIn("Stabiliser 4kVA", "25", 513300, gst_bp=1800, incl=True)
    assert pricing.line_for_cost(incl, 513300) == (513300, None)  # as typed
    m = pricing.margin_of(520000, 435000, 1800, sell_incl=False)
    assert (m.paise, m.bp) == (85000, 1954)
    assert pricing.margin_of(613600, 435000, 1800, sell_incl=True).paise == 85000  # GST in the price backed out
    assert pricing.margin_of(400000, 435000, 1800, sell_incl=False).paise == -35000
    assert pricing.margin_of(None, 435000, 1800, sell_incl=False) is None


def test_purchase_line_top_fields_and_rate_saved_as_the_items_cost(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    html = _upload(web, sd.pdf(sd.text_invoice_4disc())).text
    assert "Purchase rate per piece incl. GST ₹" in html and "Selling price per piece incl. GST ₹" in html
    assert 'name="cost0"' in html and 'value="5133"' in html  # (25 x 5,308 less 23,950) / 25 + 18 % GST
    assert 'name="ltot0"' in html and 'value="128325"' in html and "Line total incl. GST ₹" in html
    assert "Profit ₹" in html and "Rate before discount, discount, MRP, HSN" in html
    form = _form_of(html)
    assert (form["cost0"], form["cost_was0"]) == ("5133", "5133")
    form |= {"cost0": "5192", "add_items": "1", "accept_diff": "1", "doc_date": "2026-12-08"}  # rate changed
    r = web.post("/app/purchases", data=form)
    assert "Saved in the books" in r.text
    pb = db.scalar(select(PurchaseBill))
    assert pb.lines[0]["taxable_paise"] == 11000000 and pb.lines[0]["discount_paise"] == 2270000
    db.expire_all()
    item = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == pb.lines[0]["name"]))
    assert (item.cost_paise, item.cost_incl_gst) == (440000, False)  # GST claimed back: cost before GST
    assert "₹4,400" in web.get("/app/items").text


def test_unchanged_purchase_rate_leaves_the_typed_discount():
    form = {"item0": "Fan", "qty0": "2", "rate0": "1000", "disc0": "10%", "gst0": "18", "cost0": "1062",
            "cost_was0": "1062"}
    assert lines.apply_costs(dict(form, disc0="20%"), incl=False)["disc0"] == "20%"  # rate edited, no JS
    assert lines.apply_costs(dict(form, cost_was0=""), incl=False)["disc0"] == "10%"  # same as worked out
    got = lines.apply_costs(dict(form, cost0="1003"), incl=False)  # 850 + 18 %
    assert (got["rate0"], got["disc0"], got["disc_amt0"]) == ("1000", "300", "300")


def test_changed_line_total_works_the_discount_back():
    form = {"item0": "Fan", "qty0": "2", "rate0": "1000", "disc0": "10%", "gst0": "18", "cost0": "1062",
            "cost_was0": "1062", "ltot0": "2124", "ltot_was0": "2124"}
    assert lines.apply_costs(dict(form), incl=False)["disc0"] == "10%"  # nothing changed
    got = lines.apply_costs(dict(form, ltot0="2006"), incl=False)  # 2 x 850 + 18 %
    assert (got["rate0"], got["disc0"]) == ("1000", "300")
    got = lines.apply_costs(dict(form, ltot0="2006", cost0="1050"), incl=False)  # the total wins over the rate
    assert got["disc0"] == "300"
    godrej = LineIn("Stabiliser 4kVA", "25", 530800, gst_bp=1800, discount=("amt", 2395000))
    assert pricing.line_for_total(godrej, 12980000) == (530800, 2270000)  # ₹1,29,800 with GST
