"""Founder (2026-12-16): "after making a bill the system doesn't come back to billing again; check every save goes
to the right page; why does Save take a while". A saved bill opens on its own page with what comes next (Next bill,
another bill for the same customer, share / print, the customer, Home); a purchase bill the same (next upload /
next typed bill / pay the supplier). Save loads only the items on the bill's lines, and the bill PDF is made only
when it really goes to the customer."""

import time

import supplier_doc as sd
from sqlalchemy import select
from test_flow import OWNER
from test_purchases import _web_shop
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, stock
from app.models import Bill, Item
from app.scripts import seed_items


def _bill(web, **extra):
    data = {"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ramesh", "pay": "credit",
            "item0": "Cement bag", "qty0": "2", "rate0": "350"} | extra
    return web.post("/app/bills/new", data=data, follow_redirects=False)


def test_saved_bill_offers_the_next_bill(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _bill(web)
    bill = db.scalar(select(Bill))
    assert r.status_code == 303 and r.headers["location"].startswith(f"/app/bills/{bill.id}?made=1")
    html = web.get(r.headers["location"]).text
    assert "Bill saved" in html and "Bill #1 made" in html  # the flash message still says what was saved
    plus = '<b class="plus" aria-hidden="true">+</b>'
    assert f'<a class="btn block" href="/app/bills/new">{plus} Next bill</a>' in html
    assert f'href="/app/bills/new?contact={bill.contact_id}">{plus} Another bill for Ramesh' in html
    assert f'data-share-file="/app/bills/{bill.id}.pdf?size=' in html
    assert f'href="/app/customers/{bill.contact_id}"' in html
    assert web.get(f"/app/bills/{bill.id}").text.count("Next bill") == 0  # opened later: just the bill


def test_walk_in_bill_has_no_customer_buttons(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _bill(web, new_name="", contact_id="walkin", pay="cash")
    html = web.get(r.headers["location"]).text
    assert "Next bill" in html and "Another bill for" not in html and "Open Cash sale" not in html


def test_saved_purchase_offers_the_next_purchase(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    data = {"csrf": page_csrf(web, "/app/purchases/new"), "kind": "purchase", "s_name": sd.SELLER,
            "s_gstin": sd.SELLER_GSTIN, "doc_no": "P-1", "doc_date": "2026-12-01", "price_mode": "excl",
            "item0": "Ceiling Fan 1200mm", "qty0": "4", "rate0": "1000", "gst0": "18"}
    r = web.post("/app/purchases", data=data, follow_redirects=False)
    assert "?made=1" in r.headers["location"]
    html = web.get(r.headers["location"]).text
    assert "Purchase bill saved" in html and 'href="/app/purchases/upload">📄 Upload next supplier bill' in html
    assert 'href="/app/purchases/new">✍ Type next purchase bill' in html and "#pay\">💸 Pay" in html


def test_pdf_made_only_when_it_is_sent(web, fake_wa, db, monkeypatch):
    login(web, fake_wa, OWNER)
    made = []
    real = bills.render_pdf
    monkeypatch.setattr(bills, "render_pdf", lambda *a, **k: made.append(1) or real(*a, **k))
    _bill(web, send="1")  # Ramesh hasn't agreed to WhatsApp messages: nothing goes, so no PDF
    assert made == []


def test_save_loads_only_the_items_on_the_lines(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    seed_items.seed(db, b, 10000)
    db.commit()
    names = list(db.scalars(select(Item.name).where(Item.business_id == b.id).limit(3)))
    got = stock._items(db, b, [names[0].upper(), f"  {names[1]} ", "Not an item"])
    assert set(got) == {names[0].lower(), names[1].lower()}
    data = {"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ramesh", "pay": "credit"}
    for i, n in enumerate(names):
        data |= {f"item{i}": n, f"qty{i}": "1", f"rate{i}": "100"}
    t = time.perf_counter()
    r = web.post("/app/bills/new", data=data, follow_redirects=False)
    took = time.perf_counter() - t
    assert r.status_code == 303 and took < 0.6, took  # was 1.1 s here with 10,000 items (every item loaded twice)
    assert len(db.scalar(select(Bill)).items) == 3


def test_item_edit_problem_goes_back_to_the_item(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    db.add(Item(business_id=b.id, name="LED Bulb 9W", unit="pcs", gst_bp=1200))
    db.commit()
    it = db.scalar(select(Item))
    r = web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "item_id": str(it.id), "name": "LED Bulb 9W",
                                     "gst_rate": "12", "hsn": "bad!"}, follow_redirects=False)
    assert r.headers["location"].startswith(f"/app/items/{it.id}?msg=")


def test_save_buttons_say_saving():
    js = open("app/web/static/app.js", encoding="utf-8").read()
    assert 'getAttribute("data-busy")' in js and "e.preventDefault(); return;" in js  # a second tap sends nothing
    base = open("app/web/templates/base.html", encoding="utf-8").read()
    assert "data-saving=\"{{ t('saving') }}\"" in base
