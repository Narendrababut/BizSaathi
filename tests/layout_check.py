"""Phone-size layout check shared by tests/test_layout_spacing.py and the screenshot run.

Founder (2026-12-18): "Many buttons are touching to next fields, proper spacing not applied across". The HTML tests
never drew the pages, so they couldn't see two boxes touching. This draws every shop page in headless Chrome at
phone width (390 px) and measures the gap between every pair of tap targets and fields (buttons, button-links,
chips, inputs, selects, text areas) that sit next to or under each other: anything closer than MIN_GAP px is a fault.

The browser never reaches a server: Playwright hands every request to the app through FastAPI's TestClient (same
cookies, same CSRF), so the check runs inside pytest with the test database.
"""

from __future__ import annotations

import os
import re
import shutil

from sqlalchemy import select

from app.models import Bill, Contact, Item, OrderList, PurchaseBill, Quote, ShopPlace

MIN_GAP = 6  # px between two tap targets / fields (the app's own rows use 6-12 px)
WIDTH, HEIGHT = 390, 844  # a common Android phone in CSS px

# Measured in the page: every visible tap target or field, compared with every other one in the same layer (the page,
# or one sticky/fixed bar). Pairs that share a row (vertical overlap) need MIN_GAP across, pairs in a column
# (horizontal overlap) need MIN_GAP down. One inside the other (a button in a label) doesn't count.
GAP_JS = r"""
(minGap) => {
  const inSeg = (a, b) => { const s = a.closest('.seg'); return s && s.contains(b); };
  const SEL = 'button, a.btn, .btn, a.chip, .chips a, .chips.radio span, .seg a, .seg.pick label, ' +
    'input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea, details.addbox>summary';
  const SKIP = 'nav.tabs, header.top, .voice, .scan, .toast, .hp, [aria-hidden=true]';
  const shown = el => {
    if (el.closest(SKIP)) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    for (let e = el; e; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return false;
    }
    return el.getClientRects().length > 0;
  };
  const layer = el => {
    for (let e = el; e; e = e.parentElement) {
      const p = getComputedStyle(e).position;
      if (p === 'fixed' || p === 'sticky') return e;
    }
    return null;
  };
  const name = el => {
    const t = (el.innerText || el.value || el.placeholder || el.getAttribute('aria-label') || el.name || '')
      .replace(/\s+/g, ' ').trim().slice(0, 40);
    const tag = el.tagName.toLowerCase() + (el.type && el.tagName === 'INPUT' ? '[' + el.type + ']' : '');
    return tag + (t ? ' "' + t + '"' : '');
  };
  const els = [...document.querySelectorAll(SEL)].filter(shown);
  const box = els.map(el => {
    const r = el.getBoundingClientRect();
    return {el, l: r.left, r: r.right, t: r.top + scrollY, b: r.bottom + scrollY, layer: layer(el)};
  });
  const out = [];
  for (let i = 0; i < box.length; i++) for (let j = i + 1; j < box.length; j++) {
    const a = box[i], b = box[j];
    if (a.layer !== b.layer || a.el.contains(b.el) || b.el.contains(a.el) || inSeg(a.el, b.el)) continue;
    const across = Math.min(a.r, b.r) - Math.max(a.l, b.l);   // > 0: one is above the other
    const down = Math.min(a.b, b.b) - Math.max(a.t, b.t);     // > 0: side by side
    let gap = null;
    if (across > 2 && down > 2) gap = -Math.min(across, down);  // overlapping
    else if (across > 2) gap = Math.max(a.t, b.t) - Math.min(a.b, b.b);
    else if (down > 2) gap = Math.max(a.l, b.l) - Math.min(a.r, b.r);
    if (gap !== null && gap < minGap - 0.5) out.push([name(a.el), name(b.el), Math.round(gap * 10) / 10]);
  }
  return out;
}
"""

# Opened <details> show the folded fields too (Add forms, More details on bill lines)
OPEN_DETAILS_JS = "() => document.querySelectorAll('details').forEach(d => d.open = true)"


def chrome_path() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if p := shutil.which(name):
            return p
    return os.environ.get("CHROME_PATH")


def seed(web, db):
    """A shop with a bit of everything, so lists and detail pages have rows to draw."""
    import supplier_doc as sd
    from test_purchases import _web_shop
    from test_web import page_csrf

    _web_shop(db)
    csrf = page_csrf(web, "/app/items/new")
    web.post("/app/items", data={"csrf": csrf, "name": "Cement bag", "gst_rate": "18", "price": "350",
                                 "category": "Building", "reorder_level": "5"})
    web.post("/app/customers/new", data={"csrf": csrf, "name": "Ramesh", "phone": "9840012345"})
    web.post("/app/bills/new", data={"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ramesh", "pay": "credit",
                                     "item0": "Cement bag", "qty0": "2", "rate0": "350"})
    web.post("/app/purchases", data={"csrf": page_csrf(web, "/app/purchases/new"), "kind": "purchase",
                                     "s_name": sd.SELLER, "s_gstin": sd.SELLER_GSTIN, "doc_no": "P-1",
                                     "doc_date": "2026-12-01", "price_mode": "excl", "item0": "Ceiling Fan 1200mm",
                                     "qty0": "4", "rate0": "1000", "gst0": "18"})
    web.post("/app/quotes/new", data={"csrf": page_csrf(web, "/app/quotes/new"), "new_name": "Ramesh",
                                      "item0": "Cement bag", "qty0": "10", "rate0": "350", "valid_days": "15"})
    web.post("/app/expenses", data={"csrf": page_csrf(web, "/app/expenses"), "amount": "1200", "cat": "rent",
                                    "via": "cash", "day": "2026-12-05", "note": "rent"})
    web.post("/app/places", data={"csrf": page_csrf(web, "/app/places"), "name": "Rack 3", "note": "counter"})
    web.post("/app/leads", data={"csrf": page_csrf(web, "/app/leads"), "name": "Anita", "phone": "9822222222",
                                 "note": "2BHK", "follow": "2026-12-12"})
    web.post("/app/wanted", data={"csrf": page_csrf(web, "/app/wanted"), "name": "Wall putty", "qty": "2",
                                  "asked_by": "Ramesh"})
    web.post("/app/wanted/lists", data={"csrf": page_csrf(web, "/app/wanted"), "supplier": "Sri Traders",
                                        "phone": "9840011111", "title": "Monday", "add_all": "1"})
    db.expire_all()


STATIC = ["/app", "/app/more", "/app/bills", "/app/bills?item=cement&frm=2026-12-01&to=2026-12-18&sort=big",
          "/app/purchases?period=fy&amin=1000", "/app/bills/new", "/app/bills/photo", "/app/customers",
          "/app/customers/new", "/app/customers/scan", "/app/items", "/app/items/new", "/app/items/labels",
          "/app/items/categories", "/app/items?cat=Building",
          "/app/purchases", "/app/purchases/new", "/app/purchases/upload", "/app/suppliers", "/app/quotes",
          "/app/quotes/new", "/app/stock", "/app/stock/adjust", "/app/stock/count", "/app/wanted",
          "/app/wanted/lists/new",
          "/app/pricelist",
          "/app/prices", "/app/invite", "/app/books", "/app/books/pnl", "/app/books/balance-sheet", "/app/books/trial",
          "/app/books/daybook", "/app/books/cashbook", "/app/books/voucher/new", "/app/books/opening",
          "/app/books/year-end", "/app/gst", "/app/import", "/app/expenses", "/app/reports", "/app/staff",
          "/app/leads", "/app/places", "/app/find?q=fan", "/app/settings", "/app/settings/bill",
          "/app/settings/delete", "/app/plan", "/app/card", "/app/card?view=edit", "/app/promote"]


def pages(db) -> list[str]:
    """Every shop page with something in it: the fixed pages + one of each detail page."""
    out = list(STATIC)
    bill = db.scalar(select(Bill))
    cust = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    item = db.scalar(select(Item).where(Item.name == "Cement bag"))
    pur = db.scalar(select(PurchaseBill))
    quote = db.scalar(select(Quote))
    place = db.scalar(select(ShopPlace))
    olist = db.scalar(select(OrderList))
    if bill:
        out += [f"/app/bills/{bill.id}", f"/app/bills/{bill.id}?made=1", f"/app/bills/{bill.id}/edit",
                f"/app/bills/{bill.id}/delete"]
    if cust:
        out += [f"/app/customers/{cust.id}", f"/app/customers/{cust.id}/statement"]
    if item:
        out += [f"/app/items/{item.id}", f"/app/stock/{item.id}"]
    if pur:
        out += [f"/app/purchases/{pur.id}", f"/app/purchases/{pur.id}?made=1", f"/app/purchases/{pur.id}/edit",
                f"/app/suppliers/{pur.supplier_id}"]
    if quote:
        out += [f"/app/quotes/{quote.id}"]
    if place:
        out += [f"/app/places/{place.id}"]
    if olist:
        out += [f"/app/wanted/lists/{olist.id}", f"/app/wanted/lists/{olist.id}/edit"]
    return out


def public_pages(db) -> list[str]:
    from app.models import Business

    code = db.scalar(select(Business.code).where(Business.card_on.is_(True)))
    out = ["/login", "/signup", "/forgot", "/", "/privacy", "/terms"]
    if code:
        out += [f"/card/{code}", f"/card/{code}/join", f"/card/{code}/ask/price"]
    return out


# A phone zooms a page that is wider than the screen out, so the bottom tabs and Save bars slide off to the side
# (virtual shopkeepers' run 2026-12-19: Tamil Home was 39 px too wide, the Menu tab could not be tapped). Measured
# against the phone's own width, since window.innerWidth grows with the zoomed-out layout.
WIDE_JS = r"""
(w) => {
  const over = document.documentElement.scrollWidth - w;
  if (over <= 2) return null;
  const out = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width && r.right > w + 2 && !el.closest('.scroll, table, pre, [hidden]')) {
      const kids = [...el.children].some(k => k.getBoundingClientRect().right > w + 2);
      const what = el.tagName.toLowerCase() + '.' + [...el.classList].join('.') + ' "' +
                   (el.innerText || '').trim().slice(0, 30) + '"';
      if (!kids) out.push([what, 'is ' + Math.round(r.right - w) + ' px past the screen', 0]);
    }
    if (out.length > 5) break;
  }
  return out.length ? out : [['page', over + ' px wider than the phone', 0]];
}
"""


def run(client, paths, shots_dir=None, open_details=True, measure=None):
    """Draw each page; returns {path: [(a, b, gap), ...]} for pages with touching boxes (and status problems).
    measure="wide": pages wider than the phone instead."""
    from playwright.sync_api import sync_playwright

    def handle(route, request):
        url = request.url
        path = re.sub(r"^https?://[^/]+", "", url)
        if not url.startswith("http://app.test"):
            return route.abort()
        method = request.method
        kw = {"headers": {k: v for k, v in request.headers.items() if k.lower() not in ("host", "cookie")}}
        if method == "POST":
            kw["content"] = request.post_data_buffer
        r = client.request(method, path, follow_redirects=False, **kw)
        headers = {k: v for k, v in r.headers.items() if k.lower() not in ("content-length", "content-encoding",
                                                                             "transfer-encoding")}
        route.fulfill(status=r.status_code, headers=headers, body=r.content)

    faults: dict[str, list] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True, service_workers="block")
        ctx.route("**/*", handle)
        page = ctx.new_page()
        for path in paths:
            resp = page.goto("http://app.test" + path, wait_until="load")
            if resp is None or resp.status >= 400 or "/login" in page.url and not path.startswith("/login"):
                faults[path] = [("page", f"status {resp.status if resp else '?'} at {page.url}", 0)]
                continue
            page.wait_for_timeout(50)
            if shots_dir:
                name = re.sub(r"[^\w]+", "_", path.strip("/")) or "home"
                page.screenshot(path=os.path.join(shots_dir, f"{name}.png"), full_page=True)
            if measure == "wide":
                got = page.evaluate(WIDE_JS, WIDTH)
                if got:
                    faults[path] = got
                continue
            if open_details:
                page.evaluate(OPEN_DETAILS_JS)
            got = page.evaluate(GAP_JS, MIN_GAP)
            if got:
                faults[path] = got
        browser.close()
    return faults
