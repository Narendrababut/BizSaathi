"""Bulk selection (founder, 2026-12-18: "Item master multiple line item selection is required to bulk delete or add
similar location or add similar picture. Likewise record selection option wherever we do bulk activities"):
☑ Select on a list -> tick rows -> one action for all of them (_bulk.html + app.js [data-bulk])."""

from sqlalchemy import select
from test_batches_pictures import FakeSearch, _jpeg_or_none
from test_flow import OWNER
from test_places import png
from test_web import OTHER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import item_images, places
from app.main import app
from app.models import Item, ScheduledJob
from app.web.catalog import get_image_fetch, get_image_search


def _items(db, b, *names):
    rows = [Item(business_id=b.id, name=n, gst_bp=1800) for n in names]
    db.add_all(rows)
    db.commit()
    return rows


def _bulk(web, action, ids, **data):
    files = data.pop("files", None)
    form = {"csrf": page_csrf(web, "/app/items"), "action": action, "ids": [str(i) for i in ids], **data}
    return web.post("/app/items/bulk", data=form, files=files)


def test_items_list_has_select_and_bar_for_owner_only(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    a, _ = _items(db, biz(db), "Cement bag", "Wire roll")
    html = web.get("/app/items").text
    assert 'data-bulk-toggle="bk-items"' in html and 'id="bk-items"' in html and 'data-bulk' in html
    assert f'class="selbox" name="ids" value="{a.id}" form="bk-items"' in html
    for action in ("labels", "delete", "place", "category", "photo"):
        assert f'name="action" value="{action}"' in html, action
    # the tick boxes sit inside the search results, the bar outside them (search as you type keeps the bar)
    assert html.index('id="lr-items"') < html.index('class="selbox"') < html.index('id="bk-items"')


def test_bulk_remove_only_ticked_items_of_this_shop(web, fake_wa, db):
    login(web, fake_wa, OTHER)
    theirs, = _items(db, biz(db, OTHER), "Their item")
    login(web, fake_wa, OWNER)
    a, b_, c = _items(db, biz(db), "Bolt 1", "Bolt 2", "Bolt 3")
    r = _bulk(web, "delete", [a.id, b_.id, theirs.id])
    assert "2 items removed" in r.text
    db.expire_all()
    assert not db.get(Item, a.id).active and not db.get(Item, b_.id).active and db.get(Item, c.id).active
    assert db.get(Item, theirs.id).active  # another shop's item is never touched
    r = _bulk(web, "delete", [])
    assert "Tick at least one row" in r.text


def test_bulk_place_existing_new_and_none(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    a, b_ = _items(db, b, "Fan 1200", "Fan 900")
    rack = places.add(db, b, "Rack A")
    db.commit()
    r = _bulk(web, "place", [a.id, b_.id], place_id=str(rack.id))
    assert "2 items are now at Rack A" in r.text
    db.expire_all()
    assert db.get(Item, a.id).place_id == rack.id == db.get(Item, b_.id).place_id
    r = _bulk(web, "place", [a.id], new_place="Godown  shelf 2", place_id="")
    db.expire_all()
    spot = db.get(Item, a.id).place_id
    assert "1 items are now at Godown shelf 2" in r.text and places.get(db, b, spot).name == "Godown shelf 2"
    r = _bulk(web, "place", [a.id, b_.id], place_id="0")
    db.expire_all()
    assert "no longer have a place" in r.text and db.get(Item, a.id).place_id is None
    assert "Pick a place" in _bulk(web, "place", [a.id], place_id="").text


def test_bulk_category(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    a, b_ = _items(db, biz(db), "MCB 16A", "MCB 32A")
    assert "2 items are now in Switchgear" in _bulk(web, "category", [a.id, b_.id], category=" Switchgear ").text
    db.expire_all()
    assert db.get(Item, a.id).category == "Switchgear" == db.get(Item, b_.id).category
    assert "no longer have a category" in _bulk(web, "category", [a.id], category="").text
    db.expire_all()
    assert db.get(Item, a.id).category is None


def test_bulk_same_picture_for_all(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    a, b_, c = _items(db, biz(db), "Pipe 1in", "Pipe 2in", "Tap")
    r = _bulk(web, "photo", [a.id, b_.id], files={"photo": ("p.png", png("green"), "image/png")})
    assert "Picture saved for 2 items" in r.text
    db.expire_all()
    pa, pb = db.get(Item, a.id), db.get(Item, b_.id)
    assert pa.photo_id and pa.photo_id == pb.photo_id and pa.photo_src == pb.photo_src == "owner"
    assert db.get(Item, c.id).photo_id is None
    html = web.get("/app/items").text
    assert html.count('src="/app/items/photo/') == 2  # shown on both rows
    r = _bulk(web, "photo", [c.id], files={"photo": ("p.txt", b"not a picture", "text/plain")})
    assert db.get(Item, c.id).photo_id is None and "Please choose photos" in r.text


def test_bulk_web_pictures_are_queued(web, fake_wa, db, monkeypatch):
    app.dependency_overrides[get_image_search] = lambda: FakeSearch(["https://img.example/p1"])
    app.dependency_overrides[get_image_fetch] = lambda: _jpeg_or_none
    try:
        login(web, fake_wa, OWNER)
        b = biz(db)
        a, b_ = _items(db, b, "Havells fan", "Bajaj fan")
        b_.photo_src = "none"  # looked up before, nothing found: the owner asks again
        db.commit()
        assert "Find each one" in web.get("/app/items").text
        assert "turned off" in _bulk(web, "webphoto", [a.id]).text.lower() or \
            db.scalar(select(ScheduledJob).where(ScheduledJob.kind == item_images.JOB_KIND)) is None
        monkeypatch.setattr(item_images.get_settings(), "item_images_enabled", True)
        r = _bulk(web, "webphoto", [a.id, b_.id])
        assert "Looking for pictures of 2 items" in r.text
        job = db.scalar(select(ScheduledJob).where(ScheduledJob.kind == item_images.JOB_KIND))
        assert sorted(job.payload["item_ids"]) == sorted([a.id, b_.id])
    finally:
        app.dependency_overrides.pop(get_image_search, None)
        app.dependency_overrides.pop(get_image_fetch, None)


def test_bulk_labels_opens_labels_for_the_ticked_items(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    a, b_, c = _items(db, biz(db), "Bulb 9W", "Bulb 12W", "Tube 20W")
    r = _bulk(web, "labels", [a.id, c.id])
    assert r.url.path == "/app/items/labels" and f"ids={a.id}" in str(r.url).replace("%2C", ",")
    assert "Bulb 9W" in r.text and "Tube 20W" in r.text and "Bulb 12W" not in r.text


def test_staff_cannot_bulk_change_items(web, fake_wa, db):
    from test_web import STAFF

    login(web, fake_wa, OWNER)
    a, = _items(db, biz(db), "Cement bag")
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    html = web.get("/app/items").text
    assert "bk-items" not in html
    r = web.post("/app/items/bulk", data={"csrf": page_csrf(web, "/app/items"), "action": "delete", "ids": [a.id]})
    db.expire_all()
    assert db.get(Item, a.id).active and r.status_code in (200, 303, 403)


# ---------------- other lists with bulk actions ----------------

def _post_bulk(web, page, url, action, ids, **data):
    return web.post(url, data={"csrf": page_csrf(web, page), "action": action, "ids": [str(i) for i in ids], **data})


def test_place_page_take_off_and_move_many(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    b = biz(db)
    a, b_, c = _items(db, b, "Paint 1L", "Paint 4L", "Brush")
    rack, shelf = places.add(db, b, "Rack A"), places.add(db, b, "Shelf B")
    places.put(db, b, rack, [a.id, b_.id, c.id])
    db.commit()
    html = web.get(f"/app/places/{rack.id}").text
    assert 'id="bk-place"' in html and f'value="{a.id}" form="bk-place"' in html and "Shelf B" in html
    r = _post_bulk(web, f"/app/places/{rack.id}", f"/app/places/{rack.id}/bulk", "move", [a.id, b_.id],
                   to=str(shelf.id))
    assert "2 items are now at Shelf B" in r.text
    db.expire_all()
    assert db.get(Item, a.id).place_id == shelf.id and db.get(Item, c.id).place_id == rack.id
    # off only takes items of THIS place
    r = _post_bulk(web, f"/app/places/{rack.id}", f"/app/places/{rack.id}/bulk", "off", [a.id, c.id])
    assert "1 items taken off" in r.text
    db.expire_all()
    assert db.get(Item, c.id).place_id is None and db.get(Item, a.id).place_id == shelf.id


def test_wanted_list_many_at_once(web, fake_wa, db):
    from app.engines import wanted
    from app.models import WantedItem

    login(web, fake_wa, OWNER)
    b = biz(db)
    rows = [wanted.add(db, b, n, "2") for n in ("Fevicol 1kg", "Asian Paints 20L", "Wire 1.5mm")]
    db.commit()
    html = web.get("/app/wanted").text
    assert 'id="bk-wanted"' in html and html.count('form="bk-wanted"') == 3
    r = _post_bulk(web, "/app/wanted", "/app/wanted/bulk", "ordered", [rows[0].id, rows[1].id])
    assert "Done for 2" in r.text
    db.expire_all()
    assert [db.get(WantedItem, x.id).status for x in rows] == ["ordered", "ordered", "open"]
    _post_bulk(web, "/app/wanted", "/app/wanted/bulk", "drop", [rows[2].id])
    db.expire_all()
    assert db.get(WantedItem, rows[2].id).status == "dropped"


def test_expenses_delete_many(web, fake_wa, db):
    from test_expenses import _add
    from test_purchases import _web_shop

    from app.engines import expenses

    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    for amt in ("100", "200", "300"):
        _add(web, amount=amt)
    rows = expenses.rows(db, b, *_dec())
    assert len(rows) == 3
    html = web.get("/app/expenses?month=2026-12").text
    assert 'id="bk-ex"' in html and html.count('form="bk-ex"') == 3
    ids = [e.voucher.id for e in rows if e.amount in (10000, 20000)]
    r = _post_bulk(web, "/app/expenses?month=2026-12", "/app/expenses/bulk", "delete", ids, month="2026-12")
    assert "2 expenses deleted" in r.text
    db.expire_all()
    left = [e.amount for e in expenses.rows(db, b, *_dec()) if not e.cancelled]
    assert left == [30000]


def _dec():
    from datetime import date

    return date(2026, 12, 1), date(2026, 12, 31)


def test_enquiries_many_lost_or_follow_up(web, fake_wa, db):
    from conftest import NOW

    from app.engines import leads
    from app.models import Lead

    login(web, fake_wa, OWNER)
    b = biz(db)
    rows = [leads.add(db, b, n, f"91980000011{k}", "tiles", NOW) for k, n in enumerate(("Anil", "Bala", "Chitra"))]
    db.commit()
    assert 'id="bk-leads"' in web.get("/app/leads").text
    r = _post_bulk(web, "/app/leads", "/app/leads/bulk", "lost", [rows[0].id, rows[1].id])
    assert "Done for 2" in r.text
    db.expire_all()
    assert [db.get(Lead, x.id).status for x in rows] == ["lost", "lost", "open"]
    _post_bulk(web, "/app/leads", "/app/leads/bulk", "follow", [rows[2].id], follow="2026-12-30")
    db.expire_all()
    assert db.get(Lead, rows[2].id).next_follow_up.date().isoformat() in ("2026-12-30", "2026-12-29")


def test_quotations_many_lost(web, fake_wa, db):
    from test_purchases import _web_shop
    from test_quotes import _quote

    from app.models import Quote

    _web_shop(db)
    login(web, fake_wa, OWNER)
    for _ in range(3):
        _quote(web)
    qs = list(db.scalars(select(Quote).order_by(Quote.id)))
    assert 'id="bk-qt"' in web.get("/app/quotes").text
    r = _post_bulk(web, "/app/quotes", "/app/quotes/bulk", "lost", [qs[0].id, qs[1].id], status="open")
    assert "Done for 2" in r.text
    db.expire_all()
    assert [db.get(Quote, q.id).status for q in qs] == ["lost", "lost", "open"]


def test_select_sits_in_the_list_heading_and_row_buttons_hide_while_ticking(web, fake_wa, db):
    """Founder, 2026-12-18: "Select option ui adjustment is required": Select sits on the list's heading line (not a
    row of its own), says Cancel while ticking, and each row's own buttons are hidden then (data-rowacts)."""
    from app.engines import wanted

    login(web, fake_wa, OWNER)
    b = biz(db)
    for n in ("Fevicol 1kg", "Wire 1.5mm"):
        wanted.add(db, b, n, "2")
    _items(db, b, "Cement bag", "Wire roll")
    db.commit()
    html = web.get("/app/wanted").text
    assert 'class="withsel"' in html and html.index('class="withsel"') < html.index("data-bulk-toggle")
    assert '<div class="actions"><button type="button" class="alt sm" data-bulk-toggle' not in html
    assert 'data-on="✕ Cancel"' in html and html.count("data-rowacts") >= 2
    items = web.get("/app/items").text
    assert 'class="countrow"' in items and 'class="ed" data-rowacts' in items
    css = web.get("/static/web/app.css").text
    assert "body.picking [data-rowacts]{display:none" in css
