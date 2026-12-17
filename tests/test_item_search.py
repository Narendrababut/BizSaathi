"""Item search on the bill and purchase forms (founder: "searching items is slow; a shop with 10,000 items must be fast;
I say stabilizer and it isn't found; some items are saved in short forms"). engines/item_search.py matches short
forms, other spellings, Hindi/Tamil/Telugu sounds and typos; /app/items/find sends only the items found, so the
forms no longer carry the whole item list."""

import time

import pytest
from sqlalchemy import func, select
from test_voice import _say
from test_web import OTHER, OWNER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import item_search, spoken
from app.models import Bill, Item, StaffUser
from app.scripts import seed_items

SHOP = ["Stblzr 4KVA V-Guard", "Stab 1KVA Microtek", "Voltage Stabilizer 5KVA Usha", "Ckt Brkr 32A Havells",
        "Ext Brd 4 socket Anchor", "LED Bulb 9W Philips", "Cement bag", "Wall putty 40kg", "Refrigerant Gas R32"]


def _names(q, names=SHOP, limit=5):
    return [h.name for h in item_search.Index([(n, x, None, None) for n, x in enumerate(names)]).search(q, limit)]


# ---------------- pure: what fits what ----------------

@pytest.mark.parametrize("asked", [
    "stabilizer", "Stabilizer", "stabiliser", "stablizer", "stabilzer", "stblzr", "stab", "stabi",
    "स्टेबलाइजर", "स्टेबलाइज़र", "ஸ்டெபிலைசர்", "స్టెబిలైజర్",
])
def test_every_way_of_saying_stabilizer_finds_all_three(asked):
    assert set(_names(asked)[:3]) == {"Stblzr 4KVA V-Guard", "Stab 1KVA Microtek", "Voltage Stabilizer 5KVA Usha"}


@pytest.mark.parametrize("asked,first", [
    ("stabilizer 4kva", "Stblzr 4KVA V-Guard"),
    ("stabiliser 5 kva", "Voltage Stabilizer 5KVA Usha"),
    ("microtek stabilizer", "Stab 1KVA Microtek"),
    ("circuit breaker", "Ckt Brkr 32A Havells"),
    ("ckt brkr 32", "Ckt Brkr 32A Havells"),
    ("extension board", "Ext Brd 4 socket Anchor"),
    ("bulb 9 w", "LED Bulb 9W Philips"),
    ("bulbs", "LED Bulb 9W Philips"),
    ("putty 40 kgs", "Wall putty 40kg"),
    ("r32", "Refrigerant Gas R32"),
    ("ceme", "Cement bag"),
])
def test_short_forms_spellings_and_sizes(asked, first):
    assert _names(asked)[0] == first


def test_sizes_never_cross_and_unknown_words_find_nothing():
    assert _names("stabilizer 3kva") == []  # 3 kVA is not 4 or 5 kVA
    assert _names("ramesh") == [] and _names("xyz") == []
    assert _names("") == [] and _names("   ") == []


def test_exact_name_first_then_closer_names():
    names = ["Stabilizer 4KVA Pro Max Digital", "Stabilizer 4KVA", "Stab 4KVA"]
    assert _names("stabilizer 4kva", names) == ["Stabilizer 4KVA", "Stabilizer 4KVA Pro Max Digital", "Stab 4KVA"]


def test_voice_match_is_sure_or_nothing():
    assert spoken.match_item(["stabiliser"], ["Stblzr 4KVA V-Guard", "Cement bag"]) == "Stblzr 4KVA V-Guard"
    assert spoken.match_item(["स्टेबलाइजर"], ["Stblzr 4KVA V-Guard", "Cement bag"]) == "Stblzr 4KVA V-Guard"
    assert spoken.match_item(["stabilizer"], SHOP) == ""  # three fit: the owner picks, nothing guessed
    assert spoken.match_item(["Ramesh"], SHOP) == ""
    sp = spoken.parse("stabilizer 2", SHOP)
    assert sp.lines[0].maybe and sp.goods and sp.listed and not sp.known


def test_ten_thousand_items_search_in_milliseconds():
    rows = [(n, x[0], x[5], x[6]) for n, x in enumerate(seed_items.names(10000))]
    idx = item_search.Index(rows)
    t = time.perf_counter()
    for q in ("stabilizer", "stblzr", "stabiliser 5kva", "स्टेबलाइजर", "ckt brkr", "led bulb 9w", "s"):
        assert idx.search(q), q
    assert (time.perf_counter() - t) / 7 < 0.05  # ~2 ms here; 50 ms even on a slow server


# ---------------- web: /app/items/find ----------------

def _shop(db, owner=OWNER, names=SHOP):
    b = biz(db, owner)
    for n, name in enumerate(names):
        db.add(Item(business_id=b.id, name=name, unit="pcs", price_paise=100000 + n * 100, cost_paise=80000,
                    opening_stock="3"))
    db.commit()
    return b


def test_find_sends_only_the_items_found(web, fake_wa, db):
    _shop(db)
    _shop(db, OTHER, ["Stabilizer other shop"])
    login(web, fake_wa, OWNER)
    r = web.get("/app/items/find", params={"q": "stabiliser"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    found = r.json()["items"]
    assert {d["name"] for d in found} == {"Stblzr 4KVA V-Guard", "Stab 1KVA Microtek", "Voltage Stabilizer 5KVA Usha"}
    d = found[0]
    assert d["stock"] == "3" and d["show"].startswith("₹") and d["price"] and d["unit"] == "pcs"
    assert "Stabilizer other shop" not in r.text  # another shop's items never come
    names_only = web.get("/app/items/find", params={"q": "stab", "for": "name"}).json()["items"]
    assert names_only and set(names_only[0]) == {"id", "name", "unit", "stock"}  # wanted list / places / count: no ₹


def test_staff_gets_no_cost(web, fake_wa, db):
    b = _shop(db)
    db.add(StaffUser(business_id=b.id, wa_id=STAFF, name="Raju"))
    db.commit()
    login(web, fake_wa, STAFF)
    found = web.get("/app/items/find", params={"q": "stab", "for": "purchase"}).json()["items"]
    assert found and all(d["cost"] == "" for d in found)


def test_forms_stay_small_with_ten_thousand_items(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    assert seed_items.seed(db, b, 10000) == 10000
    db.commit()
    for path in ("/app/bills/new", "/app/purchases/new"):
        web.get(path)
        t = time.perf_counter()
        r = web.get(path)
        took = time.perf_counter() - t
        assert r.status_code == 200 and len(r.content) < 200_000, path  # was 2 MB with every item in the page
        assert took < 1.0, (path, took)  # was 1.7 s for the sales bill
        assert 'data-find="/app/items/find' in r.text and "Stblzr" not in r.text
    web.get("/app/items/find", params={"q": "x"})  # first search builds the index
    t = time.perf_counter()
    found = web.get("/app/items/find", params={"q": "stblzr 4kva"}).json()["items"]
    assert time.perf_counter() - t < 0.5 and found and all("4KVA" in d["name"] for d in found)
    page = web.get("/app/items", params={"q": "stabilizer"}).text  # the item list's own search ranks the same way
    assert "Stblzr" in page and "Voltage Stabilizer" in page and "Stabiliser" in page
    assert page.index('<h3 class="it-cat">Stabilizer') < page.index('<h3 class="it-cat">Stabiliser')  # exact first


# ---------------- web: voice ----------------

def test_saying_stabilizer_finds_the_short_form_items(web, fake_wa, db):
    _shop(db)
    login(web, fake_wa, OWNER)
    # one word: the item list, searched the new way (before: "Didn't get that")
    r = _say(web, "stabilizer")
    assert r.headers["location"] == "/app/items?q=stabilizer"
    page = web.get(r.headers["location"]).text
    assert "Stblzr 4KVA V-Guard" in page and "Stab 1KVA Microtek" in page and "Ckt Brkr" not in page
    # with a quantity: a bill, the line offers the items that fit to tap
    r = _say(web, "stabilizer 2")
    assert r.status_code == 200 and 'name="item0"' in r.text and 'value="stabilizer"' in r.text
    assert 'data-pickname="Stblzr 4KVA V-Guard"' in r.text and 'data-pickname="Stab 1KVA Microtek"' in r.text
    # one sure item: put on the line straight away
    r = _say(web, "stabilizer 4kva 2")
    assert 'value="Stblzr 4KVA V-Guard"' in r.text
    r = _say(web, "2 circuit breaker")
    assert 'value="Ckt Brkr 32A Havells"' in r.text
    assert db.scalar(select(func.count(Bill.id))) == 0  # voice never saves


def test_picked_name_is_saved_as_the_item(web, fake_wa, db):
    _shop(db)
    login(web, fake_wa, OWNER)
    r = web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "contact_id": "walkin",
                                         "pay": "cash", "item0": "Stab 1KVA Microtek", "qty0": "1", "rate0": "1800"})
    assert r.status_code in (200, 303)
    db.expire_all()
    assert db.scalar(select(Bill).order_by(Bill.id.desc())).items[0]["name"] == "Stab 1KVA Microtek"
