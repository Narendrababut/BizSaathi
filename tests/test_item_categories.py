"""Founder (2026-12-19): "Category for item master: how it shall display or filter, or how to include a new category";
"Category for expenses can be shown in a better UI". Items page = category chips with counts (filter in one tap),
/app/items/categories = add (before any item is in it), rename / merge, remove (items stay, without a category).
Expense page = category tiles with a picture, most used first; a tap on a category's bar lists only its expenses."""

from sqlalchemy import select
from test_expenses import _add as _add_expense
from test_flow import OWNER
from test_purchase_edit_items import _add_item
from test_purchases import _web_shop
from test_web import STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import categories
from app.models import Item


def _post(web, path, **data):
    return web.post(path, data={"csrf": page_csrf(web, "/app/items/categories")} | data, follow_redirects=False)


def test_items_page_has_category_chips_with_counts(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    _add_item(web, name="Ceiling Fan 1200mm", category="Fans", price="2500")
    _add_item(web, name="Table Fan", category="fans", price="1500")  # same category typed another way
    _add_item(web, name="Wire 1.5 sq mm", category="Wires", price="1800")
    _add_item(web, name="Tester", price="50")
    html = web.get("/app/items").text
    assert 'class="chips catchips"' in html
    assert 'href="/app/items?cat=Fans"' in html and 'Fans <span class="n">2</span>' in html
    assert 'Wires <span class="n">1</span>' in html and 'No category <span class="n">1</span>' in html
    assert 'All <span class="n">4</span>' in html and 'href="/app/items/categories"' in html
    assert '<select id="cat"' not in html  # chips replace the dropdown
    fans = web.get("/app/items?cat=Fans").text
    assert "Table Fan" in fans and "Wire 1.5" not in fans and 'class="on" href="/app/items?cat=Fans"' in fans
    assert 'href="/app/items/new?cat=Fans"' in fans  # Add item from a category starts in it
    assert 'value="Fans"' in web.get("/app/items/new?cat=fans").text


def test_add_rename_merge_and_remove_categories(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _add_item(web, name="Ceiling Fan", category="Fans", price="2500")
    _add_item(web, name="Exhaust Fan", category="Exhaust", price="900")
    _add_item(web, name="Wire", category="Wires", price="1800")
    assert _post(web, "/app/items/categories", name="  Stabilisers ").status_code == 303
    db.expire_all()
    assert [(c.name, c.items) for c in categories.all_of(db, b)] == [
        ("Exhaust", 1), ("Fans", 1), ("Stabilisers", 0), ("Wires", 1)]
    page = web.get("/app/items/categories").text
    assert "Stabilisers" in page and "No items yet" in page and "Rename or remove" in page
    assert 'Stabilisers <span class="n">0</span>' in web.get("/app/items").text  # an empty one is a chip too
    assert "No items in Stabilisers yet" in web.get("/app/items?cat=Stabilisers").text
    assert 'data-cat="Stabilisers"' in web.get("/app/items/new").text  # and offered on the item form
    r = _post(web, "/app/items/categories", name="fans")
    assert "/app/items/categories" in r.headers["location"]
    assert "already there" in web.get(r.headers["location"]).text
    _post(web, "/app/items/categories/rename", old="Exhaust", new="fans")  # merge into Fans
    db.expire_all()
    assert {i.name: i.category for i in db.scalars(select(Item))} == {
        "Ceiling Fan": "Fans", "Exhaust Fan": "Fans", "Wire": "Wires"}
    _post(web, "/app/items/categories/rename", old="Stabilisers", new="Stabilizers")  # empty one keeps its place
    _post(web, "/app/items/categories/remove", name="Wires")
    db.expire_all()
    assert db.scalar(select(Item).where(Item.name == "Wire")).category is None
    assert [(c.name, c.items) for c in categories.all_of(db, b)] == [("Fans", 2), ("Stabilizers", 0)]
    assert "1 items have no category" in web.get("/app/items/categories").text or \
        "1 item has no category" in web.get("/app/items/categories").text


def test_typing_an_empty_category_on_an_item_uses_its_spelling(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, "/app/items/categories", name="LED Lights")
    _add_item(web, name="Bulb 9W", category="led lights", price="99")
    db.expire_all()
    assert db.scalar(select(Item).where(Item.name == "Bulb 9W")).category == "LED Lights"
    assert [(c.name, c.items) for c in categories.all_of(db, b)] == [("LED Lights", 1)]


def test_bulk_set_category_joins_the_existing_spelling(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    _add_item(web, name="Ceiling Fan", category="Fans", price="2500")
    _add_item(web, name="Pedestal Fan", price="2000")
    pid = db.scalar(select(Item.id).where(Item.name == "Pedestal Fan"))
    assert 'data-catpick="bk-cat"' in web.get("/app/items").text
    web.post("/app/items/bulk", data={"csrf": page_csrf(web, "/app/items"), "action": "category",
                                      "category": "FANS", "ids": str(pid)})
    db.expire_all()
    assert db.get(Item, pid).category == "Fans"


def test_categories_page_is_owner_only(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _add_item(web, name="Ceiling Fan", category="Fans", price="2500")
    web.post("/app/staff", data={"csrf": page_csrf(web, "/app/staff"), "name": "Ravi", "phone": STAFF})
    web.post("/app/logout", data={"csrf": page_csrf(web, "/app")})
    login(web, fake_wa, STAFF)
    items = web.get("/app/items").text
    assert 'Fans <span class="n">1</span>' in items and "/app/items/categories" not in items  # staff filter only
    r = web.get("/app/items/categories", follow_redirects=False)
    assert r.status_code in (303, 403)
    assert biz(db).id == b.id


def test_expense_tiles_have_pictures_and_most_used_first(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    html = web.get("/app/expenses").text
    assert 'class="chips radio extiles"' in html and "🏠" in html and "💡" in html
    assert 'value="shop" checked' in html  # nothing used yet: Shop expenses as before
    _add_expense(web, cat="power", amount="850")
    _add_expense(web, cat="power", amount="900", day="2026-12-06")
    _add_expense(web, cat="rent", amount="12000")
    html = web.get("/app/expenses?month=2026-12").text
    tiles = html[html.index('class="chips radio extiles"'):]
    assert tiles.index('value="power"') < tiles.index('value="rent"') < tiles.index('value="salary"')
    assert 'value="power" checked' in html  # the usual one is picked
    assert 'class="catbar' in html and "87%" in html  # rent: ₹12,000 of ₹13,750
    only = web.get("/app/expenses?month=2026-12&cat=power").text
    listed = only[only.index('id="ex-list"'):]
    assert "Showing Electricity only" in listed and "₹850" in listed and "₹12,000" not in listed
    assert "Show all" in listed
    bad = web.get("/app/expenses?month=2026-12&cat=zzz").text
    assert "Showing" not in bad and "₹12,000" in bad[bad.index('id="ex-list"'):]
