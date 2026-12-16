"""Overnight phone-size pass (2026-12-17) on a shop with 10,000 items: the stock page was 1.3 MB with every item and
no search, Home and the wanted list worked out the stock of all 10,000 items twice just to count low ones, and a
bill saved for a customer with no number (or a walk-in) said "hasn't agreed to WhatsApp reminders yet"."""

import re
import time

from sqlalchemy import select
from test_flow import OWNER
from test_save_routes import _bill
from test_web import biz, login
from test_web import web as web  # noqa: F401 - fixture

from app.engines import stock
from app.models import Contact, Item
from app.scripts import seed_items


def _big_shop(db, n=10000):
    b = biz(db)
    seed_items.seed(db, b, n)
    db.commit()
    return b


def test_stock_page_shows_a_page_of_rows_with_search_and_filters(web, fake_wa, db):
    b = _big_shop(db)
    login(web, fake_wa, OWNER)
    t = time.perf_counter()
    r = web.get("/app/stock")
    assert r.status_code == 200 and len(r.content) < 200_000 and time.perf_counter() - t < 5
    assert len(re.findall(r'href="/app/stock/\d+"', r.text)) == 300 and "Showing 300 of 10000 items" in r.text
    assert 'name="q"' in r.text and 'href="/app/stock?show=in"' in r.text
    rows = stock.summary(db, b)
    assert f"{sum(x.value_paise for x in rows) // 100:,}"[-3:] in r.text  # value is still of every item
    found = web.get("/app/stock?q=stblzr+4kva").text
    names = re.findall(r'href="/app/stock/\d+">([^<]+)</a>', found)
    assert names and all("stblzr" in n.lower() or "stabili" in n.lower() for n in names[:5])
    inside = web.get("/app/stock?show=in").text
    on_hand = sum(1 for x in rows if x.qty > 0)
    assert len(re.findall(r'href="/app/stock/\d+"', inside)) == min(on_hand, 300)
    assert "No items match" in web.get("/app/stock?q=zzzzqqq").text


def test_low_stock_is_worked_out_only_for_items_with_a_level(web, fake_wa, db):
    b = _big_shop(db, 2000)
    items = list(db.scalars(select(Item).where(Item.business_id == b.id).limit(3)))
    items[0].reorder_level, items[1].reorder_level = "1000", "0"
    db.commit()
    low = stock.low_rows(db, b)
    assert [r.item.id for r in low] == [r.item.id for r in stock.summary(db, b) if r.low]
    assert items[0].id in [r.item.id for r in low]
    login(web, fake_wa, OWNER)
    assert web.get("/app").status_code == 200 and web.get("/app/wanted").status_code == 200
    assert items[0].name in web.get("/app/wanted").text


def test_items_page_stock_column_matches_the_stock_page(web, fake_wa, db):
    b = _big_shop(db, 500)
    login(web, fake_wa, OWNER)
    shown = {r.item.name: r.qty for r in stock.summary(db, b)}
    html = web.get("/app/items?q=fan").text
    assert web.get("/app/items").status_code == 200
    for name in re.findall(r"<td>([^<]*Fan[^<]*)</td>", html)[:3]:
        assert name in shown


def test_bill_for_a_customer_without_a_number_says_so(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _bill(web, send="1")
    msg = web.get(r.headers["location"]).text
    assert "hasn&#39;t agreed" not in msg and "hasn't agreed" not in msg
    assert "Ramesh has no WhatsApp number here, so the bill wasn" in msg and "use Share below" in msg
    r = _bill(web, new_name="", contact_id="walkin", pay="cash", send="1")
    html = web.get(r.headers["location"]).text
    assert "WhatsApp number" not in html.split("Bill saved")[0] and "agreed" not in html


def test_bill_for_a_customer_with_a_number_but_no_consent_still_says_that(web, fake_wa, db):
    b = biz(db)
    c = Contact(business_id=b.id, name="Suresh", wa_id="919822222222")
    db.add(c)
    db.commit()
    login(web, fake_wa, OWNER)
    r = _bill(web, new_name="", contact_id=str(c.id), send="1")
    assert "agreed to WhatsApp" in web.get(r.headers["location"]).text


def test_paid_more_than_owed_shows_an_advance_not_minus(web, fake_wa, db):
    """Before: 'Balance due -₹750' on the customer page and the list."""
    from test_web import page_csrf

    login(web, fake_wa, OWNER)
    b = biz(db)
    c = Contact(business_id=b.id, name="Kannan")
    db.add(c)
    db.commit()
    csrf = page_csrf(web, f"/app/customers/{c.id}")
    web.post(f"/app/customers/{c.id}/entry", data={"kind": "credit", "amount": "1250", "csrf": csrf})
    r = web.post(f"/app/customers/{c.id}/entry", data={"kind": "payment", "amount": "2000", "csrf": csrf})
    assert "They have now paid ₹750 in advance" in r.text and "-₹750" not in r.text
    assert "Paid in advance (you owe them)" in r.text
    assert "Advance ₹750" in web.get("/app/customers").text
