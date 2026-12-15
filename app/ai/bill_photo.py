"""Document -> draft. Photos (JPG/PNG/WEBP), PDFs, Excel (.xlsx), Word (.docx), CSV and text files: bills, a
customer's purchase order or enquiry, a supplier's bill, a visiting card. The AI only COPIES what is written; our
code parses every number (money.py / engines/gst.py) and computes every total. The owner checks and saves.
kind: sales (the shop's own bill) | order (a customer's PO/enquiry/quotation request: becomes our invoice) |
purchase (a supplier's bill to the shop) | card (visiting card / letterhead: customer details only) |
goods (no document: a photo / video frames of the products themselves, or what the owner SAID: lines may come without
a rate, our code fills the rate from the item list) | unclear | not_a_bill."""

import base64
import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.engines import doc_reader, gst, ocr
from app.engines.credit import normalize_phone
from app.money import parse_amount

MAX_LINES = 60
MAX_PAGES = 6  # photos of one bill (page 1, page 2, the back...)
MAX_BYTES = 12 * 1024 * 1024
MAX_TEXT = 30_000  # characters of spreadsheet/document text sent to the AI
MAX_HINTS = 300  # item names sent with goods photos / video frames / speech, so the AI uses the shop's own names
VIDEO_FRAMES = 6  # frames the browser takes from a video or the live camera (same cap as pages)
ACCEPT = "image/jpeg,image/png,image/webp,application/pdf,.pdf,.xlsx,.docx,.csv,.txt"

_TEXT = {"type": "string"}
SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["sales", "order", "purchase", "purchase_return", "card", "goods",
                                            "unclear", "not_a_bill"]},
        "party": {"type": "object", "properties": {k: _TEXT for k in (
            "name", "company", "phone", "email", "gstin", "address")},
            "required": ["name", "company", "phone", "email", "gstin", "address"], "additionalProperties": False},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {k: _TEXT for k in ("name", "code", "hsn", "qty", "unit", "rate", "discount", "gst_rate")},
            "required": ["name", "code", "hsn", "qty", "unit", "rate", "discount", "gst_rate"],
            "additionalProperties": False}},
        "total": _TEXT,
        "paid": {"type": "boolean"},
        "doc_no": _TEXT,
        "doc_date": _TEXT,
        "ref_no": _TEXT,
    },
    "required": ["kind", "party", "items", "total", "paid", "doc_no", "doc_date", "ref_no"],
    "additionalProperties": False,
}

SYSTEM = """You read business documents for a small Indian shop called "{shop}". You COPY, you never calculate.
- kind: "sales" = the shop's own bill/invoice to a customer (the shop's name is the seller, or a handwritten bill
  book page); "order" = a customer's purchase order, enquiry or list of items they want (the customer is the
  buyer, the shop will bill it); "purchase" = another business's bill/invoice TO this shop; "purchase_return" = a
  supplier's credit note TO this shop; "card" = a visiting
  card, letterhead or anything that only gives a person's/firm's details; "unclear" if you can't tell;
  "not_a_bill" if it is none of these.
- party: the OTHER side: the customer for sales/order/card, the supplier for purchase. name = person's name,
  company = firm name, phone = mobile digits as written, email, gstin = the 15-character GSTIN if printed,
  address = one line. Empty strings when not written.
- items: one per line in the order written (none for a card). name as written; code = the seller's own item /
  product / part / material / SKU code for the line if printed (never the HSN), else empty; hsn (HSN/SAC code)
  if printed;
  qty and unit (pcs, kg, box...) as written, qty "1" if none; rate = price of ONE unit BEFORE tax as written
  (if only a line amount is written, put it in rate with qty "1"); discount as written ("10%" or an amount),
  empty if none; gst_rate = the GST % for the line if printed (e.g. "18"), else empty. Copy digits exactly;
  never compute. Skip tax, total, sub-total and round-off lines.
- total: the grand total exactly as written, digits only; empty if none.
- paid: true only if it clearly says paid / cash received.
- doc_no: the invoice / credit note number as printed; doc_date: its date as yyyy-mm-dd; ref_no: for a credit
  note, the original invoice number it refers to. Empty strings when not printed.
- Several pages (photos) are ONE document: one items list in page order; party, doc_no and date from wherever
  they are printed; total = the final total of the whole bill (usually on the last page).
- Handwritten bills: a line with only an amount -> qty "1", rate = that amount. "2x220" / "2 @ 220" -> qty "2",
  rate "220". Several parts on one line ("2x220 + 1x250 = 690") -> one item per part, same name. Weight or length
  sold by rate ("6 kg x 200/kg", "6kg 1200") -> qty "6", unit "kg", rate "200" if written, else rate "1200" with
  qty "1". Skip lines that only carry a total from another page or side: "c/f", "b/f", "carried forward",
  "brought forward", "total of previous page", "old balance", or a bare number at the top or bottom of a page
  that is the sum of the lines before it.
- "goods" = there is no document at all: the photo shows the products themselves (on a counter, a shelf, in a
  carton or a delivery). items: one per different product you can clearly see; name = the product as a shop would
  write it (brand, type, size: "Asian Paints Apex 4L", "Havells MCB 32A"); qty = how many you can count (count
  each piece once); unit as it would be sold; rate only if a price tag or MRP is readable, else empty; code, hsn,
  discount, gst_rate empty. If you are not sure what a product is, leave it out.
- Never invent anything. If a number is unreadable, leave that line out."""

VIDEO_NOTE = """These are {n} frames, in order, from ONE short video the shop owner took by pointing the phone
camera at {what}. The same thing appears in several frames: read it ONCE (never count the same piece, line or
page twice because it is in two frames). If the frames show a document, read the document; if they only show
products, kind is "goods"."""

SPOKEN_SYSTEM = """You turn what the owner of a small Indian shop called "{shop}" SAID into a draft bill. It is a
speech-to-text transcript: English, Hindi, Tamil or Telugu, native script or Hinglish, with recognition errors.
You COPY, you never calculate.
- kind: "sales" when they sold / are billing a customer ("bill Ramesh...", "Ramesh ko diya", "becha", "sold");
  "purchase" when they bought from a supplier ("purchase from...", "kharida", "maal aaya", "வாங்கினேன்",
  "కొన్నాను", "bought"); "unclear" if you can't tell; "not_a_bill" if it is not about goods at all.
- party: the customer (sales) or supplier (purchase): name = person, company = firm, phone digits if said. Empty
  strings for anything not said. Never put a product in party.
- items: one per product said, in order. name = the product (translate the product's name to how it is written
  in the shop's item list below when it clearly is one of them; else write it in English letters as said); qty as
  said ("1" if none); unit if said; rate = the price of ONE unit as said, digits only, EMPTY if no price was said
  (our code takes the price from the item list). "2 into 45", "2 x 45", "2 ka 45 each" -> qty "2", rate "45".
  If they say a line amount ("cement 10 bags 3800 total"), put qty "10" and rate empty: never divide.
  discount as said ("10%"), gst_rate if said, else empty; code, hsn empty.
- total: only if they said a grand total; paid: true only if they said it is paid / cash received.
- doc_no, doc_date, ref_no: the supplier's bill number and date only if said (date as yyyy-mm-dd), else empty.
- Numbers: copy them exactly as said, in digits ("500", "1.5", "2k", "1.5 lakh"). Never add, multiply, divide or
  convert anything."""


def _hint_block(content: "Content") -> list[dict]:
    if not content.hints:
        return []
    names = "\n".join(content.hints[:MAX_HINTS])
    return [{"type": "text", "text": "The shop's item list (use these exact names for products that clearly are one "
                                     "of them):\n<items>\n" + names + "\n</items>"}]


@dataclass
class Content:
    """What we read: an image, a PDF (with its text layer, if any), or text pulled out of a spreadsheet/document."""
    kind: str  # image | pdf | text
    data: bytes = b""
    text: str = ""
    table: bool = False  # text is CSV rows (Excel/CSV), not free text
    pages: list = field(default_factory=list)  # more photos of the same bill after `data` (page 2, 3...)
    source: str = ""  # "" = photos/files | video = frames of one video or the live camera | voice = spoken text
    hints: list = field(default_factory=list)  # the shop's item names (goods, video, voice only)


@dataclass
class Draft:
    kind: str
    party: str = ""  # display name (person, else company)
    details: dict = field(default_factory=dict)  # name, company, phone (91...), email, gstin, address, state_code
    items: list[dict] = field(default_factory=list)  # name, qty, price (paise), hsn, unit, gst_bp, disc (text)
    total_paise: int = 0  # computed by us (before tax; GST is added on the invoice)
    written_paise: int | None = None
    paid: bool = False
    skipped: int = 0
    doc_no: str = ""  # the document's own number (supplier invoice / credit note no.)
    doc_date: str = ""  # yyyy-mm-dd when it could be read
    ref_no: str = ""  # credit note: the original invoice number
    text: str = ""  # the document's text layer (digital PDFs/files): kept so a supplier's layout can be learned
    learned: bool = False  # lines read with the layout learned for this supplier

    @property
    def total_differs(self) -> bool:
        """Only for documents without tax details (tax is added by our invoice maths, not compared here)."""
        if self.written_paise is None or any(i["gst_bp"] or not i["price"] for i in self.items):
            return False
        return self.written_paise != self.total_paise


# ---------------- files -> content ----------------

MAX_UNZIPPED = 60 * 1024 * 1024


def check_zip(data: bytes) -> set[str]:
    """Member names of an office file, refusing zip bombs (total unpacked size or too many members)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        if len(infos) > 2000 or sum(i.file_size for i in infos) > MAX_UNZIPPED:
            raise ValueError("office file too large when unpacked")
        return {i.filename for i in infos}


def _xlsx_text(data: bytes) -> str:
    from openpyxl import load_workbook

    check_zip(data)

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out = io.StringIO()
    w = csv.writer(out)
    for ws in wb.worksheets[:3]:
        for n, row in enumerate(ws.iter_rows(values_only=True)):
            if n >= 400:
                break
            if any(v is not None for v in row):
                w.writerow(["" if v is None else v for v in row])
    return out.getvalue()


def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > 20 * 1024 * 1024:  # zip bomb guard
            raise ValueError("document too large")
        xml = z.read(info).decode("utf-8", "replace")
    xml = re.sub(r"</w:p>|</w:tr>", "\n", xml)
    xml = re.sub(r"</w:tc>", "\t", xml)
    return re.sub(r"<[^>]+>", "", xml)


def prepare(data: bytes, filename: str = "") -> Content | None:
    """Detect the file type from its bytes (not the name) and make AI input. None if unusable."""
    from app.promote.media import clean_photo

    if not data or len(data) > MAX_BYTES:
        return None
    name = (filename or "").lower()
    if data[:5] == b"%PDF-":
        return Content("pdf", data=data, text=doc_reader.pdf_text(data))
    if data[:2] == b"PK":  # zip: xlsx or docx
        try:
            names = check_zip(data)
            text = _xlsx_text(data) if "xl/workbook.xml" in names else (
                _docx_text(data) if "word/document.xml" in names else "")
        except Exception:  # noqa: BLE001 - broken or unsupported office file
            return None
        return (Content("text", text=text[:MAX_TEXT], table="xl/workbook.xml" in names)
                if text.strip() else None)
    image = clean_photo(data, max_bytes=MAX_BYTES, side=2000)
    if image is not None:
        return Content("image", data=image)
    if name.endswith((".csv", ".txt")) or b"\x00" not in data[:4096]:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        table = name.endswith(".csv") or (text.count(",") > text.count("\n") and "\t" not in text[:2000])
        return Content("text", text=text[:MAX_TEXT], table=table) if text.strip() else None
    return None


def prepare_pages(files: list[tuple[bytes, str]]) -> Content | None:
    """One document from one or more uploads: several photos = the pages of one bill (in the order picked).
    Anything else (a PDF, a spreadsheet) is read on its own: the first usable file."""
    contents = [c for c in (prepare(data, name) for data, name in files[:MAX_PAGES]) if c is not None]
    if not contents:
        return None
    images = [c for c in contents if c.kind == "image"]
    if len(images) > 1 and len(images) == len(contents):
        return Content("image", data=images[0].data, pages=[c.data for c in images[1:]])
    return contents[0]


def _image_block(data: bytes) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(data).decode()}}


def spoken(text: str, hints: list[str] | None = None) -> Content:
    """What the owner said (voice), for ClaudeAI.read_bill: the answer has the same shape as a document's."""
    return Content("text", text=" ".join(str(text or "").split())[:2000], source="voice", hints=list(hints or []))


def rate_later(content: Content) -> bool:
    return content.source in ("video", "voice")


def request(content: Content | bytes, shop: str) -> dict:
    """Keyword arguments for ClaudeAI._create (kept here so the prompt and schema live together)."""
    if isinstance(content, bytes):
        content = Content("image", data=content)
    shop = shop or "?"
    out = {"max_tokens": 8000,
           "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}}}
    if content.source == "voice":
        return out | {"system": [{"type": "text", "text": SPOKEN_SYSTEM.replace("{shop}", shop)}],
                      "messages": [{"role": "user", "content": _hint_block(content) + [{"type": "text", "text": (
                          "<said>\n" + content.text[:2000] + "\n</said>\nMake the draft.")}]}]}
    blocks = []
    if content.kind == "image":
        blocks = [_image_block(content.data)] + [_image_block(p) for p in content.pages]
        block = blocks[0]
    elif content.kind == "pdf":
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.b64encode(content.data).decode()}}
    else:
        block = {"type": "text", "text": "<document>\n" + content.text + "\n</document>"}
    if content.source == "video" and blocks:
        ask = VIDEO_NOTE.replace("{n}", str(len(blocks))).replace(
            "{what}", "a bill or the goods (it may be either)") + " Read it."
    elif len(blocks) > 1:
        ask = f"These are the {len(blocks)} pages of ONE document, in order. Read it."
    else:
        ask = "Read this document."
    return out | {
        "system": [{"type": "text", "text": SYSTEM.replace("{shop}", shop)}],
        "messages": [{"role": "user", "content": (blocks or [block]) + _hint_block(content)
                      + [{"type": "text", "text": ask}]}],
    }


# ---------------- AI answer -> draft (our code does the numbers) ----------------

def _qty(raw: str) -> str | None:
    try:
        q = Decimal((raw or "1").strip().replace(",", "") or "1")
    except InvalidOperation:
        return None
    return gst.qty_text(q) if 0 < q <= 100000 else None


def _clean(s) -> str:
    return " ".join(str(s or "").split())


RATE_LATER = ("goods", "sales", "purchase", "order")  # kinds whose lines may come without a rate (see to_draft)


def to_draft(raw: dict, rate_later: bool = False) -> Draft:
    """rate_later: goods photos / video / speech, where a line without a price is still a line (rate filled from the
    item list later). From a document, a line without a readable rate is skipped as before."""
    party = raw.get("party") or {}
    if isinstance(party, str):  # older answers: party was just a name
        party = {"name": party}
    name, company = _clean(party.get("name"))[:80], _clean(party.get("company"))[:120]
    g = gst.clean_gstin(party.get("gstin"))
    details = {"name": name, "company": company, "phone": normalize_phone(_clean(party.get("phone"))) or "",
               "email": _clean(party.get("email")).lower()[:254] if "@" in str(party.get("email") or "") else "",
               "gstin": g or "", "address": _clean(party.get("address"))[:300], "state_code": g[:2] if g else ""}
    d = Draft(kind=str(raw.get("kind") or "unclear"), party=name or company, details=details,
              paid=raw.get("paid") is True)
    d.doc_no = re.sub(r"[^A-Za-z0-9/-]", "", str(raw.get("doc_no") or ""))[:40]
    d.ref_no = re.sub(r"[^A-Za-z0-9/-]", "", str(raw.get("ref_no") or ""))[:40]
    dd = str(raw.get("doc_date") or "")
    d.doc_date = dd if re.fullmatch(r"20\d\d-[01]\d-[0-3]\d", dd) else ""
    d.learned = raw.get("learned") is True
    for it in (raw.get("items") or [])[:MAX_LINES]:
        iname = _clean(it.get("name"))[:80]
        code = re.sub(r"[^A-Za-z0-9/._-]", "", str(it.get("code") or ""))[:40]
        qty, price = _qty(str(it.get("qty") or "1")), parse_amount(str(it.get("rate") or ""))
        bp = gst.parse_rate(str(it.get("gst_rate") or ""))
        disc = _clean(it.get("discount"))
        hsn = re.sub(r"\D", "", str(it.get("hsn") or ""))
        no_rate = not str(it.get("rate") or "").strip()
        if not price and no_rate and (rate_later or d.kind == "goods") and d.kind in RATE_LATER and iname and qty:
            price = 0  # no price seen or said: the rate comes from the item list (or the owner types it)
        elif not iname or qty is None or not price:
            d.skipped += 1
            continue
        if gst.parse_discount(disc) is None:
            disc = ""
        d.items.append({"name": iname, "qty": qty, "price": price, "hsn": hsn if gst.HSN_RX.match(hsn) else "",
                        "unit": _clean(it.get("unit"))[:10], "gst_bp": bp or 0, "disc": disc, "code": code,
                        "vname": iname})
    lines = [gst.LineIn(i["name"], i["qty"], i["price"], discount=gst.parse_discount(i["disc"]) or ("amt", 0))
             for i in d.items if i["price"]]
    d.total_paise = gst.compute(lines, taxed=False).total if lines else 0
    written = str(raw.get("total") or "").strip()
    d.written_paise = parse_amount(written) if written else None
    return d



def _problems(raw: dict, rate_later: bool = False) -> int:
    """How wrong an AI answer looks (0 = fine). Used to decide on a second read by the stronger model."""
    try:
        d = to_draft(raw, rate_later)
    except Exception:  # noqa: BLE001 - malformed answer
        return 100
    if d.kind == "card":
        return 0 if (d.details.get("name") or d.details.get("company") or d.details.get("phone")) else 50
    if not d.items:
        return 50
    return d.skipped + (10 if d.total_differs else 0)


def doubtful(raw: dict, rate_later: bool = False) -> bool:
    return _problems(raw, rate_later) > 0


def better(first: dict, second: dict, rate_later: bool = False) -> dict:
    """The stronger model's answer unless it is clearly worse than the first one."""
    return first if _problems(first, rate_later) < _problems(second, rate_later) else second



# ---------------- free reading first, AI only when needed ----------------

PURCHASE_KINDS = ("purchase", "purchase_return")


def read_free(content: Content, own_gstin: str = "", own_phone: str = "", own_name: str = "",
              layout_for=None, purchase: bool = False) -> dict | None:
    """Digital documents (Excel, CSV, Word, text PDF) read by our own code: no AI, no cost, no plan limit.
    A supplier's bill comes back even without lines (supplier, number, date and total filled in)."""
    if content.kind == "image" or not content.text.strip():
        return None
    raw = doc_reader.read(content.text, "csv" if content.table else "text", own_gstin, own_phone, own_name,
                          layout_for=layout_for, purchase=purchase)
    return raw if raw and (raw["items"] or raw["kind"] in ("card", *PURCHASE_KINDS)) else None


def trusted(d: Draft) -> bool:
    """A free (OCR) reading is used only when its lines add up to the total written on the bill: one misread digit
    breaks the sum, so wrong readings go to the AI instead of reaching the owner."""
    if not d.items or d.skipped or d.written_paise is None:
        return False
    if d.written_paise == d.total_paise:
        return True
    if any(i["gst_bp"] for i in d.items):  # total written after tax: compare with our own tax maths (rupee round-off)
        lines = [gst.LineIn(i["name"], i["qty"], i["price"], gst_bp=i["gst_bp"],
                            discount=gst.parse_discount(i["disc"]) or ("amt", 0)) for i in d.items]
        return abs(gst.compute(lines, taxed=True).total - d.written_paise) <= 100
    return False


def read_photo_free(content: Content, own_gstin: str = "", own_phone: str = "", own_name: str = "") -> Draft | None:
    """Photo -> OCR on our server -> the same reader as text PDFs. None unless the result is trusted()."""
    if content.kind != "image" or not ocr.available():
        return None
    text = "\n\n".join(t for t in (ocr.read_text(p) for p in [content.data, *content.pages]) if t)
    raw = doc_reader.read(text, "text", own_gstin, own_phone, own_name) if text else None
    if not raw or not raw["items"]:
        return None
    d = to_draft(raw)
    return d if trusted(d) else None


def read(content: Content, shop: str, own_gstin: str, own_phone: str, ai, allow_ai, meter=None,
         want_card: bool = False, layout_for=None, purchase: bool = False) -> tuple[Draft | None, str]:
    """-> (draft, how): how = free | ai | needs_ai (photo/scan and AI off) | ai_limit | failed.
    Free = digital documents, or a photo whose OCR lines add up to its written total (no AI unit used).
    allow_ai() is called only when the AI is really needed (it uses one unit of the monthly allowance).
    A supplier's digital bill whose lines our code can't read goes to the AI when it is on; otherwise (or when
    the AI fails) it still comes back without lines, for the owner to type once (then its layout is learned)."""
    text = content.text if content.kind in ("pdf", "text") else ""
    raw = read_free(content, own_gstin, own_phone, shop, layout_for, purchase)
    if raw is not None and (raw["items"] or want_card):
        d = to_draft(raw)
        d.text = text
        return d, "free"
    bare = raw if raw is not None and raw["kind"] in PURCHASE_KINDS else None

    def fallback(how: str) -> tuple[Draft | None, str]:
        if bare is None:
            return None, how
        d = to_draft(bare)
        d.text = text
        return d, "free"

    if not want_card and content.source != "video":  # video frames repeat the same lines: OCR would add them twice
        d = read_photo_free(content, own_gstin, own_phone, shop)
        if d is not None:
            return d, "free"
    if ai is None:
        return fallback("needs_ai")
    if not allow_ai():
        return fallback("ai_limit")
    try:
        answer = ai.read_bill(content, shop, meter=meter)
    except Exception:  # noqa: BLE001 - AI down or refused: same as unreadable
        answer = None
    if not answer or (bare is not None and not answer.get("items")):
        return fallback("failed")
    d = to_draft(answer, rate_later=rate_later(content))
    d.text = text
    return d, "ai"
