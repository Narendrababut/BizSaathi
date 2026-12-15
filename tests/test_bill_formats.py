"""Supplier bills in the layouts owners sent (all made up in supplier_doc.py): small billing software (one row per
item, "Taxable Price/ Unit"), Tally (boxed header, serial glued to the code, two pages, GST only in the footer),
a printed estimate without GST over two photos, and a handwritten cash bill over three photos (AI)."""

import io

import supplier_doc as sd
from PIL import Image
from test_bill_photo import FakeAI
from test_flow import OWNER
from test_purchases import _form_of, _web_shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.ai import bill_photo
from app.engines import doc_reader, ocr
from app.main import app
from app.web.pages import get_bill_ai


def _read(text: str) -> dict:
    return doc_reader.read(text, "text", sd.BUYER_GSTIN, "", sd.BUYER, purchase=True)


def _photo(color: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (60, 80), color).save(out, "JPEG")
    return out.getvalue()


def _lines(r: dict) -> list[tuple]:
    return [(i["name"], i["qty"], i["rate"], i["discount"], i["gst_rate"]) for i in r["items"]]


# ---------------- digital documents (no AI) ----------------

def test_small_software_invoice_takes_the_taxable_rate_not_the_list_price():
    r = _read(sd.text_small_invoice())
    assert r["kind"] == "purchase" and r["party"]["company"] == sd.SMALL_SELLER
    assert (r["doc_no"], r["doc_date"]) == ("31207", "2026-11-14")
    got = [(i["code"], i["qty"], i["rate"], i["hsn"], i["gst_rate"]) for i in r["items"]]
    assert got == [(name.split()[0], str(q), f"{rate // 100}.{rate % 100:02d}", hsn, "18")
                   for name, _, hsn, _, q, rate in sd.SMALL_ITEMS]
    assert r["items"][0]["name"] == "VD20668 Brushless Cordless Impact Drill"  # second row joined
    assert doc_reader._adds_up(r["items"], r["total"])  # "₨ 23,182.5" read as the total


def test_tally_two_page_invoice_reads_every_line_and_the_footer_gst():
    r = _read(sd.text_tally_invoice())
    assert r["kind"] == "purchase" and r["party"]["company"] == sd.TALLY_SELLER
    assert (r["doc_no"], r["doc_date"]) == ("11122026KT-1", "2026-12-11")  # value under the box; "11-Dec-26"
    names = [i["name"] for i in r["items"]]
    assert len(names) == len(sd.TALLY_ITEMS)
    assert names[3] == "GW12 GEAR WRENCH COMBINATION SPANNER"  # short row starting under "Sl" + its 2nd row
    assert names[9] == "1735 ANGLE HANDLE" and names[12] == "PACKING FORWARDING"  # "101735", "13PACKING"
    assert _lines(r)[0] == ("HD6110 SDS HAMMER DRILL STEELCO", "10", "82.00", "38%", "18")  # "82.00 NOS" split
    assert r["items"][0]["unit"] == "NOS" and r["items"][0]["code"] == "HD6110"
    assert {i["gst_rate"] for i in r["items"]} == {"18"}  # from "CGST @ 9%" + "SGST @ 9%"
    assert _num(r["total"]) == sd.TALLY_TOTAL  # the "Total ... ī" line, not the HSN summary's tax total
    assert doc_reader._adds_up(r["items"], r["total"])


def test_tally_proforma_is_a_purchase_too():
    r = _read(sd.text_tally_invoice(title="PROFORMA INVOICE"))
    assert r["kind"] == "purchase" and len(r["items"]) == len(sd.TALLY_ITEMS)


def _num(text: str) -> int:
    return round(float(text.replace(",", "")) * 100)


# ---------------- photos: several pages of one bill ----------------

def test_estimate_photos_read_as_one_bill_without_gst(monkeypatch):
    pages = sd.estimate_pages()
    by_photo = {_photo("white"): pages[0], _photo("gray"): pages[1]}
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_text", lambda data: by_photo[data])
    content = bill_photo.prepare_pages([(p, f"p{n}.jpg") for n, p in enumerate(by_photo)])
    # prepare() re-encodes photos: map the cleaned bytes back to the page texts
    cleaned = [content.data, *content.pages]
    by_photo.update({c: t for c, t in zip(cleaned, pages, strict=True)})
    d, how = bill_photo.read(content, sd.BUYER, sd.BUYER_GSTIN, "", None, lambda: False, purchase=True)
    assert how == "free" and d.kind == "purchase"
    assert [i["name"] for i in d.items] == [n for n, *_ in sd.ESTIMATE_ITEMS]  # page 1 then page 2
    assert all(i["gst_bp"] == 0 for i in d.items) and d.items[5]["unit"] == "pkt"
    assert d.written_paise == d.total_paise == sd.ESTIMATE_TOTAL  # total printed only on page 2
    assert (d.doc_no, d.doc_date, d.party) == ("5150", "2026-10-26", "")  # no seller printed: owner types it


def test_one_page_of_a_two_page_estimate_is_not_trusted(monkeypatch):
    """Page 1 alone has no total: never used without the owner's check (goes to the AI or the owner)."""
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_text", lambda data: sd.estimate_pages()[0])
    content = bill_photo.prepare_pages([(_photo("white"), "p1.jpg")])
    assert bill_photo.read_photo_free(content, sd.BUYER_GSTIN, "", sd.BUYER) is None


HANDWRITTEN = {  # what the AI copies from a handwritten cash bill (front, front again, back)
    "kind": "purchase", "party": {"name": "", "company": "SAKTHI HARDWARE", "phone": "9840000001", "email": "",
                                  "gstin": "", "address": ""},
    "items": [{"name": "Sanding disc", "code": "", "hsn": "", "qty": "1", "unit": "", "rate": "580",
               "discount": "", "gst_rate": ""},
              {"name": "Ball valve 1/2", "code": "", "hsn": "", "qty": "2", "unit": "", "rate": "220",
               "discount": "", "gst_rate": ""},
              {"name": "Ball valve 1/2", "code": "", "hsn": "", "qty": "1", "unit": "", "rate": "250",
               "discount": "", "gst_rate": ""},
              {"name": "Copper wire", "code": "", "hsn": "", "qty": "6", "unit": "kg", "rate": "200",
               "discount": "", "gst_rate": ""}],
    "total": "2470", "paid": True, "doc_no": "", "doc_date": "2026-11-05", "ref_no": ""}


def test_handwritten_bill_over_three_photos_is_one_ai_reading():
    ai = FakeAI(HANDWRITTEN)
    content = bill_photo.prepare_pages([(_photo(c), f"{c}.jpg") for c in ("white", "gray", "black")])
    used = []
    d, how = bill_photo.read(content, sd.BUYER, sd.BUYER_GSTIN, "", ai, lambda: used.append(1) or True,
                             purchase=True)
    assert how == "ai" and len(used) == 1  # one bill-reading unit for all three photos
    assert len(ai.contents) == 1 and len(ai.contents[0].pages) == 2
    assert d.total_paise == d.written_paise == 247000 and d.items[3]["unit"] == "kg"
    req = bill_photo.request(content, sd.BUYER)
    blocks = req["messages"][0]["content"]
    assert [b["type"] for b in blocks] == ["image", "image", "image", "text"]
    assert "3 pages of ONE document" in blocks[-1]["text"]
    system = req["system"][0]["text"]
    assert "carried forward" in system and "2x220" in system and "kg" in system


def test_pdf_and_photos_together_reads_the_first_file_only():
    content = bill_photo.prepare_pages([(sd.pdf(sd.text_invoice()), "a.pdf"), (_photo("white"), "b.jpg")])
    assert content.kind == "pdf" and content.pages == []


def test_upload_page_takes_several_photos(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    page = web.get("/app/purchases/upload").text
    assert 'multiple data-shrink data-pages="{n} pages of one bill"' in page
    web.ai = FakeAI(HANDWRITTEN)
    app.dependency_overrides[get_bill_ai] = lambda: web.ai
    try:
        r = web.post("/app/purchases/upload", data={"csrf": page_csrf(web, "/app/bills/photo")},
                     files=[("photo", ("front.jpg", _photo("white"), "image/jpeg")),
                            ("photo", ("back.jpg", _photo("gray"), "image/jpeg"))])
    finally:
        app.dependency_overrides.pop(get_bill_ai, None)
    assert r.status_code == 200 and len(web.ai.contents[0].pages) == 1
    form = _form_of(r.text)
    assert form["s_name"] == "SAKTHI HARDWARE" and form["item3"] == "Copper wire" and form["qty3"] == "6"


def test_long_bill_keeps_more_than_thirty_lines(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    many = {**HANDWRITTEN, "total": "", "items": [
        {**HANDWRITTEN["items"][0], "name": f"Part {n}", "rate": str(10 + n)} for n in range(38)]}
    web.ai = FakeAI(many)
    app.dependency_overrides[get_bill_ai] = lambda: web.ai
    try:
        r = web.post("/app/purchases/upload", data={"csrf": page_csrf(web, "/app/bills/photo")},
                     files={"photo": ("p.jpg", _photo("white"), "image/jpeg")})
    finally:
        app.dependency_overrides.pop(get_bill_ai, None)
    form = _form_of(r.text)
    assert form["item37"] == "Part 37" and 'name="item42"' in r.text
