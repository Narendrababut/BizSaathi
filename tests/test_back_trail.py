"""Header Back = the screen you came from, in one tap, on every menu (founder 2026-12-19: "Like wise check the position
of back button and redirection in all the menu", after the bill screens fix).

Before: each page's ← was one fixed parent, so a screen opened from Home went back to More (Stock, Expenses, Reports,
Enquiries, Promote, Wanted list...), Quotations opened from New bill went to Past sales bills, Price change opened
from More went to Items, and after Save ← could only go to the fixed parent. Now app.js keeps the tab's trail of
screens; these tests tap through it in headless Chrome (the same in-process app as tests/layout_check.py).
"""

import json
import os
import re

import layout_check as lc
import pytest
from sqlalchemy import select
from test_flow import OWNER
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

from app.models import Contact, Item

try:
    import playwright  # noqa: F401
    HAVE = bool(lc.chrome_path())
except ImportError:
    HAVE = False

needs_chrome = pytest.mark.skipif(not HAVE and not os.environ.get("CI"), reason="needs Chrome + playwright")
BASE = "http://app.test"


class Phone:
    """One browser tab on the in-process app; requests go to the TestClient (same cookies and CSRF as `web`)."""

    def __init__(self, client):
        from playwright.sync_api import sync_playwright

        self.client = client
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(executable_path=lc.chrome_path(), args=["--no-sandbox"])
        self.ctx = self.browser.new_context(viewport={"width": lc.WIDTH, "height": lc.HEIGHT}, is_mobile=True,
                                            has_touch=True, service_workers="block")
        self.ctx.route("**/*", self._handle)
        self.page = self.ctx.new_page()
        self.page.on("dialog", lambda d: d.accept())

    def _handle(self, route, request):
        if not request.url.startswith(BASE):
            return route.abort()
        kw = {"headers": {k: v for k, v in request.headers.items() if k.lower() not in ("host", "cookie")}}
        if request.method == "POST":
            kw["content"] = request.post_data_buffer
        r = self.client.request(request.method, request.url[len(BASE):], follow_redirects=False, **kw)
        headers = {k: v for k, v in r.headers.items()
                   if k.lower() not in ("content-length", "content-encoding", "transfer-encoding")}
        if r.is_redirect and request.is_navigation_request():
            # Chrome doesn't hand a redirect's next request back to the route: go on with location.replace, which
            # leaves the history the way a real redirect does (one entry, the page it lands on)
            to = json.dumps(re.sub(r"^https?://[^/]+", "", headers["location"]))
            return route.fulfill(status=200, content_type="text/html",
                                 body=f"<!doctype html><script>location.replace({to})</script>")
        route.fulfill(status=r.status_code, headers=headers, body=r.content)

    def open(self, path):
        self.page.goto(BASE + path, wait_until="load")
        self.page.wait_for_timeout(30)

    def tap(self, selector):
        with self.page.expect_navigation(wait_until="load"):
            self.page.locator(selector).first.click()
        self.page.wait_for_timeout(30)

    def back(self):
        self.tap("header.top a[data-back]")

    def phone_back(self):
        self.page.go_back(wait_until="load")
        self.page.wait_for_timeout(30)

    @property
    def path(self):
        return re.sub(r"^https?://[^/]+", "", self.page.url).split("?")[0]

    def close(self):
        self.browser.close()
        self.pw.stop()


@pytest.fixture
def phone(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    lc.seed(web, db)
    p = Phone(web)
    yield p
    p.close()


@needs_chrome
def test_screen_opened_from_home_goes_back_home_and_from_more_back_to_more(phone):
    for start, tile in (("/app", 'main a[href="/app/stock"]'), ("/app/more", 'main a[href="/app/stock"]'),
                        ("/app", 'main a[href="/app/expenses"]'), ("/app/more", 'main a[href="/app/expenses"]'),
                        ("/app/more", 'main a[href="/app/prices"]'), ("/app/items", 'main a[href="/app/prices"]')):
        phone.open(start)
        phone.tap(tile)
        phone.back()
        assert phone.path == start, (start, tile)


@needs_chrome
def test_quotations_from_new_bill_go_back_to_new_bill(phone):
    phone.open("/app")
    phone.tap('nav.tabs a[href="/app/bills"]')
    phone.tap('main a[data-tabswap][href^="/app/bills/new"]')
    phone.tap('main a[href="/app/quotes"]')
    phone.back()
    assert phone.path == "/app/bills/new"
    phone.back()  # New | Past swapped in place: one more ← leaves the bill screen
    assert phone.path == "/app"


def _make_bill(phone, contact_id=None):
    phone.page.evaluate("""([cid]) => {
        const f = document.querySelector('form[action="/app/bills/new"]');
        const set = (n, v) => { let el = f.querySelector('[name="' + n + '"]');
          if (!el) { el = document.createElement('input'); el.type = 'hidden'; el.name = n; f.appendChild(el); }
          el.value = v; };
        if (cid) { set('contact_id', cid); }
        set('item0', 'Cement bag'); set('qty0', '1'); set('rate0', '413'); set('pay', 'cash');
    }""", [str(contact_id) if contact_id else ""])
    phone.tap('form[action="/app/bills/new"] button.savebar-btn')
    assert re.match(r"/app/bills/\d+$", phone.path) and "made=1" in phone.page.url


@needs_chrome
def test_after_save_back_skips_the_form_and_never_loops(phone, db):
    cust = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    phone.open("/app")
    phone.tap('main a[href="/app/bills/new"]')
    _make_bill(phone, cust.id)
    phone.back()
    assert phone.path == "/app"  # the bill was started from Home; the filled-in form is skipped
    phone.tap('main a[href="/app/bills/new"]')
    _make_bill(phone, cust.id)
    phone.tap('#next a[href="/app/bills/new"]')  # Next bill
    _make_bill(phone, cust.id)
    phone.tap('#next a[href="/app/bills/new"]')
    phone.back()
    assert phone.path == "/app"  # not back through every bill made, not the first form


@needs_chrome
def test_bill_for_a_customer_goes_back_to_the_customer_after_save(phone, db):
    cust = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    phone.open("/app/customers")
    phone.tap(f'main a[href="/app/customers/{cust.id}"]')
    phone.tap(f'main a[href^="/app/bills/new?contact={cust.id}"]')
    _make_bill(phone)
    phone.back()
    assert phone.path == f"/app/customers/{cust.id}"
    phone.back()
    assert phone.path == "/app/customers"


@needs_chrome
def test_count_and_adjust_switch_in_place_and_phone_back_agrees(phone):
    phone.open("/app/more")
    phone.tap('main a[href="/app/stock"]')
    phone.tap('main a[href="/app/stock/count"]')
    phone.tap('main a[data-tabswap][href="/app/stock/adjust"]')
    phone.back()
    assert phone.path == "/app/stock"
    phone.phone_back()  # the phone's own Back after ← keeps going the same way
    assert phone.path == "/app/more"


@needs_chrome
def test_opening_a_screen_already_on_the_trail_cuts_the_loop(phone, db):
    item = db.scalar(select(Item).where(Item.name == "Cement bag"))
    phone.open("/app")
    phone.tap('main a[href="/app/stock"]')
    phone.tap(f'main a[href^="/app/stock/{item.id}"]')
    phone.open(f"/app/stock/{item.id}")  # same screen again (a refresh or a link to itself)
    phone.back()
    assert phone.path == "/app/stock"
    phone.back()
    assert phone.path == "/app"


@needs_chrome
def test_page_opened_fresh_uses_its_usual_parent(phone):
    phone.page = phone.ctx.new_page()  # a new tab (a shared link, a phone alert): no trail yet
    phone.open("/app/stock")
    phone.back()
    assert phone.path == "/app/more"
