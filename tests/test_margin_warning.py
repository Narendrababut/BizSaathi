"""A supplier's price rise cuts the margin below the shop's usual margin: the purchase line says so ("Margin dropped
from 20% to 9.1%") and offers the selling price that keeps the old margin, one tap away. Worked by hand: bought at
₹100 and sold at ₹120 before GST = 20%; the supplier now charges ₹110, so ₹120 is 9.1%; ₹110 + 20% = ₹132 before GST
= ₹155.76 with 18% GST -> rounded up to ₹156."""

from sqlalchemy import select
from test_flow import OWNER
from test_purchase_e2e import _post
from test_purchases import _web_shop
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

from app.engines import pricing
from app.models import Item, PurchaseBill


def test_margin_drop_worked_example():
    d = pricing.margin_drop(14160, 11000, 10000, 1800, True, 2000)
    assert (d.was_bp, d.now_bp, d.usual_bp, d.price) == (2000, 909, 2000, 15600)
    d = pricing.margin_drop(12000, 11000, 10000, 1800, False, 2000)  # prices kept before GST
    assert d.price == 13200


def test_no_warning_without_a_rise_or_while_the_margin_is_usual():
    assert pricing.margin_drop(14160, 10000, 10000, 1800, True, 2000) is None  # same cost
    assert pricing.margin_drop(14160, 9000, 10000, 1800, True, 2000) is None  # cheaper
    assert pricing.margin_drop(14160, 11000, None, 1800, True, 2000) is None  # never bought before
    assert pricing.margin_drop(15000, 10500, 10000, 0, False, 2000) is None  # 42.9% -> still above usual 20%
    assert pricing.margin_drop(None, 11000, 10000, 1800, True, 2000) is None  # no selling price yet


def test_price_never_above_mrp():
    d = pricing.margin_drop(14160, 11000, 10000, 1800, True, 2000, mrp=15000)
    assert d.price == 15000
    d = pricing.margin_drop(14160, 11000, 10000, 1800, True, 2000, mrp=14160)
    assert d.price is None  # already at the MRP: warn, nothing to raise to


def test_purchase_form_shows_the_warning_and_the_price(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [{"item": "Fan", "qty": "1", "rate": "100", "gst": "18", "sell": "141.60"}], doc_no="P-1")
    it = db.scalar(select(Item).where(Item.business_id == b.id, Item.name == "Fan"))
    assert it is not None
    # the next bill costs ₹110, Sell at stays ₹141.60 (a printed total far from ours shows the form again)
    r = _post(web, [{"item": "Fan", "qty": "1", "rate": "110", "gst": "18", "sell": "141.60"}], doc_no="P-2",
              written="500")
    page = r.text
    assert "margin dropped from 20% to 9.1%" in page and "(your usual 20%)" in page
    assert 'data-usesell data-price="156"' in page and "Use ₹156" in page
    db.expire_all()
    assert db.scalar(select(PurchaseBill).where(PurchaseBill.doc_no == "P-2")) is None  # nothing saved yet


def test_no_warning_on_the_first_purchase(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _post(web, [{"item": "Kettle", "qty": "1", "rate": "100", "gst": "18", "sell": "120"}], written="500")
    assert "<p data-mwarntext></p>" in r.text and "margin dropped from 20%" not in r.text
