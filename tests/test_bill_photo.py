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

    def read_bill(self, content, shop_name, meter=None):
        self.images.append(content.data if content.kind != "text" else content.text.encode())
        self.contents = getattr(self, "contents", []) + [content]
        return self.answer


@pytest.fixture
def shop(db, fake_wa):
    c = Chat(db, fake_wa)
    for text in ("hi", None, "Kumar Tools", "coimbatore"):
        c.tap("seg:retail") if text is None else c.say(text)
    return c


def send_photo(c, ai, caption="", data=None, filename=None):
    c.wa.download_media = lambda media_id: (data or png(), "image/jpeg")
    c.n += 1
    if filename:
        msg = {"id": f"in{c.n}", "from": OWNER, "type": "document",
               "document": {"id": "m1", "caption": caption, "filename": filename}}
    else:
        msg = {"id": f"in{c.n}", "from": OWNER, "type": "image", "image": {"id": "m1", "caption": caption}}
    assert record_inbound(c.db, msg)
    handle_inbound(c.db, c.wa, msg, c.now, ai=ai, stt=None)
    return c.wa.last_text(OWNER)


# ---------------- reading ----------------

def test_draft_parses_copied_numbers_and_adds_up_itself():
    d = bill_photo.to_draft(SALES)
    assert [(i["name"], i["qty"], i["price"]) for i in d.items] == [("Drill machine", "1", 95000),
                                                                    ("Drill bits", "2", 10000)]
    assert d.total_paise == 115000 and d.written_paise == 115000 and not d.total_differs
    d = bill_photo.to_draft({**SALES, "total": "1,250", "items": SALES["items"] + [
        {"name": "Smudged", "qty": "1", "rate": "?"}, {"name": "", "qty": "1", "rate": "10"},
        {"name": "Big", "qty": "-3", "rate": "10"}]})
    assert d.total_differs and d.skipped == 3 and d.total_paise == 115000
    assert bill_photo.to_draft({"kind": "sales", "items": [{"name": "Tape", "qty": "1.5", "rate": "40.50"}]}
                               ).total_paise == 6100  # ₹60.75 rounded to the rupee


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
    assert 'href="/app/bills/photo"' in web_ai.get("/app/bills").text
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
    assert f'name="contact_id" value="{ramesh.id}"' in r.text and "Total written on the photo: ₹1,250" in r.text


def test_web_photo_refusals(web_ai, fake_wa, db):
    login(web_ai, fake_wa, OWNER)
    assert "under 12 MB" in upload(web_ai, b"x" * (12 * 1024 * 1024 + 1)).text  # any type is read; size isn't
    web_ai.ai.answer = {**SALES, "kind": "purchase", "party": "Bosch"}
    assert "supplier" in upload(web_ai).text
    app.dependency_overrides[get_bill_ai] = lambda: None
    assert "switched on" in web_ai.get("/app/bills/photo").text


# ---------------- any document, visiting cards, GST ----------------

CARD = {"kind": "card", "paid": False, "total": "", "items": [],
        "party": {"name": "Anil Kumar", "company": "Anil Electricals", "phone": "98400 12345",
                  "email": "Anil@Example.com", "gstin": "", "address": "4 Anna Salai, Chennai"}}


def xlsx() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["Item", "Qty", "Rate"])
    wb.active.append(["Angle grinder", 2, 1800])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def docx() -> bytes:
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:p><w:r><w:t>Order: 5 x Hammer @ 250</w:t></w:r></w:p>"
                                        "</w:document>")
    return out.getvalue()


def test_prepare_detects_file_types_from_bytes():
    assert bill_photo.prepare(b"%PDF-1.7 fake", "x.bin").kind == "pdf"
    assert bill_photo.prepare(png(), "card.png").kind == "image"
    x = bill_photo.prepare(xlsx(), "order.xlsx")
    assert x.kind == "text" and "Angle grinder,2,1800" in x.text
    assert "5 x Hammer @ 250" in bill_photo.prepare(docx(), "order.docx").text
    assert "Hammer" in bill_photo.prepare(b"Item,Qty\nHammer,5\n", "o.csv").text
    assert bill_photo.prepare(b"\x00\x01\x02binary", "x.exe") is None and bill_photo.prepare(b"", "") is None
    req = bill_photo.request(bill_photo.prepare(b"%PDF-1.7 fake"), "Shop")
    assert req["messages"][0]["content"][0]["type"] == "document"


def test_card_draft_details():
    d = bill_photo.to_draft(CARD)
    assert d.kind == "card" and d.details["phone"] == "919840012345" and d.details["email"] == "anil@example.com"
    assert d.party == "Anil Kumar" and d.items == []


def test_whatsapp_visiting_card_saves_customer_without_consent(shop):
    reply = send_photo(shop, FakeAI(CARD))
    assert "Anil Kumar" in reply and "Anil Electricals" in reply
    shop.tap("ok:cmd")
    c = shop.contact("Anil Kumar")
    assert c.company == "Anil Electricals" and c.wa_id == "919840012345" and c.address.startswith("4 Anna")
    assert c.opted_in_at is None and "consent" in shop.wa.last_text(OWNER)


def test_whatsapp_pdf_order_becomes_gst_invoice_for_gst_shop(shop):
    from app.engines.gst import gstin_checksum

    b = shop.business
    b.gstin, b.state_code = "33AAPFU0939F1Z" + gstin_checksum("33AAPFU0939F1Z"), "33"
    shop.db.commit()
    buyer = "33ABCDE1234F1Z" + gstin_checksum("33ABCDE1234F1Z")
    order = {"kind": "order", "paid": False, "total": "",
             "party": {"name": "", "company": "Ravi Hardware", "phone": "", "email": "", "gstin": buyer,
                       "address": "Madurai"},
             "items": [{"name": "Drill", "hsn": "8467", "qty": "2", "unit": "pcs", "rate": "1000", "discount": "10%",
                        "gst_rate": "18"}]}
    ai = FakeAI(order)
    reply = send_photo(shop, ai, data=b"%PDF-1.7 fake order", filename="PO-17.pdf")
    assert ai.contents[0].kind == "pdf" and "Ravi Hardware" in reply and "₹2,124" in reply
    shop.tap("ok:cmd")
    bill = shop.db.scalar(select(Bill))
    assert bill.invoice_no and bill.cgst_paise == bill.sgst_paise == 16200 and bill.total_paise == 212400
    assert shop.contact("Ravi Hardware").gstin == buyer


def test_web_visiting_card_fills_new_customer_form(web_ai, fake_wa, db):
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.answer = CARD
    r = web_ai.post("/app/customers/scan", data={"csrf": page_csrf(web_ai, "/app/customers/scan")},
                    files={"photo": ("card.jpg", png(), "image/jpeg")})
    assert 'value="Anil Kumar"' in r.text and 'value="9840012345"' in r.text and 'value="Anil Electricals"' in r.text
    assert db.scalar(select(Contact).where(Contact.name == "Anil Kumar")) is None  # not saved yet
    web_ai.post("/app/customers/new", data={"csrf": csrf_of(r.text), "name": "Anil Kumar", "phone": "9840012345",
                                            "company": "Anil Electricals", "address": "4 Anna Salai"})
    db.expire_all()
    c = db.scalar(select(Contact).where(Contact.name == "Anil Kumar"))
    assert c.company == "Anil Electricals" and c.opted_in_at is None


def test_web_excel_bill_is_read_free_without_ai(web_ai, fake_wa, db):
    """A spreadsheet with an Item/Qty/Rate header is read by our own code: the AI is never called."""
    login(web_ai, fake_wa, OWNER)
    r = web_ai.post("/app/bills/photo", data={"csrf": page_csrf(web_ai, "/app/bills/photo")},
                    files={"photo": ("order.xlsx", xlsx(), "application/octet-stream")})
    assert not getattr(web_ai.ai, "contents", None)
    assert 'value="Angle grinder"' in r.text and 'value="1800"' in r.text


def test_web_free_text_order_goes_to_ai_with_buyer(web_ai, fake_wa, db):
    """Free text the plain reader can't turn into lines (no qty x rate) still goes to the AI."""
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.answer = {"kind": "order", "paid": False, "total": "3,600",
                        "party": {"name": "Kumar", "company": "Kumar Tools", "phone": "", "email": "", "gstin": "",
                                  "address": "Coimbatore"},
                        "items": [{"name": "Angle grinder", "hsn": "", "qty": "2", "unit": "pcs", "rate": "1800",
                                   "discount": "", "gst_rate": ""}]}
    note = b"Please send two angle grinders at 1800 each to Kumar Tools, Coimbatore."
    r = web_ai.post("/app/bills/photo", data={"csrf": page_csrf(web_ai, "/app/bills/photo")},
                    files={"photo": ("order.txt", note, "text/plain")})
    assert web_ai.ai.contents[0].kind == "text" and 'value="Angle grinder"' in r.text
    assert 'value="Kumar Tools"' in r.text and 'value="Coimbatore"' in r.text and "Total written" not in r.text
