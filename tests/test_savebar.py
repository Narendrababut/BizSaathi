"""Save always in view (founder, 2026-12-17: "Save buttons are at the last in stock adjust and check in other forms
also to avoid long scroll"): long forms end in a sticky Save bar (`.savebar`, sticks above the bottom tabs while the
form is on screen); an item's edit page opens with the form, not the whole item list above it."""

from test_flow import OWNER
from test_web import biz, login
from test_web import web as web  # noqa: F401 - fixture

from app.models import Item

LONG_FORMS = ("/app/stock/adjust", "/app/stock/count", "/app/settings", "/app/settings/bill", "/app/expenses",
              "/app/card", "/app/books/voucher/new", "/app/books/opening", "/app/items/new")


def _form_with_bar(html: str) -> bool:
    i = html.find('class="savebar')
    return i > 0 and html.rfind("<form", 0, i) > html.rfind("</form>", 0, i)  # the bar sits inside a form


def test_long_forms_have_a_sticky_save_bar(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    for path in LONG_FORMS:
        html = web.get(path).text
        assert _form_with_bar(html), path


def test_stock_adjust_bar_counts_typed_rows(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    db.add(Item(business_id=biz(db).id, name="Cement bag", gst_bp=1800))
    db.commit()
    html = web.get("/app/stock/adjust").text
    assert 'data-savecount="%N% items typed"' in html and 'name="step" value="check"' in html


def test_item_edit_opens_with_the_form(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    it = Item(business_id=b.id, name="Cement bag", gst_bp=1800)
    db.add_all([it, Item(business_id=b.id, name="Wire roll", gst_bp=1800)])
    db.commit()
    html = web.get(f"/app/items/{it.id}").text
    assert 'id="item-form"' in html and "lr-items" not in html and "Wire roll" not in html
    assert html.index('id="item-form"') < html.index('id="item-photo"')
    assert "lr-items" in web.get("/app/items").text  # the list page still has the list


def test_item_list_has_add_button_on_top_and_no_form(web, fake_wa, db):
    """Founder, 2026-12-18: "Why update and add item in the last, Item Master long scroll": Add item is a button on
    top that opens the form alone; the list page has no form at its end; tools are buttons, not text links."""
    login(web, fake_wa, OWNER)
    b = biz(db)
    db.add_all([Item(business_id=b.id, name=f"Bolt {n}", gst_bp=1800, price_paise=100 * n) for n in range(1, 30)])
    db.commit()
    html = web.get("/app/items").text
    assert 'id="item-form"' not in html and 'href="/app/items/new"' in html
    assert html.index('href="/app/items/new"') < html.index("Bolt 1")  # above the list
    for href in ("/app/places", "/app/items/labels", "/app/import", "/app/prices"):
        assert f'class="btn alt" href="{href}"' in html, href
    new = web.get("/app/items/new").text
    assert 'id="item-form"' in new and "Bolt 1" not in new and 'href="/app/items" data-cancel' in new
    r = web.post("/app/items", data={"csrf": new.split('name="csrf" value="')[1].split('"')[0], "name": "Hex nut",
                                     "gst_rate": "18", "price": "5"})
    assert "Hex nut" in r.text and "/app/items?q=Hex" in str(r.url)  # back on the list, showing the new item
    it = db.query(Item).filter_by(business_id=b.id, name="Hex nut").one()
    edit = web.get(f"/app/items/{it.id}").text
    assert f'action="/app/items/{it.id}/remove"' in edit


def test_masters_add_on_top(web, fake_wa, db):
    """Staff, places and ledgers: the add form opens from a button above the list."""
    login(web, fake_wa, OWNER)
    for path, form in (("/app/staff", 'action="/app/staff"'), ("/app/places", 'action="/app/places"'),
                       ("/app/books", 'action="/app/books/accounts"')):
        html = web.get(path).text
        assert 'details class="addbox"' in html and html.index('details class="addbox"') < html.index(form), path


def test_item_list_top_is_compact(web, fake_wa, db):
    """Founder screenshot, 2026-12-18: short tool labels, no "No category (n)" heading when the shop has no
    categories at all. Since 2026-12-19 the category filter is a row of chips under the search (no dropdown)."""
    login(web, fake_wa, OWNER)
    b = biz(db)
    db.add_all([Item(business_id=b.id, name=f"Saw {n}", gst_bp=1800, price_paise=100 * n) for n in range(1, 4)])
    db.commit()
    html = web.get("/app/items").text
    assert 'placeholder="Name, brand, HSN"' in html and 'class="chips catchips"' not in html
    assert "Import items" in html and "Import from your old software" not in html
    assert '<h3 class="it-cat">' not in html  # one group, no category: the card heading already says Items (3)
    db.add(Item(business_id=b.id, name="Fan", category="Fans", gst_bp=1800, price_paise=100))
    db.commit()
    html = web.get("/app/items").text
    assert '<h3 class="it-cat">Fans' in html and '<h3 class="it-cat">No category' in html
    assert 'class="chips catchips"' in html
