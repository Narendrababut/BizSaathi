"""Same look and flow on every screen (founder, 2026-12-18: "check the similar user experience across the application").
A pass over every shop page at phone size found the same job done in different ways; these tests keep them together:
- the green top bar names the page, so the page doesn't say it again as its first heading
- one "+" for Add buttons (the ➕ emoji showed grey on the green buttons)
- filters are the same chips everywhere (stock and year-end had amber ones)
- a date, month or period picker shows its page at once (no Show tap), like the lists that filter as you type
- add forms sit on top behind "+ Add ..." (enquiries had theirs at the bottom, the wanted list always open)
- an empty list says so in the same centred line, without empty table headings
- Excel downloads at the end of the page, in the same small button
"""

import pathlib
import re

from test_flow import OWNER
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "templates"
SHOP = [p for p in TEMPLATES.glob("*.html") if not p.name.startswith(("admin", "landing", "partner", "card_", "login",
                                                                         "setup", "privacy", "terms", "delete_acc"))
        or p.name == "card_owner.html"]


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


def _h1(html: str) -> str:
    return _text(re.search(r"<h1>(.*?)</h1>", html, re.S).group(1))


def _first_heading(html: str) -> str:
    main = html[html.index("<main>"):]
    m = re.search(r"<h2[^>]*>(.*?)</h2>", main, re.S)
    return _text(m.group(1)) if m else ""


def _key(s: str) -> str:
    return re.sub(r"[^\w]", "", s.lower())


PAGES = ("/app/bills/new", "/app/customers/new", "/app/items", "/app/items/new", "/app/purchases",
         "/app/purchases/new", "/app/purchases/upload", "/app/bills/photo", "/app/suppliers", "/app/quotes/new",
         "/app/stock", "/app/stock/adjust", "/app/stock/count", "/app/wanted", "/app/pricelist", "/app/prices",
         "/app/items/labels", "/app/invite", "/app/books", "/app/gst", "/app/import", "/app/settings/bill",
         "/app/books/pnl", "/app/books/balance-sheet", "/app/books/trial", "/app/books/daybook",
         "/app/books/cashbook", "/app/books/voucher/new", "/app/books/opening", "/app/books/year-end", "/app/expenses",
         "/app/reports", "/app/staff", "/app/leads", "/app/places", "/app/settings", "/app/plan", "/app/more",
         "/app/card")


def test_page_name_is_said_once(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    for path in PAGES:
        r = web.get(path)
        assert r.status_code == 200, path
        top, first = _h1(r.text), _first_heading(r.text)
        assert top and not (first and _key(top) in _key(first)), (path, top, first)


def test_headings_that_change_go_in_the_top_bar(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    assert _h1(web.get("/app/items/new").text) == "Add item"
    assert _h1(web.get("/app/purchases/upload").text) == "Upload a supplier bill"
    assert _h1(web.get("/app/books/cashbook?acc=bank").text) == "Bank book"
    assert "0 items" in web.get("/app/items").text  # the count the old heading carried


def test_one_plus_sign_on_add_buttons():
    for p in SHOP:
        assert "➕" not in p.read_text(encoding="utf-8"), p.name


def test_filters_are_the_same_chips():
    for p in SHOP:
        assert not re.search(r'class="picks">[^\n]*<a class="chip', p.read_text(encoding="utf-8")), p.name


def test_date_and_month_pickers_show_at_once():
    for p in SHOP:
        for form in re.findall(r'<form method="get".*?</form>', p.read_text(encoding="utf-8"), re.S):
            if re.search(r'type="(date|month)"', form):
                assert "data-auto" in form or "data-live" in form, p.name
                assert re.search(r"<button[^>]*data-(auto|live)-hide", form), p.name  # Show stays for no-JS only
    js = (TEMPLATES.parent / "static" / "app.js").read_text(encoding="utf-8")
    assert 'form[data-auto]' in js and "form.submit()" in js


def test_add_forms_on_top_behind_a_button(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    for path, label in (("/app/leads", "Add enquiry"), ("/app/wanted", "Add to wanted list")):
        html = web.get(path).text
        main = html[html.index("<main>"):]
        box = main.index('<details class="addbox"')
        assert label in main[box:box + 400], path
        assert main.index('id="add"') > box, path
    js = (TEMPLATES.parent / "static" / "app.js").read_text(encoding="utf-8")
    assert 'closest("details.addbox")' in js  # /app/leads#add opens the folded form


def test_empty_lists_look_the_same(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    html = web.get("/app/purchases").text
    assert '<p class="empty">' in html and "<th>" not in html  # no table headings over nothing
    for path in ("/app/customers", "/app/suppliers", "/app/leads", "/app/promote"):
        assert 'class="empty"' in web.get(path).text, path


def test_downloads_at_the_end_in_one_style():
    for name in ("books_pnl", "books_bs", "books_trial", "books_daybook", "books_cashbook", "stock", "customers",
                 "suppliers", "reports"):
        src = (TEMPLATES / f"{name}.html").read_text(encoding="utf-8")
        i = src.index(".xlsx")
        assert src.rfind('class="actions tools"', 0, i) > src.rfind("\n", 0, i) - 200, name
        rest = src[i:]
        assert "<table" not in rest and "<ul" not in rest, name  # nothing listed after the download


def test_file_pickers_look_like_buttons():
    css = (TEMPLATES.parent / "static" / "app.css").read_text(encoding="utf-8")
    assert "::file-selector-button" in css
