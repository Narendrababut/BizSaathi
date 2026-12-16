"""Draft bills from the camera (video frames, live camera, goods on the counter) and from speech. The AI only copies
names and quantities; rates not seen or said come from the item list; nothing is saved until the owner saves."""

import pytest
from sqlalchemy import select
from test_bill_photo import FakeAI, png
from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.ai import bill_photo
from app.billing import plans
from app.engines import voice
from app.main import app
from app.models import Bill, Item, PurchaseBill
from app.web.lines import fill_from_items
from app.web.pages import get_bill_ai

GOODS = {"kind": "goods", "party": {"name": "", "company": "", "phone": "", "email": "", "gstin": "", "address": ""},
         "total": "", "paid": False, "doc_no": "", "doc_date": "", "ref_no": "",
         "items": [{"name": "Cement bag", "code": "", "hsn": "", "qty": "2", "unit": "", "rate": "", "discount": "",
                    "gst_rate": ""},
                   {"name": "Paint bucket", "code": "", "hsn": "", "qty": "1", "unit": "", "rate": "", "discount": "",
                    "gst_rate": ""}]}


def _items(db, business=None):
    b = business or biz(db)
    db.add_all([Item(business_id=b.id, name="Cement bag", unit="bag", hsn="2523", gst_bp=2800, price_paise=40000,
                     purchase_paise=34000),
                Item(business_id=b.id, name="Wall putty", price_paise=90000)])
    db.commit()


# ---------------- pure ----------------

def test_goods_lines_keep_no_rate_documents_do_not():
    d = bill_photo.to_draft(GOODS)
    assert [(i["name"], i["qty"], i["price"]) for i in d.items] == [("Cement bag", "2", 0), ("Paint bucket", "1", 0)]
    assert d.skipped == 0 and d.total_paise == 0 and not d.total_differs
    sales = {**GOODS, "kind": "sales"}
    assert bill_photo.to_draft(sales).skipped == 2  # a document line without a readable rate is skipped as before
    assert bill_photo.to_draft(sales, rate_later=True).skipped == 0  # spoken: the rate comes from the item list
    assert not bill_photo.doubtful(GOODS) and not bill_photo.doubtful(sales, rate_later=True)


def test_requests_for_video_and_speech():
    req = bill_photo.request(bill_photo.Content("image", data=png(), pages=[png()], source="video",
                                                hints=["Cement bag"]), "Kumar Tools")
    content = req["messages"][0]["content"]
    assert [b["type"] for b in content] == ["image", "image", "text", "text"]
    assert "Cement bag" in content[2]["text"] and "frames" in content[3]["text"] and "ONCE" in content[3]["text"]
    req = bill_photo.request(bill_photo.spoken("purchase from Sharma cement 10 bags 380", ["Cement bag"]), "Kumar")
    assert "SAID" in req["system"][0]["text"] and "Kumar" in req["system"][0]["text"]
    assert "Sharma" in req["messages"][0]["content"][-1]["text"]
    plain = bill_photo.request(bill_photo.Content("image", data=png()), "Kumar")["messages"][0]["content"]
    assert len(plain) == 2 and plain[-1]["text"] == "Read this document."  # documents: unchanged


def test_rates_from_item_list(db, web):
    _items(db)
    items = db.scalars(select(Item)).all()
    rows = [{"name": "cement bag", "qty": "2", "rate": ""}, {"name": "Wall putty", "qty": "1", "rate": "950"},
            {"name": "Paint bucket", "qty": "1", "rate": ""}]
    assert fill_from_items(rows, items) == (1, 1)
    assert rows[0]["rate"] == "400" and rows[0]["hsn"] == "2523" and rows[0]["gst"] == "28"
    assert rows[1]["rate"] == "950"  # a rate read or said is never replaced
    rows = [{"name": "Cement bag", "qty": "2", "rate": ""}]
    assert fill_from_items(rows, items, purchase=True) == (1, 0) and rows[0]["rate"] == "340"


@pytest.mark.parametrize("said,yes", [
    ("purchase from Sharma Traders cement 10 bags 380", True), ("शर्मा ट्रेडर्स से खरीदा सीमेंट 10 बैग 380", True),
    ("ஷர்மா டிரேடர்ஸிடம் வாங்கினேன் சிமெண்ட் 10 மூட்டை", True), ("శర్మ నుండి కొన్నాను సిమెంట్ 10", True),
    ("show purchases", False), ("purchase", False), ("Ramesh 500 udhaar", False),
])
def test_purchase_words(said, yes):
    assert voice.purchase_said(said) is yes


# ---------------- web: camera ----------------

@pytest.fixture
def web_ai(web):
    web.ai = FakeAI(GOODS)
    app.dependency_overrides[get_bill_ai] = lambda: web.ai
    return web


def _upload(client, source="video", bill_type="sales", n=3, path="/app/bills/photo"):
    return client.post(path, data={"csrf": page_csrf(client, path), "source": source, "bill_type": bill_type},
                       files=[("photo", (f"frame-{i}.jpg", png(), "image/jpeg")) for i in range(n)])


def test_page_offers_video_live_camera_and_voice(web_ai, fake_wa):
    login(web_ai, fake_wa, OWNER)
    page = web_ai.get("/app/bills/photo")
    assert "data-live-open" in page.text and "data-video-pick" in page.text and 'name="source"' in page.text
    assert "come from your item list" in page.text
    assert "camera=(self)" in page.headers["Permissions-Policy"]
    app.dependency_overrides[get_bill_ai] = lambda: None
    assert "data-live-open" not in web_ai.get("/app/bills/photo").text  # video/goods need the AI


def test_video_of_goods_drafts_a_sales_bill_with_item_prices(web_ai, fake_wa, db):
    _items(db)
    login(web_ai, fake_wa, OWNER)
    r = _upload(web_ai)
    assert r.status_code == 200 and "Drafted from what the camera saw" in r.text
    assert 'value="Cement bag"' in r.text and 'value="400"' in r.text and 'value="Paint bucket"' in r.text
    assert "Rate taken from your item list for 1 line" in r.text and "1 line(s) have no rate yet" in r.text
    content = web_ai.ai.contents[-1]
    assert content.source == "video" and len(content.pages) == 2 and "Cement bag" in content.hints
    assert db.scalar(select(Bill)) is None  # only the form: the owner saves
    used, _ = plans.usage(db, biz(db), "doc_ai", web_ai.chat.now)
    assert used == 1  # all frames together = one AI read


def test_video_of_goods_as_purchase(web_ai, fake_wa, db):
    _items(db)
    login(web_ai, fake_wa, OWNER)
    r = _upload(web_ai, bill_type="purchase")
    assert r.status_code == 200 and "Drafted from what the camera saw" in r.text and 'value="340"' in r.text
    assert db.scalar(select(PurchaseBill)) is None


def test_plain_photos_are_not_video(web_ai, fake_wa, db):
    login(web_ai, fake_wa, OWNER)
    _upload(web_ai, source="", n=1)
    assert web_ai.ai.contents[-1].source == ""


# ---------------- web: voice ----------------

def _say(client, text):
    return client.post("/app/voice", data={"text": text, "csrf": page_csrf(client, "/app/voice")},
                       follow_redirects=False)


SPOKEN_PURCHASE = {**GOODS, "kind": "purchase", "party": {**GOODS["party"], "company": "Sharma Traders"},
                   "items": [{**GOODS["items"][0], "qty": "10", "rate": "380"}]}


def test_spoken_purchase_opens_the_purchase_form(web_ai, fake_wa, db):
    _items(db)
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.answer = SPOKEN_PURCHASE
    r = _say(web_ai, "purchase from Sharma Traders tiles 10 boxes")  # not in the item list, no rate said: AI
    assert r.status_code == 200 and "Filled in from what you said" in r.text
    assert 'value="Sharma Traders"' in r.text and 'value="380"' in r.text and 'value="10"' in r.text
    assert web_ai.ai.contents[-1].source == "voice" and "Cement bag" in web_ai.ai.contents[-1].hints
    assert db.scalar(select(PurchaseBill)) is None
    used, _ = plans.usage(db, biz(db), "ai", web_ai.chat.now)
    assert used == 1


def test_spoken_purchase_of_known_items_needs_no_ai(web_ai, fake_wa, db):
    _items(db)
    login(web_ai, fake_wa, OWNER)
    r = _say(web_ai, "purchase from Sharma Traders cement 10 bags 380")
    assert r.status_code == 200 and "Filled in from what you said" in r.text
    assert 'value="Sharma Traders"' in r.text and 'value="Cement bag"' in r.text and 'value="380"' in r.text
    assert not getattr(web_ai.ai, "contents", None)  # our own reader: free, no AI unit
    assert plans.usage(db, biz(db), "ai", web_ai.chat.now)[0] == 0


def test_spoken_bill_without_prices_takes_item_prices(web_ai, fake_wa, db):
    _items(db)
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.answer = {**GOODS, "kind": "sales", "party": {**GOODS["party"], "name": "Ramesh"}}
    r = _say(web_ai, "bill Ramesh 2 cement bags 1 paint bucket")
    assert r.status_code == 200 and 'value="Ramesh"' in r.text and 'value="400"' in r.text
    assert "Rate taken from your item list" in r.text and db.scalar(select(Bill)) is None


def test_spoken_bill_with_prices_needs_no_ai(web_ai, fake_wa, db):
    login(web_ai, fake_wa, OWNER)
    r = _say(web_ai, "bill Ramesh sugar 2 x 45")
    assert r.status_code == 200 and 'value="45"' in r.text and not web_ai.ai.images  # our own parser read it


def test_spoken_purchase_without_ai(web, fake_wa):
    app.dependency_overrides[get_bill_ai] = lambda: None
    login(web, fake_wa, OWNER)
    r = _say(web, "purchase from Sharma Traders cement 10 bags 380")  # AI off: our own reader fills the form
    assert r.status_code == 200 and 'value="Sharma Traders"' in r.text and 'value="380"' in r.text
    assert 'value="cement"' in r.text and 'value="10"' in r.text
    assert "Sorry, I didn" in _say(web, "purchase from Sharma Traders").text
