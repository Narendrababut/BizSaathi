"""One open line at a time (founder, 2026-12-18: "Why always 3 row open in purchase and sales bill, only 1 row we can
keep open; upon completion of 1st entry then second line item addition should show"): a new sales bill, quotation
or purchase starts with ONE empty line card; app.js growLines shows the next card once every shown card has an item
and a price. A form filled in (edit, document, voice, error) shows its lines plus one empty card."""

import re

from sqlalchemy import select
from test_bill_edit import _sell, _shop
from test_flow import OWNER
from test_purchases import _web_shop
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

from app.models import Bill


def _cards(html: str) -> tuple[int, int]:
    """(shown, hidden) line cards."""
    tags = re.findall(r'<div class="ln" data-ln( hidden)?>', html)
    return sum(1 for t in tags if not t), sum(1 for t in tags if t)


def test_new_forms_start_with_one_line(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    for path in ("/app/bills/new", "/app/purchases/new", "/app/quotes/new"):
        shown, hidden = _cards(web.get(path).text)
        assert shown == 1 and hidden > 0, path


def test_filled_form_shows_its_lines_and_one_empty(web, fake_wa, db):
    _shop(web, fake_wa, db)
    _sell(web)
    db.expire_all()
    bill = db.scalar(select(Bill))
    shown, _ = _cards(web.get(f"/app/bills/{bill.id}/edit").text)
    assert shown == 3  # two lines on the bill + one empty card


def test_growlines_in_app_js():
    js = open("app/web/static/app.js", encoding="utf-8").read()
    assert "function growLines()" in js and js.count("growLines();") >= 5
