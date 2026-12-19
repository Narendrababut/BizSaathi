"""Founder (2026-12-16): "only Save purchase is there" - every form needs a way out. Each page below the tabs has a
header Back link, each data-entry form a Cancel (or Clear on list pages), and a form shown again after Save (error,
read from an upload) is marked as not saved so app.js asks before leaving."""

import re

import pytest
import supplier_doc as sd
from test_flow import OWNER
from test_purchases import _upload, _web_shop
from test_web import login
from test_web import web as web  # noqa: F401 - fixture


def _back(html: str) -> str | None:
    m = re.search(r'<a href="([^"]*)" class="back" data-back', html)
    return m.group(1) if m else None


def _cancel(html: str) -> list[str]:
    return re.findall(r'<a class="btn alt block" href="([^"]*)" data-cancel>', html)


@pytest.mark.parametrize("path, back, cancel", [
    ("/app/bills/new", "/app", "/app"),  # New bill is on Home
    ("/app/bills/photo", "/app/bills", "/app/bills"),
    ("/app/purchases/new", "/app", "/app"),  # like New bill (founder 2026-12-19)
    ("/app/purchases/upload", "/app/purchases", "/app/purchases"),
    ("/app/customers/new", "/app/customers", "/app/customers"),
    ("/app/customers/scan", "/app/customers", "/app/customers"),
    ("/app/settings", "/app/more", "/app/more"),
    ("/app/pricelist", "/app/more", "/app/more"),
    ("/app/card", "/app/more", "/app/more"),
    ("/app/import", "/app/more", "/app/more"),
    ("/app/books/voucher/new", "/app/books", "/app/books"),
    ("/app/books/opening", "/app/books", "/app/books"),
    ("/app/share-in", "/app", "/app"),
])
def test_form_pages_have_back_and_cancel(web, fake_wa, db, path, back, cancel):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    html = web.get(path).text
    assert _back(html) == back
    assert _cancel(html) == [cancel]
    assert "data-dirty" not in html  # nothing typed yet: Cancel leaves without asking


@pytest.mark.parametrize("path, back", [
    ("/app/purchases", "/app"), ("/app/bills", "/app"), ("/app/suppliers", "/app/purchases"),
    ("/app/leads", "/app/more"),
    ("/app/promote", "/app/more"), ("/app/stock", "/app/more"), ("/app/books", "/app/more"),
    ("/app/books/daybook", "/app/books"), ("/app/books/trial", "/app/books"), ("/app/gst", "/app/more"),
    ("/app/plan", "/app/more"), ("/app/staff", "/app/more"), ("/app/wanted", "/app/more"),
    ("/app/places", "/app/more"), ("/app/voice", "/app"),
])
def test_pages_below_the_tabs_have_back(web, fake_wa, db, path, back):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    assert _back(web.get(path).text) == back


def test_only_home_has_no_back_and_list_forms_have_clear(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    assert _back(web.get("/app").text) is None
    for path in ("/app/customers", "/app/items", "/app/more"):  # founder 2026-12-19: Customers / Items had no Back
        assert _back(web.get(path).text) == "/app", path
    for path in ("/app/leads", "/app/staff", "/app/wanted", "/app/places", "/app/books"):
        assert 'type="reset" class="alt block" data-cancel' in web.get(path).text, path


def test_bill_for_a_customer_goes_back_to_the_customer(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    web.chat.say("Ramesh 500 udhaar")
    cid = re.search(r'href="/app/customers/(\d+)"', web.get("/app/customers").text).group(1)
    html = web.get(f"/app/bills/new?contact={cid}").text
    assert _back(html) == f"/app/customers/{cid}" and _cancel(html) == [f"/app/customers/{cid}"]


def test_purchase_read_from_upload_is_marked_unsaved(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    html = _upload(web, sd.pdf(sd.text_invoice())).text
    assert 'name="item0"' in html  # the purchase form, filled from the document
    assert "<span data-dirty hidden></span>" in html and _cancel(html) == ["/app"]


def test_login_side_pages_lead_back_to_login(client):
    html = client.get("/forgot").text
    assert _back(html) == "/login?lang=en" and 'href="/login?lang=en">Cancel</a>' in html
    assert _back(client.get("/login").text) is None
