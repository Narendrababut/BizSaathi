"""Save always in view (founder, 2026-12-17: "Save buttons are at the last in stock adjust and check in other forms
also to avoid long scroll"): long forms end in a sticky Save bar (`.savebar`, sticks above the bottom tabs while the
form is on screen); an item's edit page opens with the form, not the whole item list above it."""

from test_flow import OWNER
from test_web import biz, login
from test_web import web as web  # noqa: F401 - fixture

from app.models import Item

LONG_FORMS = ("/app/stock/adjust", "/app/stock/count", "/app/settings", "/app/settings/bill", "/app/expenses",
              "/app/card", "/app/books/voucher/new", "/app/books/opening", "/app/items")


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
