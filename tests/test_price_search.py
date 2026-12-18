"""Change prices: finding the items (founder: "Price Change is not able to search material ... not clear and user
friendly"). The words box uses the same item search as bills (short forms, other spellings, typos, brand words,
barcode, HSN), the matching items show live under the search before any price is typed, and "nothing found" is told
apart from "found, but no price would change"."""

from decimal import Decimal

from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import repricing
from app.engines.repricing import Rule, Which
from app.models import Item


def _item(db, b, name, price=100000, **kw):
    it = Item(business_id=b.id, name=name, unit="pcs", gst_bp=1800, price_paise=price, purchase_paise=80000, **kw)
    db.add(it)
    db.flush()
    return it


def _names(db, b, q):
    return [i.name for i in repricing.items(db, b, Which(q=q))]


def test_words_find_short_forms_spellings_and_codes(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    _item(db, b, "Stblzr 4KVA V-Guard")
    _item(db, b, "Stab 1KVA Microtek")
    _item(db, b, "Ckt Brkr 32A", hsn="8536", barcode="8901234567894")
    _item(db, b, "LED bulb 9W", brand="Philips")
    db.commit()
    assert set(_names(db, b, "stabilizer")) == {"Stblzr 4KVA V-Guard", "Stab 1KVA Microtek"}
    assert _names(db, b, "stabiliser 4 kva") == ["Stblzr 4KVA V-Guard"]
    assert _names(db, b, "circuit breaker") == ["Ckt Brkr 32A"]
    assert _names(db, b, "stab") and "LED bulb 9W" not in _names(db, b, "stab")
    assert _names(db, b, "philips") == ["LED bulb 9W"]
    assert _names(db, b, "8536") == ["Ckt Brkr 32A"]
    assert _names(db, b, "8901234567894") == ["Ckt Brkr 32A"]
    assert _names(db, b, "bulb") == ["LED bulb 9W"]
    assert len(_names(db, b, "")) == 4
    ch = repricing.preview(db, b, Which(q="stabilizer"), Rule("sale", "up_pct", Decimal(10)))
    assert len(ch) == 2


def test_page_lists_matches_live_and_explains_nothing(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    _item(db, b, "Stblzr 4KVA V-Guard")
    _item(db, b, "Fan 1200mm", price=None)
    db.commit()
    page = web.get("/app/prices").text
    assert "1. Find the items" in page and "All 2 items will change" in page and "data-live" in page
    page = web.get("/app/prices?q=stabilizer").text
    assert "1 items found" in page and "Stblzr 4KVA V-Guard" in page and "Fan 1200mm" not in page
    assert 'name="q" value="stabilizer" form="rpform"' in page
    assert "No item found" in web.get("/app/prices?q=zzzz").text
    tok = page_csrf(web, "/app/prices")
    form = {"csrf": tok, "cat": "", "brand": "", "supplier": "", "field": "sale", "how": "up_pct", "value": "10",
            "rounding": "0", "step": "check"}
    r = web.post("/app/prices", data=form | {"q": "zzzz"})
    assert "No item found" in r.text
    r = web.post("/app/prices", data=form | {"q": "fan"})
    assert "none of their prices would change" in r.text
    r = web.post("/app/prices", data=form | {"q": "stabilizer"})
    it = db.scalar(select(Item).where(Item.name.like("Stblzr%")))
    assert "Check the new prices" in r.text and f'name="on{it.id}"' in r.text
