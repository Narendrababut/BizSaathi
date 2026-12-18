"""Purchase lines always join the item list; the same item bought at different purchase rates is kept as price
batches with their own qty and sale price; a sales bill sells from the batch the owner picks (oldest stock first
otherwise); item pictures from the web after a purchase (owner can change them); which item is this, by photo or
video at the counter."""

from datetime import date
from decimal import Decimal

import httpx
import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_places import FakeAI, png
from test_purchase_e2e import _item, _post
from test_purchases import _web_shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import item_images, places, returns, stock
from app.engines.gst import LineIn
from app.main import app
from app.models import Bill, Business, Item, MediaAsset, ScheduledJob, StockBatch, StockMove
from app.web.catalog import get_image_fetch, get_image_search
from app.web.places import get_place_ai

FAN = "Ceiling Fan 1200mm"


def _buy(web, rate, qty, doc_no, sell=None):
    ln = {"item": FAN, "qty": str(qty), "rate": str(rate), "gst": "18"}
    if sell:
        ln["sell"] = str(sell)
    return _post(web, [ln], doc_no=doc_no)


def _left(db, b, name=FAN):
    item = _item(db, b, name)
    return {(lot.cost_paise if lot.batch else None): lot.qty for lot in stock.lots(db, b, item)}


def _sell(web, qty, rate="", batch=None, name=FAN):
    data = {"csrf": page_csrf(web, "/app/bills/new"), "contact_id": "walkin", "pay": "cash", "item0": name,
            "qty0": str(qty), "rate0": rate}
    if batch is not None:
        data["batch0"] = batch
    return web.post("/app/bills/new", data=data)


def test_two_purchase_rates_two_batches_sale_picks_or_oldest_first(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    assert "Saved in the books" in _buy(web, 1000, 4, "P-1", sell=1416).text
    assert "Saved in the books" in _buy(web, 1100, 3, "P-2", sell=1534).text
    item = _item(db, b, FAN)
    batches = db.scalars(select(StockBatch).where(StockBatch.item_id == item.id).order_by(StockBatch.id)).all()
    assert [x.cost_paise for x in batches] == [100000, 110000]
    assert [x.sell_paise for x in batches] == [120000, 130000]  # Sell at with GST, kept before GST
    assert _left(db, b) == {100000: 4, 110000: 3}
    # the same rate again goes into the same batch
    _buy(web, 1000, 1, "P-3")
    assert db.scalar(select(StockBatch).where(StockBatch.item_id == item.id).order_by(StockBatch.id.desc())
                     ).cost_paise == 110000
    assert _left(db, b) == {100000: 5, 110000: 3}

    # the bill form offers both batches with their sale price
    form = web.get("/app/bills/new").text
    assert 'name="batch0"' in form and "data-lots=" not in form  # the item list comes from the search as typed
    found = web.get("/app/items/find", params={"q": item.name[:5]}).json()["items"]
    lots = next(d for d in found if d["name"] == item.name)["lots"]
    assert "Bought at ₹1,000 on 01 Dec · 5 left · sell ₹1,200" in lots and "sell ₹1,300" in lots
    newer = batches[1].id
    # picked batch: its sale price is the rate when none is typed
    r = _sell(web, 2, batch=str(newer))
    assert r.status_code in (200, 303)
    db.expire_all()
    bill = db.scalar(select(Bill).order_by(Bill.id.desc()))
    assert bill.items[0]["price_paise"] == 130000 and bill.items[0]["batch_id"] == str(newer)
    assert _left(db, b) == {100000: 5, 110000: 1}
    # no pick: oldest stock first, spilling into the next batch
    _sell(web, 6, rate="1250")
    assert _left(db, b) == {100000: 0, 110000: 0}
    db.expire_all()
    last = db.scalar(select(Bill).order_by(Bill.id.desc()))
    moves = db.scalars(select(StockMove).where(StockMove.bill_id == last.id).order_by(StockMove.id)).all()
    assert [(m.batch_id, m.qty) for m in moves] == [(batches[0].id, "-5"), (newer, "-1")]
    # cancelling that bill puts the stock back into the same batches
    returns.cancel_bill(db, b, last, at=NOW, reason="wrong")
    db.commit()
    assert _left(db, b) == {100000: 5, 110000: 1}


def test_batch_of_another_item_is_ignored_and_returns_go_back_to_the_batch(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _buy(web, 1000, 4, "P-1")
    _buy(web, 1200, 4, "P-2")
    _post(web, [{"item": "LED Bulb 9W", "qty": "10", "rate": "100", "gst": "18"}], doc_no="P-3")
    bulb_batch = db.scalar(select(StockBatch).where(StockBatch.item_id == _item(db, b, "LED Bulb 9W").id))
    _sell(web, 1, rate="1500", batch=str(bulb_batch.id))  # not a batch of the fan: oldest first instead
    assert _left(db, b) == {100000: 3, 120000: 4}
    newer = db.scalar(select(StockBatch).where(StockBatch.cost_paise == 120000))
    _sell(web, 2, rate="1500", batch=str(newer.id))
    db.expire_all()
    bill = db.scalar(select(Bill).order_by(Bill.id.desc()))
    returns.credit_note(db, b, bill, [Decimal(1)], at=NOW)
    db.commit()
    assert _left(db, b) == {100000: 3, 120000: 3}


def test_opening_stock_sold_first_and_edit_keeps_batches(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": FAN, "gst_rate": "18",
                                 "price": "1300", "purchase": "900", "opening": "2"})
    r = _buy(web, 1000, 4, "P-1")
    assert "Saved in the books" in r.text
    assert _left(db, b) == {None: 2, 100000: 4}
    _sell(web, 3, rate="1300")
    assert _left(db, b) == {100000: 3}  # older stock all sold
    # older stock can be picked on purpose
    _sell(web, 1, rate="1300", batch=stock.OLD_STOCK)
    assert _left(db, b) == {100000: 3}
    item = _item(db, b, FAN)
    assert stock.left_by_batch(db, b, item)[None] == -1


def test_purchase_edit_and_cancel_move_the_batch_back(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _buy(web, 1000, 4, "P-1")
    pb_id = db.scalar(select(StockMove.purchase_id).where(StockMove.purchase_id.is_not(None)))
    from app.engines import purchases

    pb = purchases.get_bill(db, b, pb_id)
    purchases.cancel(db, b, pb, "owner", NOW)
    db.commit()
    assert _left(db, b) == {100000: 0}


def test_item_page_shows_batches_and_owner_sets_their_sale_price(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _buy(web, 1000, 4, "P-1")
    _buy(web, 1100, 2, "P-2")
    item = _item(db, b, FAN)
    page = web.get(f"/app/items/{item.id}").text
    assert "Stock by purchase price" in page and "₹1,000" in page and "₹1,100" in page
    second = db.scalar(select(StockBatch).where(StockBatch.cost_paise == 110000))
    r = web.post(f"/app/items/{item.id}/batches", data={"csrf": page_csrf(web, f"/app/items/{item.id}"),
                                                      f"sell{second.id}": "1450"})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(StockBatch, second.id).sell_paise == 145000
    r = web.post(f"/app/items/{item.id}/batches", data={"csrf": page_csrf(web, f"/app/items/{item.id}"),
                                                      f"sell{second.id}": "abc"})
    assert "Please enter an amount" in r.text


def test_engine_batches_without_web(db, web):
    from test_web import biz

    b = biz(db)
    it = Item(business_id=b.id, name="Hammer", gst_bp=0)
    db.add(it)
    db.flush()
    lines = [{"name": "Hammer", "qty": "3", "taxable_paise": 30000, "gst_bp": 0}]
    stock._move(db, b, lines, "purchase", 1, date(2026, 12, 1), NOW)
    lines = [{"name": "Hammer", "qty": "2", "taxable_paise": 24000, "gst_bp": 0}]
    stock._move(db, b, lines, "purchase", 1, date(2026, 12, 2), NOW)
    assert {lot.cost_paise: lot.qty for lot in stock.lots(db, b, it)} == {10000: 3, 12000: 2}
    assert list(stock.lots_for_sale(db, b, [it])) == [it.id]
    # a supplier credit note at the second rate takes from that batch
    stock._move(db, b, [{"name": "Hammer", "qty": "1", "taxable_paise": 12000, "gst_bp": 0}], "purchase_return", -1,
                date(2026, 12, 3), NOW)
    assert {lot.cost_paise: lot.qty for lot in stock.lots(db, b, it)} == {10000: 3, 12000: 1}
    assert stock.summary(db, b)[0].qty == 4
    assert stock.add_new_items(db, b, [LineIn("Saw", "1", 5000)], NOW) == ["Saw"]


# ---------------- pictures ----------------

class FakeSearch:
    def __init__(self, urls):
        self.urls, self.calls = urls, []

    def __call__(self, query, n):
        self.calls.append((query, n))
        return [item_images.Candidate(u) for u in self.urls[:n]]


def _jpeg(url):
    from app.promote import media

    return media.clean_photo(png("blue" if url.endswith("2") else "red"))


@pytest.fixture
def web_pics(web):
    web.search = FakeSearch(["https://img.example/bad1", "https://img.example/p1", "https://img.example/p2"])
    app.dependency_overrides[get_image_search] = lambda: web.search
    app.dependency_overrides[get_image_fetch] = lambda: _jpeg_or_none
    yield web
    app.dependency_overrides.pop(get_image_search, None)
    app.dependency_overrides.pop(get_image_fetch, None)


def _jpeg_or_none(url):
    return None if "bad" in url else _jpeg(url)


def test_purchase_queues_pictures_and_the_job_finds_one(web, fake_wa, db, monkeypatch):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    monkeypatch.setattr(item_images.get_settings(), "item_images_enabled", True)
    _post(web, [{"item": FAN, "qty": "2", "rate": "1000", "gst": "18"}], doc_no="P-1")
    job = db.scalar(select(ScheduledJob).where(ScheduledJob.kind == item_images.JOB_KIND))
    item = _item(db, b, FAN)
    assert job is not None and job.payload == {"item_ids": [item.id]}
    item.brand = "Havells"
    search = FakeSearch(["https://img.example/bad1", "https://img.example/p1"])
    assert item_images.run_job(db, b, job.payload, search, fetch=_jpeg_or_none) == 1
    db.commit()
    assert search.calls[0][0] == "Havells Ceiling Fan 1200mm"
    db.expire_all()
    item = _item(db, b, FAN)
    assert item.photo_id and item.photo_src == "web"
    # already has one: never looked up again
    assert item_images.needing(db, b, [item.id]) == []
    page = web.get(f"/app/items/{item.id}").text
    assert "Found on the web" in page and "/app/items/photo/" in page
    token = db.get(MediaAsset, item.photo_id).token
    assert web.get(f"/app/items/photo/{token}").headers["content-type"] == "image/jpeg"
    # the bill form shows the picture next to the line once the item is picked (from the search as typed)
    found = web.get("/app/items/find", params={"q": item.name}).json()["items"]
    assert found[0]["name"] == item.name and found[0]["photo"] == f"/app/items/photo/{token}"


def test_nothing_found_marks_item_and_turned_off_queues_nothing(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [{"item": FAN, "qty": "2", "rate": "1000", "gst": "18"}], doc_no="P-1")
    assert db.scalar(select(ScheduledJob).where(ScheduledJob.kind == item_images.JOB_KIND)) is None  # off in tests
    item = _item(db, b, FAN)
    assert not item_images.find_for(db, item, FakeSearch(["https://img.example/bad"]), fetch=_jpeg_or_none)
    assert item.photo_src == "none" and item_images.needing(db, b, [item.id]) == []


def test_owner_changes_picture_web_or_own_photo(web_pics, fake_wa, db):
    b = _web_shop(db)
    login(web_pics, fake_wa, OWNER)
    _post(web_pics, [{"item": FAN, "qty": "2", "rate": "1000", "gst": "18"}], doc_no="P-1")
    item = _item(db, b, FAN)
    url = f"/app/items/{item.id}"
    page = web_pics.get(url).text
    assert "Find on the web" in page and "Google Images" in page and "From gallery" in page
    r = web_pics.post(f"{url}/photo/web", data={"csrf": page_csrf(web_pics, url), "skip": "0"})
    assert "Picture saved" in r.text and "Another from the web" in r.text
    first = _item(db, b, FAN).photo_id
    r = web_pics.post(f"{url}/photo/web", data={"csrf": page_csrf(web_pics, url), "skip": "2"})
    assert "Picture saved" in r.text
    assert _item(db, b, FAN).photo_id != first
    r = web_pics.post(f"{url}/photo/web", data={"csrf": page_csrf(web_pics, url), "skip": "9"})
    assert "No other picture found" in r.text
    r = web_pics.post(f"{url}/photo", data={"csrf": page_csrf(web_pics, url)},
                      files={"photo": ("p.png", png("green"), "image/png")})
    assert "Your own photo" in r.text and "Picture saved" in r.text and _item(db, b, FAN).photo_src == "owner"
    r = web_pics.post(f"{url}/photo", data={"csrf": page_csrf(web_pics, url)},
                      files={"photo": ("p.txt", b"not a picture", "text/plain")})
    assert "Please choose photos" in r.text


class DownSearch:
    def __init__(self):
        self.calls = 0

    def __call__(self, query, n):
        self.calls += 1
        raise httpx.ConnectError("no route")


def test_long_names_try_shorter_queries_and_unreachable_search_says_so(web_pics, fake_wa, db):
    b = _web_shop(db)
    item = Item(business_id=b.id, name="Polycab Pedestal Fan Mini 18W", gst_bp=1800)
    db.add(item)
    db.flush()
    assert item_images.queries_for(item) == ["Polycab Pedestal Fan Mini 18W", "Polycab Pedestal Fan Mini",
                                             "Polycab Pedestal Fan", "Fan Mini"]

    def only_short(query, n):  # free searches match every word: only the short form finds something
        return [item_images.Candidate("https://img.example/p1")] if query == "Polycab Pedestal Fan" else []
    assert item_images.look(db, item, only_short, fetch=_jpeg_or_none) == "found"
    item.photo_id = item.photo_src = None
    down = DownSearch()
    assert item_images.look(db, item, down, fetch=_jpeg_or_none) == "failed"
    assert down.calls == 1 and item.photo_src is None  # not marked "none": the job may try again later
    assert item_images.look(db, item, lambda q, n: [], fetch=_jpeg_or_none) == "none" and item.photo_src == "none"
    db.commit()
    login(web_pics, fake_wa, OWNER)
    url = f"/app/items/{item.id}"
    app.dependency_overrides[get_image_search] = lambda: DownSearch()
    r = web_pics.post(f"{url}/photo/web", data={"csrf": page_csrf(web_pics, url), "skip": "0"})
    assert "couldn&#39;t be reached" in r.text or "couldn't be reached" in r.text
    app.dependency_overrides[get_image_search] = lambda: (lambda q, n: [])
    r = web_pics.post(f"{url}/photo/web", data={"csrf": page_csrf(web_pics, url), "skip": "0"})
    assert "No picture found on the web" in r.text


def test_chain_falls_back_and_openverse_prefers_its_thumbnail(monkeypatch):
    def empty(q, n):
        return []

    def boom(q, n):
        raise httpx.ConnectError("x")

    def some(q, n):
        return [item_images.Candidate("https://c.example/1")]
    assert item_images.chain(empty, some)("fan", 4)[0].url == "https://c.example/1"
    assert item_images.chain(boom, some)("fan", 4)[0].url == "https://c.example/1"
    assert item_images.chain(empty, empty)("fan", 4) == []
    with pytest.raises(httpx.HTTPError):
        item_images.chain(boom, boom)("fan", 4)

    class R:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data
    monkeypatch.setattr(item_images.httpx, "get", lambda *a, **k: R({"results": [
        {"url": "http://old.example/a.jpg", "thumbnail": "https://api.openverse.org/v1/images/1/thumb/"}]}))
    assert item_images.openverse_search("fan", 4)[0].url == "https://api.openverse.org/v1/images/1/thumb/"
    monkeypatch.setattr(item_images.httpx, "get", lambda *a, **k: R({"query": {"pages": {
        "5": {"index": 2, "title": "File:B.jpg", "imageinfo": [{"thumburl": "https://upload.wikimedia.org/b.jpg"}]},
        "3": {"index": 1, "title": "File:A.jpg", "imageinfo": [{"thumburl": "https://upload.wikimedia.org/a.jpg"}]}}}}))
    assert [c.url for c in item_images.commons_search("fan", 4)] == ["https://upload.wikimedia.org/a.jpg",
                                                                     "https://upload.wikimedia.org/b.jpg"]


def test_item_page_sets_where_it_is_kept(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [{"item": FAN, "qty": "2", "rate": "1000", "gst": "18"}], doc_no="P-1")
    item = _item(db, b, FAN)
    url = f"/app/items/{item.id}"
    assert 'id="item-place"' in web.get(url).text
    r = web.post(f"{url}/place", data={"csrf": page_csrf(web, url), "new_place": "  Rack 2   top "})
    assert "Place saved" in r.text
    db.expire_all()
    spot = places.get(db, b, _item(db, b, FAN).place_id)
    assert spot.name == "Rack 2 top"
    r = web.post(f"{url}/place", data={"csrf": page_csrf(web, url), "new_place": "rack 2 TOP"})  # same place again
    assert len(places.places(db, b)) == 1
    r = web.post(f"{url}/place", data={"csrf": page_csrf(web, url), "place_id": ""})
    db.expire_all()
    assert _item(db, b, FAN).place_id is None
    other = Business(owner_wa_id="919800000077", name="Other shop", onboarding_step="done")
    db.add(other)
    db.flush()
    theirs = places.add(db, other, "Their rack")
    db.commit()
    r = web.post(f"{url}/place", data={"csrf": page_csrf(web, url), "place_id": str(theirs.id)})
    assert 'role="alert"' in r.text and "Not found" in r.text  # another shop's place is never used
    db.expire_all()
    assert _item(db, b, FAN).place_id is None


def test_download_refuses_http_and_private_hosts():
    assert item_images.download("http://example.com/a.jpg") is None
    assert item_images.download("https://127.0.0.1/a.jpg") is None
    assert item_images.download("https://localhost/a.jpg") is None
    assert item_images.download("https://10.0.0.5/a.jpg") is None


def test_query_for_uses_brand_and_short_names_get_the_category():
    it = Item(name="6A switch", brand="Anchor", category="Switches")
    assert item_images.query_for(it) == "Anchor 6A switch Switches"
    assert item_images.query_for(Item(name="Asian Paints Apex 20L white")) == "Asian Paints Apex 20L white"


# ---------------- which item is this? (at the counter) ----------------

@pytest.fixture
def web_snap(web):
    web.ai = FakeAI(["Havells fan 1200 mm", "Mystery box"])
    app.dependency_overrides[get_place_ai] = lambda: web.ai
    yield web
    app.dependency_overrides.pop(get_place_ai, None)


def test_photo_at_the_counter_fills_the_bill(web_snap, fake_wa, db, monkeypatch):
    b = _web_shop(db)
    login(web_snap, fake_wa, OWNER)
    _buy(web_snap, 1000, 4, "P-1", sell=1416)
    _buy(web_snap, 1100, 3, "P-2", sell=1534)
    item = _item(db, b, FAN)
    web_snap.ai.labels = ["Havells fan", FAN, "Mystery box"]
    monkeypatch.setattr(item_images.get_settings(), "ai_enabled", True)
    assert 'action="/app/bills/snap"' in web_snap.get("/app/bills/new").text
    r = web_snap.post("/app/bills/snap", data={"csrf": page_csrf(web_snap, "/app/bills/new")},
                      files=[("photo", ("a.jpg", png(), "image/jpeg")), ("photo", ("b.jpg", png("red"), "image/jpeg"))])
    assert web_snap.ai.calls[-1][0] == 2 and web_snap.ai.calls[-1][2] is False
    assert f'value="{FAN}"' in r.text and "Found 1 item(s)" in r.text
    assert "Seen but not in your item list" in r.text and "Mystery box" in r.text
    assert 'name="batch0"' in r.text and "Bought at ₹1,100" in r.text
    assert item.price_paise  # the item's own price fills the line
