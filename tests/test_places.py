"""Where stock is kept: places with photos/video frames, AI suggestions the owner ticks, "where is X?" by name,
voice and photo. Kept per business; staff can use it."""

import io
import re
from datetime import datetime

import pytest
from conftest import NOW
from PIL import Image
from sqlalchemy import select
from test_flow import OWNER
from test_web import OTHER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.ai import shelf
from app.ai.claude import AIError
from app.engines import places, voice
from app.engines.places import PlaceError
from app.main import app
from app.models import Item, ShopPlace, UsageCounter
from app.web.places import get_place_ai


def png(color="white") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(out, "PNG")
    return out.getvalue()


class FakeAI:
    def __init__(self, labels):
        self.labels, self.calls = labels, []

    def see_items(self, images, names, meter=None, one_product=False):
        self.calls.append((len(images), list(names), one_product))
        if meter:
            meter(15)
        if isinstance(self.labels, Exception):
            raise self.labels
        return self.labels


def _items(db, b, *names):
    out = []
    for n in names:
        it = Item(business_id=b.id, name=n, gst_bp=1800)
        db.add(it)
        out.append(it)
    db.flush()
    return out


# ---------------- engine ----------------

def test_add_put_move_and_remove(db, web):
    b = biz(db)
    drill, hammer = _items(db, b, "Drill machine 13mm", "Hammer 500g")
    r3 = places.add(db, b, "  Rack 3   top ", "behind the counter", at=NOW)
    assert r3.name == "Rack 3 top"
    for bad in ("", "Rack 3 top"):
        with pytest.raises(PlaceError):
            places.add(db, b, bad)
    places.put(db, b, r3, [drill.id, hammer.id])
    assert [i.name for i in places.items_at(db, b, r3)] == ["Drill machine 13mm", "Hammer 500g"]
    godown = places.add(db, b, "Godown")
    places.put(db, b, godown, [hammer.id])  # an item is in one place: moved
    assert [i.name for i in places.items_at(db, b, r3)] == ["Drill machine 13mm"]
    assert places.counts(db, b) == {r3.id: 1, godown.id: 1}
    places.remove(db, b, r3)
    db.flush()
    assert drill.place_id is None and places.counts(db, b) == {0: 1, godown.id: 1}


def test_other_shops_items_never_move(db, web):
    b, other = biz(db), biz(db, OTHER)
    (theirs,) = _items(db, other, "Drill")
    p = places.add(db, b, "Rack 1")
    assert places.put(db, b, p, [theirs.id]) == [] and theirs.place_id is None
    assert places.take_off(db, b, p, theirs.id) is None
    assert places.find(db, b, "drill") == []


def test_match_seen_labels():
    a = Item(id=1, name="Asian Paints Apex Exterior 20L")
    c = Item(id=2, name="Cement OPC 53 grade 50kg")
    p = Item(id=3, name="PVC pipe 1 inch")
    seen = places.match_seen(["Cement OPC 53 Grade 50 KGS", "Apex 20L", "PVC pipe 2 inch", "Fevicol",
                              "cement opc 53 grade 50kg"], [a, c, p])
    got = [(s.label, s.item.name if s.item else None, s.sure) for s in seen]
    assert got == [("Cement OPC 53 Grade 50 KGS", "Cement OPC 53 grade 50kg", True),  # same key
                   ("Apex 20L", "Asian Paints Apex Exterior 20L", False),  # words inside: ask
                   ("PVC pipe 2 inch", None, False),  # 2 inch is never 1 inch
                   ("Fevicol", None, False)]  # the repeated cement label is dropped


def test_find_by_words_and_sound(db, web):
    b = biz(db)
    cement, drill = _items(db, b, "Cement 50kg", "Drill machine")
    p = places.add(db, b, "Godown left wall")
    places.put(db, b, p, [cement.id])
    assert [(f.item.name, f.place.name) for f in places.find(db, b, "cement")] == [("Cement 50kg", "Godown left wall")]
    assert [f.item.name for f in places.find(db, b, "50 kg cement")] == ["Cement 50kg"]  # any order, 50 kg = 50kg
    assert [(f.item.name, f.place) for f in places.find(db, b, "drill")] == [("Drill machine", None)]
    assert [f.item.name for f in places.find(db, b, "सीमेंट")] == ["Cement 50kg"]  # spoken Hindi
    assert places.find(db, b, "tiles") == []


def test_ai_answer_labels_and_request():
    names = ["Hammer 500g", "Drill"]
    raw = {"items": [{"label": "STANLEY hammer", "match": "hammer 500g"}, {"label": "Bosch GSB", "match": "Bosch"},
                     {"label": "", "match": ""}, {"label": "Bosch GSB", "match": ""}]}
    assert shelf.labels(raw, names) == ["Hammer 500g", "Bosch GSB"]  # invented match ignored; repeats once
    req = shelf.request([b"a", b"b"], names)
    content = req["messages"][0]["content"]
    assert [c["type"] for c in content] == ["image", "image", "text"] and "Hammer 500g" in content[-1]["text"]
    assert "ONE product" in shelf.request([b"a"], names, one_product=True)["system"][0]["text"]
    assert len(shelf.request([b"x"] * 9, names)["messages"][0]["content"]) == shelf.MAX_IMAGES + 1


class _Resp:
    def __init__(self, text):
        self.content = [type("B", (), {"type": "text", "text": text})()]


def test_claude_see_items_uses_the_cheap_model():
    from app.ai.claude import ClaudeAI

    sent = {}

    class Client:
        class beta:  # noqa: N801
            class messages:  # noqa: N801
                @staticmethod
                def create(**kw):
                    sent.update(kw)
                    r = _Resp('{"items": [{"label": "Hammer", "match": "Hammer 500g"}]}')
                    r.usage, r.stop_reason, r.model = type("U", (), {"input_tokens": 10, "output_tokens": 5})(), \
                        "end_turn", kw["model"]
                    return r

    ai = ClaudeAI(client=Client())
    assert ai.see_items([png()], ["Hammer 500g"]) == ["Hammer 500g"]
    assert sent["model"] == ai.doc_model and "fallbacks" not in sent  # Haiku: no fallbacks


# ---------------- voice ----------------

@pytest.mark.parametrize("said,query", [
    ("where is cement", "cement"), ("Where is the drill machine?", "drill machine"), ("cement kahan hai", "cement"),
    ("paint ka dabba kahan rakha hai", "paint ka dabba"), ("सीमेंट कहाँ है", "सीमेंट"),
    ("சிமெண்ட் எங்கே இருக்கு", "சிமெண்ட்"), ("సిమెంట్ ఎక్కడ ఉంది", "సిమెంట్"), ("hammer item kahan hai", "hammer")])
def test_voice_where(said, query):
    i = voice.understand(said, datetime(2026, 12, 15))
    assert (i.kind, i.query) == ("where", query)


def test_voice_page_and_other_commands_unchanged():
    now = datetime(2026, 12, 15)
    assert voice.understand("open places", now).path == "/app/places"
    assert voice.understand("search Ramesh", now).kind == "search"
    assert voice.understand("Ramesh 500 udhaar", now).kind == "command"


# ---------------- web ----------------

@pytest.fixture
def web_ai(web):
    web.ai = FakeAI(["Drill machine", "Hammer 500 g", "Fevicol SH 1kg"])
    app.dependency_overrides[get_place_ai] = lambda: web.ai
    yield web
    app.dependency_overrides.pop(get_place_ai, None)


def _add_place(client, name="Rack 3", files=None):
    data = {"csrf": page_csrf(client, "/app/places"), "name": name, "note": "next to the counter"}
    return client.post("/app/places", data=data, files=files or [])


def test_web_place_from_photos_owner_ticks_then_finds(web_ai, fake_wa, db):
    b = biz(db)
    drill, hammer, _ = _items(db, b, "Drill machine", "Hammer 500g", "Cement 50kg")
    db.commit()
    login(web_ai, fake_wa, OWNER)
    assert "Where things are" in web_ai.get("/app/more").text
    r = _add_place(web_ai, files=[("photo", ("a.jpg", png(), "image/jpeg")), ("photo", ("b.png", png("red"),
                                                                                         "image/png"))])
    assert r.status_code == 200 and "What is kept at Rack 3?" in r.text
    assert web_ai.ai.calls[0][:1] == (2,) and "Cement 50kg" in web_ai.ai.calls[0][1]
    assert f'value="{drill.id}" checked' in r.text and f'value="{hammer.id}" checked' in r.text  # 500 g = 500g
    assert "Fevicol SH 1kg" in r.text and "not in your item list" in r.text
    db.expire_all()
    assert drill.place_id is None  # nothing saved from the AI yet
    p = db.scalar(select(ShopPlace).where(ShopPlace.business_id == b.id))
    assert p.photo_id and db.scalar(select(UsageCounter.count).where(UsageCounter.business_id == b.id,
                                                                     UsageCounter.kind == "doc_ai")) == 1
    from test_web import csrf_of

    r = web_ai.post(f"/app/places/{p.id}/items", data={"csrf": csrf_of(r.text), "it": [str(drill.id)]})
    assert "Saved: 1 items kept at Rack 3." in r.text
    db.expire_all()
    assert drill.place_id == p.id and hammer.place_id is None
    page = web_ai.get("/app/find?q=drill")
    assert "📍 Rack 3" in page.text and "next to the counter" in page.text and "/app/places/photo/" in page.text
    token = page.text.split("/app/places/photo/")[1].split('"')[0]
    assert web_ai.get(f"/app/places/photo/{token}").headers["content-type"] == "image/jpeg"
    assert "Rack 3" in web_ai.get("/app/items").text
    assert "No item called" in web_ai.get("/app/find?q=tiles").text


def test_web_add_by_name_take_off_and_delete(web_ai, fake_wa, db):
    b = biz(db)
    (drill,) = _items(db, b, "Drill machine 13mm")
    db.commit()
    login(web_ai, fake_wa, OWNER)
    r = _add_place(web_ai, "Godown")
    assert r.status_code == 200 and "Items kept here" in r.text and not web_ai.ai.calls  # no photo: no AI
    p = db.scalar(select(ShopPlace).where(ShopPlace.business_id == b.id))
    csrf = page_csrf(web_ai, f"/app/places/{p.id}")
    assert "not in your item list" in web_ai.post(f"/app/places/{p.id}/items",
                                                  data={"csrf": csrf, "name": "Tiles"}).text
    web_ai.post(f"/app/places/{p.id}/items", data={"csrf": csrf, "name": "drill machine 13 MM"})
    db.expire_all()
    assert drill.place_id == p.id
    web_ai.post(f"/app/places/{p.id}/off", data={"csrf": csrf, "item_id": drill.id})
    db.expire_all()
    assert drill.place_id is None
    pid = p.id
    places.put(db, biz(db), db.get(ShopPlace, pid), [drill.id])
    db.commit()
    assert "Place deleted" in web_ai.post(f"/app/places/{pid}/remove", data={"csrf": csrf}).text
    db.expire_all()
    assert db.get(ShopPlace, pid) is None and db.get(Item, drill.id).place_id is None


def test_web_find_by_photo_and_voice(web_ai, fake_wa, db):
    b = biz(db)
    (cement,) = _items(db, b, "Cement 50kg")
    p = places.add(db, b, "Godown left wall")
    places.put(db, b, p, [cement.id])
    db.commit()
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.labels = ["UltraTech Cement 50 KG"]
    r = web_ai.post("/app/find/photo", data={"csrf": page_csrf(web_ai, "/app/find")},
                    files={"photo": ("c.jpg", png(), "image/jpeg")})
    assert web_ai.ai.calls[-1][0] == 1 and web_ai.ai.calls[-1][2] is True
    assert "In the photo: UltraTech Cement 50 KG" in r.text and "📍 Godown left wall" in r.text
    r = web_ai.post("/app/voice", data={"csrf": page_csrf(web_ai), "text": "cement kahan hai"},
                    follow_redirects=False)
    assert r.headers["location"] == "/app/find?q=cement"


def test_web_without_ai_or_over_limit_or_failing(web_ai, fake_wa, db):
    b = biz(db)
    _items(db, b, "Drill")
    db.commit()
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.labels = AIError("status 500")
    r = _add_place(web_ai, "Rack 1", files=[("photo", ("a.jpg", png(), "image/jpeg"))])
    assert "be read just now" in r.text and "Items kept here" in r.text  # place saved, add by name
    assert "Please choose photos" in _add_place(web_ai, "Rack 2", files=[("photo", ("v.mp4", b"x", "video/mp4"))]).text
    app.dependency_overrides[get_place_ai] = lambda: None
    page = web_ai.get("/app/places")
    assert "switched on" in page.text and "Find by photo" not in page.text
    assert "switched on" in _add_place(web_ai, "Rack 3", files=[("photo", ("a.jpg", png(), "image/jpeg"))]).text


def test_staff_can_use_places_and_other_shop_cannot_see(web_ai, fake_wa, db):
    from test_web import STAFF

    from app.models import StaffUser

    b = biz(db)
    db.add(StaffUser(business_id=b.id, wa_id=STAFF, name="Ravi"))
    (drill,) = _items(db, b, "Drill")
    p = places.add(db, b, "Rack 9")
    db.commit()
    login(web_ai, fake_wa, STAFF)
    assert "Rack 9" in web_ai.get("/app/places").text
    web_ai.post(f"/app/places/{p.id}/items", data={"csrf": page_csrf(web_ai, f"/app/places/{p.id}"),
                                                   "name": "Drill"})
    db.expire_all()
    assert db.get(Item, drill.id).place_id == p.id
    login(web_ai, fake_wa, OTHER)
    assert web_ai.get(f"/app/places/{p.id}").status_code == 404
    assert "Rack 9" not in web_ai.get("/app/places").text and "No item called" in web_ai.get("/app/find?q=drill").text


def test_find_also_matches_short_forms_on_a_big_list(web, fake_wa, db):
    """Phone pass 2026-12-17: "stabilizer 4kva" found only items spelt "Stabilizer", not the owner's "Stblzr 4KVA"
    ones (where-is page and the assistant's find_items)."""
    from app.scripts import seed_items

    login(web, fake_wa, OWNER)
    b = biz(db)
    db.add(Item(business_id=b.id, name="Stblzr 4KVA Zeta"))
    seed_items.seed(db, b, 3000)
    db.commit()
    names = [f.item.name for f in places.find(db, b, "stabilizer 4kva", limit=20)]
    assert "Stblzr 4KVA Zeta" in names
    assert all("4kva" in n.lower() for n in names)


def test_places_page_layout(web, fake_wa, db):
    """Founder screenshot 2026-12-18 ("Better UI required"): the page title was shown twice, the add form filled the
    screen and places were a plain list. Now: search first (no second title), a 3-step start when empty, the add form
    folded behind a button, then counts and the places as cards."""
    login(web, fake_wa, OWNER)
    empty = web.get("/app/places").text
    assert "<h2>📍" not in empty and 'class="findbar"' in empty and "Set up in 3 steps" in empty
    assert '<details class="addbox">' in empty  # folded even with no places
    assert empty.index('class="findbar"') < empty.index('details class="addbox"')
    b = biz(db)
    (drill, _saw) = _items(db, b, "Drill", "Saw")
    p = places.add(db, b, "Rack 1")
    places.put(db, b, p, [drill.id])
    db.commit()
    html = web.get("/app/places").text
    assert "Set up in 3 steps" not in html and f'class="pcard" href="/app/places/{p.id}"' in html
    assert "Items placed" in html and "No place yet" in html and 'data-find="/app/items/find?for=name"' in html
    assert "<h2>📍" not in web.get("/app/find?q=drill").text


def test_all_photos_and_video_frames_are_kept_and_shown(web_ai, fake_wa, db):
    """Founder 2026-12-18: "Video not show in where things". A video arrives as 6 frames (cut on the phone): all of
    them are kept and shown on the place, marked as from the video; before, only the first frame was kept."""
    login(web_ai, fake_wa, OWNER)
    frames = [("photo", (f"frame-{n}.jpg", png(c), "image/jpeg")) for n, c in enumerate(("red", "blue", "green"))]
    data = {"csrf": page_csrf(web_ai, "/app/places"), "name": "Rack 5", "source": "video"}
    web_ai.post("/app/places", data=data, files=frames)
    p = db.scalar(select(ShopPlace).where(ShopPlace.name == "Rack 5"))
    assert p.from_video and len(p.photo_ids) == 3 and p.photo_id == p.photo_ids[0]
    html = web_ai.get(f"/app/places/{p.id}").text
    assert html.count('<img src="/app/places/photo/') == 3 and "From your video: 3 pictures" in html
    for url in re.findall(r'src="(/app/places/photo/[^"]+)"', html):
        assert web_ai.get(url).status_code == 200
    assert "🎥" in web_ai.get("/app/places").text


def test_place_saved_without_photo_reading_is_not_shown_as_an_error(web_ai, fake_wa, db):
    """Flow: a place saved with photos while photo reading is off went to a red "Not saved yet" box."""
    login(web_ai, fake_wa, OWNER)
    app.dependency_overrides[get_place_ai] = lambda: None
    r = _add_place(web_ai, "Rack 6", files=[("photo", ("a.jpg", png(), "image/jpeg"))])
    assert "/app/places/" in str(r.url) and "k=error" not in str(r.url) and "switched on" in r.text
    assert 'id="additem"' in r.text and 'data-pickgo' in r.text
    p = db.scalar(select(ShopPlace).where(ShopPlace.name == "Rack 6"))
    assert p.photo_id and "Save photos" in r.text


def test_place_keeps_its_small_video_and_plays_it(web_ai, fake_wa, db):
    """Founder 2026-12-18: "video capturing is converted in images ... can we correct it": the phone now sends a small
    copy of the video with its frames; it is kept and played (with byte ranges, as phones ask for parts)."""
    login(web_ai, fake_wa, OWNER)
    clip = b"\x1a\x45\xdf\xa3" + bytes(range(256)) * 40
    frames = [("photo", (f"frame-{n}.jpg", png(), "image/jpeg")) for n in range(2)]
    data = {"csrf": page_csrf(web_ai, "/app/places"), "name": "Rack 7", "source": "video"}
    web_ai.post("/app/places", data=data, files=frames + [("video", ("place.webm", clip, "video/webm"))])
    p = db.scalar(select(ShopPlace).where(ShopPlace.name == "Rack 7"))
    assert p.video_id and p.from_video
    html = web_ai.get(f"/app/places/{p.id}").text
    url = re.search(r'<video class="pvideo" src="([^"]+)"', html)[1]
    full = web_ai.get(url)
    assert full.status_code == 200 and full.content == clip and full.headers["content-type"] == "video/webm"
    part = web_ai.get(url, headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.content == clip[:100]
    assert part.headers["content-range"] == f"bytes 0-99/{len(clip)}"
    assert web_ai.get(url, headers={"Range": f"bytes={len(clip) + 5}-"}).status_code == 416
    (drill,) = _items(db, biz(db), "Drill")
    places.put(db, biz(db), p, [drill.id])
    db.commit()
    assert url in web_ai.get("/app/find?q=drill").text
    login(web_ai, fake_wa, OTHER)
    assert web_ai.get(url).status_code == 404


def test_place_video_that_is_not_a_video_is_ignored(web_ai, fake_wa, db):
    login(web_ai, fake_wa, OWNER)
    data = {"csrf": page_csrf(web_ai, "/app/places"), "name": "Rack 8", "source": "video"}
    web_ai.post("/app/places", data=data, files=[("photo", ("f.jpg", png(), "image/jpeg")),
                                                 ("video", ("x.webm", b"<html>nope</html>", "video/webm"))])
    p = db.scalar(select(ShopPlace).where(ShopPlace.name == "Rack 8"))
    assert p.photo_id and p.video_id is None
