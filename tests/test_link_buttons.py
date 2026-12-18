"""Buttons, not text links (founder, 2026-12-18: "Lot of HYPERLINK are found in the application, change them as
trendy one"): links that do something (download, open a form, go to a related page) are pill/tool buttons
(`.btn alt`, `.btn alt sm`, `.actions.tools`); "← X" links that repeated the header's ← Back are gone. Plain text
links are left only in list rows, table cells (item / account names), legal prose and the language switcher."""

import pathlib
import re

from test_flow import OWNER
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "app" / "web" / "templates"
LEGAL = {"privacy.html", "terms.html", "landing.html", "delete_account.html", "settings.html", "login.html",
         "_card_langs.html"}


def test_no_action_link_is_bare_text():
    bare = []
    for f in sorted(TEMPLATES.glob("*.html")):
        if f.name in LEGAL:
            continue
        for n, line in enumerate(f.read_text().splitlines(), 1):
            # a paragraph that is only a link, or a "← back" link: these must be buttons
            para = re.search(r'<p class="[^"]*small[^"]*">\s*(⬇\s*)?<a href=', line)
            if para or re.search(r'<a href="[^"]*">←', line):
                bare.append(f"{f.name}:{n}")
    assert not bare, bare


def test_pages_show_buttons(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    stock = web.get("/app/stock").text
    assert 'class="btn alt" href="/app/stock.xlsx"' in stock
    bills = web.get("/app/bills").text
    assert 'class="btn alt" href="/app/bills/photo"' in bills
    home = web.get("/app").text
    assert 'class="btn alt" href="/app/reports"' in home
