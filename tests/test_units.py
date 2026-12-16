"""A second selling unit: a 40 kg refrigerant cylinder bought per cylinder, sold per kg, whole, or both. Margin is
compared in one unit, stock converts, and the bill form starts in the unit the shop usually sells it in."""

from decimal import Decimal

from sqlalchemy import select
from test_flow import OWNER
from test_purchase_e2e import _item, _post
from test_purchases import _web_shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import pricing, stock, units
from app.models import Bill, Item, StockBatch
from app.web import lines

GAS = "Refrigrnt R32 40Kg"


def test_guess_from_the_name():
    assert units.guess(GAS) == ("kg", Decimal(40))
    assert units.guess("Asian Paints Apex 20 L") == ("ltr", Decimal(20))
    assert units.guess("FR Wire 1.5 sqmm 90 m") == ("m", Decimal(90))
    assert units.guess("Cement 50kg", "kg") is None  # already bought per kg
    assert units.guess("Bulb 9W") is None and units.guess("Pipe 1 m") is None
    assert units.guess("R-22 13.6kg") == ("kg", Decimal("13.6"))
    assert units.to_base(Decimal(10), "40") == Decimal("0.25")
    assert units.per_alt(4153600, Decimal(40)) == 103840
    assert units.looks_per_alt(125000, 4153600, Decimal(40))  # ₹1,250 typed against ₹41,536 a cylinder
    assert not units.looks_per_alt(4500000, 4153600, Decimal(40))
    assert not units.looks_per_alt(100, 4153600, Decimal(40))  # nonsense, not per kg either


def _buy_gas(web, sell="1250", doc_no="P-1", **extra):
    ln = {"item": GAS, "qty": "3", "rate": "41536", "gst": "18", "sell": sell} | extra
    return _post(web, [ln], doc_no=doc_no, mode="incl")


def test_purchase_price_per_kg_is_not_a_loss_and_is_kept_per_kg(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _buy_gas(web)
    assert "Saved in the books" in r.text
    gas = _item(db, b, GAS)
    assert (gas.alt_unit, gas.alt_per) == ("kg", "40")
    assert gas.alt_price_paise == pricing.stored_sell(125000, 1800, b)  # ₹1,250 with GST, kept before GST
    assert not gas.price_paise or gas.price_paise > 3000000  # the cylinder's price is not ₹1,250
    batch = db.scalar(select(StockBatch).where(StockBatch.item_id == gas.id))
    assert batch.sell_alt_paise == gas.alt_price_paise
    # the form works out profit per kg on the cost per kg (₹41,536 / 40), never a 97 % loss per cylinder
    rows = lines.rows_view([{"name": GAS, "qty": "3", "rate": "41536", "gst": "18", "sell": "1250"}], [gas],
                           taxed=True, incl=True, t=lambda k, **kw: k + str(sorted(kw.items())), itc=True,
                           sell_tax=True)
    r0 = rows[0]
    assert r0["sell"] == "" and r0["sella"] == "1250" and not r0.get("loss")
    assert "ln_profit_alt" in r0["margin_alt"] and "kg" in r0["margin_alt"]


def test_sell_per_kg_takes_part_of_a_cylinder_and_usual_unit_is_learned(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _buy_gas(web, sell="45000")  # a price per cylinder this time
    gas = _item(db, b, GAS)
    assert gas.alt_unit == "kg" and gas.alt_price_paise is None
    form = web.get("/app/bills/new").text
    assert 'name="sunit0"' in form
    found = web.get("/app/items/find", params={"q": GAS}).json()["items"][0]
    assert found["name"] == GAS and found["alt"] == "kg" and found["per"] == "40"
    for _ in range(3):
        web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "contact_id": "walkin",
                                         "pay": "cash", "item0": GAS, "qty0": "10", "rate0": "1100",
                                         "sunit0": "alt"})
    db.expire_all()
    bill = db.scalar(select(Bill).order_by(Bill.id.desc()))
    assert bill.items[0]["unit"] == "kg" and bill.items[0]["per"] == "40" and bill.items[0]["price_paise"] == 110000
    assert next(r.qty for r in stock.summary(db, b) if r.item.name == GAS) == Decimal("2.25")  # 3 - 3 x 0.25
    assert units.usual(db, b, [_item(db, b, GAS)]) == {gas.id: "alt"}
    # a whole cylinder
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "contact_id": "walkin",
                                     "pay": "cash", "item0": GAS, "qty0": "1", "rate0": "38000", "sunit0": "base"})
    assert next(r.qty for r in stock.summary(db, b) if r.item.name == GAS) == Decimal("1.25")
    assert units.usual(db, b, [_item(db, b, GAS)]) == {gas.id: "both"}  # 1 in 4 whole: both ways
    assert web.get("/app/items/find", params={"q": GAS}).json()["items"][0]["usual"] == "both"
    stock_page = web.get("/app/stock").text
    assert "= 50 kg" in stock_page
    # cancelling a per-kg bill puts the 0.25 cylinder back
    from conftest import NOW

    from app.engines import returns

    first = db.scalar(select(Bill).order_by(Bill.id))
    returns.cancel_bill(db, b, first, at=NOW)
    db.commit()
    assert next(r.qty for r in stock.summary(db, b) if r.item.name == GAS) == Decimal("1.5")


def test_usual_both_and_item_form(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Gas R22 13.6kg", "gst_rate": "18",
                                 "price": "9000", "unit": "cyl", "alt_unit": "kg", "alt_per": "13.6",
                                 "alt_price": "750"})
    it = _item(db, b, "Gas R22 13.6kg")
    assert (it.alt_unit, it.alt_per, it.alt_price_paise) == ("kg", "13.6", 75000)
    for unit in ("alt", "base", "alt", "base"):
        web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "contact_id": "walkin",
                                         "pay": "cash", "item0": it.name, "qty0": "1", "sunit0": unit})
    db.expire_all()
    bills = db.scalars(select(Bill).order_by(Bill.id)).all()
    assert [x.items[0]["price_paise"] for x in bills] == [75000, 900000, 75000, 900000]  # rate from the unit
    assert units.usual(db, b, [_item(db, b, it.name)]) == {it.id: "both"}
    # the owner says it has no second unit: no more guessing from the name
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "item_id": str(it.id), "name": it.name,
                                 "gst_rate": "18", "price": "9000", "unit": "cyl", "alt_unit": ""})
    it = _item(db, b, it.name)
    assert it.alt_unit == units.NONE and units.of(it) is None
    r = web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "item_id": str(it.id), "name": it.name,
                                     "gst_rate": "18", "alt_unit": "kg", "alt_per": "abc"})
    assert "how many of the second unit" in r.text


def test_items_without_second_unit_unchanged(db, web):
    from test_web import biz

    b = biz(db)
    it = Item(business_id=b.id, name="Hammer", gst_bp=0)
    db.add(it)
    db.flush()
    assert units.of(it) is None and units.usual(db, b, [it]) == {}


def test_containers_are_sold_whole():
    # founder: "Empty Cylinder 61kg MS R22" is one cylinder; only the gas inside a cylinder is sold per kg
    assert units.guess("Empty Cylinder 61kg MS R22") is None
    assert units.guess("Khali drum 200 ltr") is None
    assert units.guess("R22 cylinder 13.6kg", "ECH", "7311 00 20") is None  # HSN 7311 = steel gas containers
    assert units.guess(GAS, "ECH", "29034200") == ("kg", Decimal(40))  # refrigerant, HSN 2903: per kg
    assert units.of(Item(name="Empty Cylinder 61kg MS R22", unit="ECH", hsn="73110020")) is None


def test_existing_gas_item_in_the_stock_list_shows_per_kg(db):
    # the founder's screenshot: the item was already in the item list (unit ECH, HSN 29034200)
    gas = Item(business_id=1, name=GAS, unit="ECH", hsn="29034200", gst_bp=1800)
    cyl = Item(business_id=1, name="Empty Cylinder 61kg MS R22", unit="ECH", hsn="73110020", gst_bp=1800)
    rows = lines.rows_view([{"name": GAS, "qty": "3", "rate": "41536", "gst": "18", "sell": "1250", "hsn": "29034200"},
                            {"name": cyl.name, "qty": "4", "rate": "8260", "gst": "18", "sell": "9912"}],
                           [gas, cyl], taxed=True, incl=True, t=lambda k, **kw: k + str(sorted(kw.items())),
                           itc=True, sell_tax=True)
    assert rows[0]["alt_unit"] == "kg" and rows[0]["sella"] == "1250" and not rows[0].get("loss")
    assert "ln_profit_alt" in rows[0]["margin_alt"]
    assert rows[1]["alt_unit"] == "" and "ln_profit" in rows[1]["margin"]  # per cylinder, as before


def test_owner_says_not_sold_per_kg(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _buy_gas(web, sell="45000", noalt="1")
    assert "Saved in the books" in r.text
    gas = _item(db, b, GAS)
    assert gas.alt_unit == units.NONE and units.of(gas) is None  # never guessed again
    rows = lines.rows_view([{"name": GAS, "qty": "3", "rate": "41536", "gst": "18", "sell": "1250", "noalt": "1"}],
                           [], taxed=True, incl=True, t=lambda k, **kw: k, itc=True, sell_tax=True)
    assert rows[0]["sell"] == "1250" and not rows[0].get("sella")  # left where the owner typed it


def test_migrations_use_portable_boolean_defaults():
    # sa.text('0') on a Boolean column is refused by Postgres (staging): use sa.false() / sa.true()
    import pathlib
    import re
    for f in pathlib.Path(__file__).parents[1].joinpath("migrations", "versions").glob("*.py"):
        bad = re.findall(r"Boolean\(\)[^\n]*server_default=sa\.text\('[01]'\)", f.read_text())
        assert not bad, f.name
