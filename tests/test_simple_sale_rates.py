"""Simple rates on a sales bill (founder 2026-12-18: "Sales Bill after GST field should show properly for final price
of an item", "Rates on this bills can you make it simple", "After making bill page shows again all the items",
"Item master Category how it works for new category to add").

A GST bill's line is Qty, GST %, Price per piece with GST (what the customer pays) and Price before GST beside it;
the "Rates include GST" tick is gone (rates are always typed with GST). Discount, HSN and unit are folded. Rows that
come in with rates before GST (an older bill, a draft) are shown with GST. The page after Make bill folds the
bill's items. A category typed another way ("fans") joins the existing one ("Fans")."""

from sqlalchemy import select
from test_gst_inclusive import _bill, _shop
from test_web import biz, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.models import Item


def test_line_shows_price_with_gst_and_before_gst(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)
    page = web.get("/app/bills/new").text
    assert "Price per piece with GST" in page and "Price before GST" in page and 'name="ratex0"' in page
    assert 'type="checkbox" data-inclbox' not in page and "Rates include GST" not in page
    assert page.index('name="gst0"') < page.index('name="rate0"') < page.index('name="ratex0"')
    assert page.index('name="ratex0"') < page.index('name="disc_pct0"')  # discount folded below the prices
    assert "Discount, HSN, unit" in page


def test_price_typed_with_or_before_gst_bills_the_same(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)  # Fan at ₹100 before GST in the item list
    for extra in ({"incl": "1"}, {"incl": "1", "rate0": "118"}, {"incl": "1", "ratex0": "100"}):
        bill = _bill(web, db, **extra)
        assert (bill.total_paise, bill.taxable_paise, bill.cgst_paise) == (11800, 10000, 900), extra


def test_only_price_before_gst_typed_for_a_new_item(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)
    bill = _bill(web, db, item0="Wire", ratex0="2500", gst0="18", qty0="2", incl="1")
    assert (bill.total_paise, bill.taxable_paise) == (590000, 500000)


def test_rows_with_rates_before_gst_are_shown_with_gst(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)
    _bill(web, db, rate0="100", **{"qty0": "2"})  # an older bill typed before GST, no tick
    bill = _bill(web, db, rate0="100")
    page = web.get(f"/app/bills/{bill.id}/edit").text
    assert 'name="rate0" inputmode="decimal" value="118"' in page
    assert 'name="ratex0" inputmode="decimal" value="100"' in page
    assert "1 × ₹118 = ₹118 · GST ₹18 included" in page


def test_page_after_make_bill_folds_the_items(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)
    bill = _bill(web, db, incl="1")
    made = web.get(f"/app/bills/{bill.id}?made=1").text
    assert "data-billfold" in made and "Items on this bill: 1 (tap to see)" in made
    assert made.index("Next bill") < made.index("data-billfold")
    later = web.get(f"/app/bills/{bill.id}").text
    assert "data-billfold" not in later  # opened later from the list: the bill as before


def test_new_category_and_same_category_typed_another_way(web, fake_wa, db):
    _shop(web, fake_wa, db, incl=False)
    b = biz(db)
    form = web.get("/app/items/new").text
    assert "Type any name (like Fans) to start a category" in form
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items/new"), "name": "Ceiling fan", "gst_rate": "18",
                                 "category": "Fans"})
    form = web.get("/app/items/new").text
    assert 'data-cat="Fans"' in form and "type a new name to start a new category" in form
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items/new"), "name": "Table fan", "gst_rate": "18",
                                 "category": "  fans "})
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items/new"), "name": "Wire 1.5", "gst_rate": "18",
                                 "category": "Wires"})
    db.expire_all()
    cats = {i.name: i.category for i in db.scalars(select(Item).where(Item.business_id == b.id))}
    assert cats["Table fan"] == "Fans" and cats["Wire 1.5"] == "Wires"
