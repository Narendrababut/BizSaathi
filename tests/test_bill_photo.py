"""Bill photos: the AI copies the bill, our code adds it up, the owner confirms (WhatsApp Yes/No or the web form)."""

import io

import pytest
from PIL import Image
from sqlalchemy import select
from test_flow import OWNER, Chat
from test_web import csrf_of, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.ai import bill_photo
from app.bot.router import handle_inbound, record_inbound
from app.main import app
from app.models import Bill, Contact, LedgerEntry
from app.web.pages import get_bill_ai


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(out, "PNG")
    return out.getvalue()


SALES = {"kind": "sales", "party": "Ramesh", "paid": False, "total": "1,150",
         "items": [{"name": "Drill machine", "qty": "1", "rate": "950"},
                   {"name": "Drill bits", "qty": "2", "rate": "100"}]}


class FakeAI:
    def __init__(self, answer):
        self.answer, self.images = answer, []

    def read_bill(self, image, shop_name, meter=None):
        self.images.append(image)
        return self.answer


@pytest.fixture
def shop(db, fake_wa):
    c = Chat(db, fake_wa)
    for text in ("hi", None, "Kumar Tools", "coimbatore"):
        c.tap("seg:retail") if text is None else c.say(text)
    return c


def send_photo(c, ai, caption=""):
    c.wa.download_media = lambda media_id: (png(), "image/jpeg")
    c.n += 1
    msg = {"id": f"in{c.n}", "from": OWNER, "type": "image", "image": {"id": "m1", "caption": caption}}
    assert record_inbound(c.db, msg)
    handle_inbound(c.db, c.wa, msg, c.now, ai=ai, stt=None)
    return c.wa.last_text(OWNER)


# ---------------- reading ----------------

def test_draft_parses_copied_numbers_and_adds_up_itself():
    d = bill_photo.to_draft(SALES)
    assert d.items == [{"name": "Drill machine", "qty": "1", "price": 95000},
                       {"name": "Drill bits", "qty": "2", "price": 10000}]
    assert d.total_paise == 115000 and d.written_paise == 115000 and not d.total_differs
    d = bill_photo.to_draft({**SALES, "total": "1,250", "items": SALES["items"] + [
        {"name": "Smudged", "qty": "1", "rate": "?"}, {"name": "", "qty": "1", "rate": "10"},
        {"name": "Big", "qty": "-3", "rate": "10"}]})
    assert d.total_differs and d.skipped == 3 and d.total_paise == 115000
    assert bill_photo.to_draft({"kind": "sales", "items": [{"name": "Tape", "qty": "1.5", "rate": "40.50"}]}
                               ).total_paise == 6075


# ---------------- WhatsApp ----------------

def test_whatsapp_photo_becomes_a_bill_after_yes(shop):
    ai = FakeAI(SALES)
    reply = send_photo(shop, ai)
    assert "Ramesh" in reply and "₹1,150" in reply and ai.images[0][:2] == b"\xff\xd8"  # re-encoded JPEG
    assert shop.db.scalar(select(Bill)) is None  # nothing saved before Yes
    shop.tap("ok:cmd")
    bill = shop.db.scalar(select(Bill))
    assert bill.total_paise == 115000 and not bill.paid
    ramesh = shop.contact("Ramesh")
    assert shop.db.scalar(select(LedgerEntry).where(LedgerEntry.contact_id == ramesh.id)).amount_paise == 115000


def test_whatsapp_photo_warns_when_total_differs_and_caption_names_customer(shop):
    send_photo(shop, FakeAI({**SALES, "party": "", "total": "1,250"}), caption="Suresh")
    texts = shop.wa.texts(OWNER)
    assert any("Total written on the photo: ₹1,250" in t and "₹1,150" in t for t in texts)
    assert "Suresh" in shop.wa.last_text(OWNER)


def test_whatsapp_photo_without_any_name_asks_for_caption(shop):
    assert "caption" in send_photo(shop, FakeAI({**SALES, "party": ""}))


def test_whatsapp_supplier_bill_is_not_saved_yet(shop):
    reply = send_photo(shop, FakeAI({**SALES, "kind": "purchase", "party": "Bosch Distributors"}))
    assert "supplier's bill" in reply and "Bosch Distributors" in reply
    assert shop.db.scalar(select(Bill)) is None


def test_whatsapp_unreadable_and_ai_off(shop):
    assert "couldn't read" in send_photo(shop, FakeAI({"kind": "not_a_bill", "party": "", "items": [],
                                                        "total": "", "paid": False}))
    assert "isn't switched on" in send_photo(shop, None)


# ---------------- web ----------------

@pytest.fixture
def web_ai(web):
    web.ai = FakeAI(SALES)
    app.dependency_overrides[get_bill_ai] = lambda: web.ai
    return web


def upload(web, data=None):
    return web.post("/app/bills/photo", data={"csrf": page_csrf(web, "/app/bills/photo")},
                    files={"photo": ("bill.jpg", data or png(), "image/jpeg")})


def test_web_photo_fills_the_bill_form_then_owner_makes_it(web_ai, fake_wa, db):
    login(web_ai, fake_wa, OWNER)
    assert "Bill from photo" in web_ai.get("/app/bills").text
    r = upload(web_ai)
    assert r.status_code == 200 and "Check every line" in r.text
    assert 'value="Drill machine"' in r.text and 'value="950"' in r.text and 'value="Ramesh"' in r.text
    assert db.scalar(select(Bill)) is None  # the form only
    form = {"csrf": csrf_of(r.text), "new_name": "Ramesh", "item0": "Drill machine", "qty0": "1", "rate0": "950",
            "item1": "Drill bits", "qty1": "2", "rate1": "100"}
    web_ai.post("/app/bills/new", data=form)
    db.expire_all()
    assert db.scalar(select(Bill)).total_paise == 115000


def test_web_photo_picks_existing_customer_and_flags_total(web_ai, fake_wa, db):
    web_ai.chat.say("Ramesh 100")
    db.commit()
    ramesh = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.answer = {**SALES, "total": "1,250"}
    r = upload(web_ai)
    assert f'value="{ramesh.id}" selected' in r.text and "Total written on the photo: ₹1,250" in r.text


def test_web_photo_refusals(web_ai, fake_wa, db):
    login(web_ai, fake_wa, OWNER)
    assert "JPG, PNG or WEBP" in upload(web_ai, b"not an image").text
    web_ai.ai.answer = {**SALES, "kind": "purchase", "party": "Bosch"}
    assert "supplier" in upload(web_ai).text
    app.dependency_overrides[get_bill_ai] = lambda: None
    assert "switched on" in web_ai.get("/app/bills/photo").text
