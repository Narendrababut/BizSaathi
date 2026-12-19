"""Menu gaps (founder 2026-12-19: "Why customer form and item master form doesn't have back button"; "Year end also
present in books"; "customer not in the more tiles"; rename More; "check duplicate screens, missing menus, missing
button or action in all the forms").

Walks every /app screen reachable by links from Home and the Menu (with a shop that has a bit of everything) and checks:
every screen but Home has the header ← Back; every form that takes typed entries has a Save button and a
Cancel / Clear beside it; the Menu has no tile twice and no tile for a screen that sits inside another one.
"""

import re
from collections import deque

import layout_check as lc
from test_flow import OWNER
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

FILES = (".pdf", ".xlsx", ".csv", ".png", ".bin", ".json")
# quick one-box forms on a detail page (pick a place, add one line): Save alone is enough there
SMALL = ("/place", "/lists/", "/phone", "/bulk", "/undo", "/remind", "/send", "/lookup")


def _crawl(web, db):
    seen, todo, pages = set(), deque(["/app", "/app/more"] + lc.pages(db)), {}
    while todo and len(seen) < 400:
        path = todo.popleft().split("#")[0]
        key = re.sub(r"\d+", "N", path)
        if key in seen:
            continue
        seen.add(key)
        r = web.get(path, follow_redirects=True)
        if r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
            continue
        pages[path] = r.text
        for link in re.findall(r'href="(/app[^"]*)"', r.text):
            if not link.split("?")[0].endswith(FILES):
                todo.append(link.replace("&amp;", "&"))
    return pages


def test_every_screen_but_home_has_back_and_forms_have_save_and_cancel(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    lc.seed(web, db)
    pages = _crawl(web, db)
    assert len(pages) > 80
    no_back, no_cancel, no_save = [], [], []
    for path, html in pages.items():
        if path != "/app" and not re.search(r'class="back" data-back', html):
            no_back.append(path)
        main = html.split("<main", 1)[-1]
        for form in re.findall(r'<form[^>]*method="post"[^>]*>.*?</form>', main, re.S):
            act = (re.search(r'action="([^"]*)"', form) or [None, "?"])[1]
            boxes = len(re.findall(r'<(?:input(?![^>]*type="(?:hidden|checkbox|radio|file)")|textarea|select)\b', form))
            if boxes and not re.search(r'<button(?![^>]*type="(?:button|reset)")', form):
                no_save.append(f"{path} {act}")
            if boxes >= 2 and "data-cancel" not in form and not any(s in act for s in SMALL):
                no_cancel.append(f"{path} {act}")
    assert not no_back, no_back
    assert not no_save, no_save
    assert not no_cancel, no_cancel


def test_menu_has_customers_payment_no_duplicates_and_its_new_name(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    html = web.get("/app/more").text
    assert "<h1>Menu</h1>" in html and "☰</span>Menu</a>" in html  # top bar + bottom tab
    tiles = re.findall(r'<a class="tile" href="([^"]+)"', html)
    assert len(tiles) == len(set(tiles)), tiles
    assert "/app/customers" in tiles and "/app/payments" in tiles
    assert "/app/books/year-end" not in tiles  # inside Books
    assert 'href="/app/books/year-end"' in web.get("/app/books").text
    icons = re.findall(r'<a class="tile" href="[^"]+"><span class="ti" aria-hidden="true">([^<]+)</span>', html)
    assert len(icons) == len(set(icons)), icons  # two tiles with one picture look like one screen
