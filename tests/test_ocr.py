"""Free OCR of bill photos on our own server: used only when the lines add up to the written total."""
import importlib.util
import io
import math
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from sqlalchemy import select
from test_bill_photo import SALES, FakeAI, send_photo
from test_bill_photo import shop as shop  # noqa: F401 - fixture
from test_flow import OWNER
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

from app.ai import bill_photo
from app.config import get_settings
from app.engines import ocr
from app.models import UsageCounter

FONT = Path(__file__).parent.parent / "app" / "promote" / "fonts" / "NotoSans.ttf"
LINES = [("Angle grinder 4in", 2, 1800), ("Cutting wheel", 10, 45), ("PVC pipe 1in", 6, 120)]
has_ocr = pytest.mark.skipif(importlib.util.find_spec("rapidocr") is None, reason="rapidocr not installed")


@pytest.fixture
def ocr_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "ocr_enabled", True)
    monkeypatch.setattr(ocr, "_broken", False)


def bill_photo_jpeg(total: int | None = None, angle: float = 2.5) -> bytes:
    """A printed bill, photographed slightly tilted and soft (like a phone photo)."""
    im = Image.new("RGB", (1100, 900), "white")
    d = ImageDraw.Draw(im)
    f, big = ImageFont.truetype(str(FONT), 28), ImageFont.truetype(str(FONT), 40)
    d.text((50, 40), "SRI VINAYAKA HARDWARES", font=big, fill="black")
    d.text((50, 110), "Bill to: Ramesh Electricals", font=f, fill="black")
    y = 190
    for x, h in ((50, "Item"), (560, "Qty"), (700, "Rate"), (890, "Amount")):
        d.text((x, y), h, font=f, fill="black")
    y += 60
    for name, q, r in LINES:
        for x, s in ((50, name), (570, str(q)), (700, f"{r:.2f}"), (890, f"{q * r:.2f}")):
            d.text((x, y), s, font=f, fill="black")
        y += 55
    written = sum(q * r for _, q, r in LINES) if total is None else total
    d.text((700, y + 30), "Total", font=big, fill="black")
    d.text((890, y + 36), f"{written:.2f}", font=f, fill="black")
    im = im.rotate(angle, expand=True, fillcolor=(200, 200, 195)).filter(ImageFilter.GaussianBlur(0.8))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=75)
    return out.getvalue()


# ---------------- layout (no OCR needed) ----------------

def _box(text, x, y, w, h=30, tilt=0.0):
    c, s = math.cos(tilt), math.sin(tilt)
    pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    return {"poly": [[px * c - py * s, px * s + py * c] for px, py in pts], "text": text, "conf": 0.9}


def test_layout_straightens_tilt_and_keeps_columns():
    tilt = math.radians(4)
    boxes = [_box("Item", 50, 100, 60, tilt=tilt), _box("Qty", 500, 100, 50, tilt=tilt),
             _box("Rate", 650, 100, 60, tilt=tilt),
             _box("Cutting wheel", 50, 160, 190, tilt=tilt), _box("10", 510, 160, 30, tilt=tilt),
             _box("45.00", 650, 160, 75, tilt=tilt), _box("blurry", 50, 220, 90, tilt=tilt) | {"conf": 0.2}]
    lines = ocr.layout(boxes).splitlines()
    assert len(lines) == 2 and "blurry" not in ocr.layout(boxes)
    assert lines[0].index("Qty") == pytest.approx(lines[1].index("10"), abs=2)
    assert lines[1].startswith("Cutting wheel")
    assert ocr.layout([]) == ""


def test_trusted_only_when_lines_add_up():
    def draft(total):
        return bill_photo.to_draft({**SALES, "total": total})
    assert bill_photo.trusted(draft("1,150"))
    assert not bill_photo.trusted(draft("1,160"))  # one misread digit
    assert not bill_photo.trusted(draft(""))  # nothing to check against
    taxed = bill_photo.to_draft({"kind": "sales", "total": "1,180",
                                 "items": [{"name": "Wire", "qty": "1", "rate": "1000", "gst_rate": "18"}]})
    assert bill_photo.trusted(taxed)


def test_ocr_off_means_no_free_photo_reading():
    assert not ocr.available()  # tests run with OCR_ENABLED=false
    assert bill_photo.read_photo_free(bill_photo.Content("image", data=b"x")) is None


# ---------------- real OCR ----------------

@has_ocr
def test_printed_bill_photo_is_read_free(ocr_on):
    content = bill_photo.prepare(bill_photo_jpeg(), "bill.jpg")
    asked = []
    d, how = bill_photo.read(content, "Kumar Tools", "", "", None, lambda: asked.append(1) or True)
    assert how == "free" and not asked
    assert [(i["name"], i["qty"], i["price"]) for i in d.items] == [
        ("Angle grinder 4in", "2", 180000), ("Cutting wheel", "10", 4500), ("PVC pipe 1in", "6", 12000)]
    assert d.party == "Ramesh Electricals" and d.total_paise == d.written_paise == 477000


@has_ocr
def test_photo_whose_lines_dont_add_up_goes_to_ai(ocr_on):
    content = bill_photo.prepare(bill_photo_jpeg(total=9999), "bill.jpg")
    assert bill_photo.read(content, "x", "", "", None, lambda: True) == (None, "needs_ai")
    ai = FakeAI(SALES)
    d, how = bill_photo.read(content, "x", "", "", ai, lambda: True)
    assert how == "ai" and len(ai.images) == 1


@has_ocr
def test_whatsapp_bill_photo_free_without_ai(shop, ocr_on):  # noqa: F811 - fixture
    reply = send_photo(shop, None, data=bill_photo_jpeg())
    assert "Angle grinder 4in" in reply and "Ramesh Electricals" in reply
    assert shop.db.scalar(select(UsageCounter).where(UsageCounter.kind == "doc_ai")) is None


def test_web_page_mentions_free_photos_only_when_ocr_is_on(web, fake_wa, monkeypatch):  # noqa: F811
    login(web, fake_wa, OWNER)
    page = web.get("/app/bills/photo").text
    assert "Clear photos of printed bills" not in page and "data-camera" not in page
    monkeypatch.setattr(ocr, "available", lambda: True)
    page = web.get("/app/bills/photo").text
    assert "Clear photos of printed bills" in page and "data-camera" in page
    assert "Clear photos of printed bills" not in web.get("/app/customers/scan").text
