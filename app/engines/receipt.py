"""Receipts for Bluetooth thermal printers (ESC/POS), 58 mm or 80 mm paper.

build() lays the bill out as rows (pure, no printer); escpos() turns the rows into printer bytes: plain ASCII rows go
as text in the printer's own font (fast, sharp), rows with Hindi/Tamil/Telugu (or other non-ASCII) letters are drawn
with the bundled Noto fonts and sent as a raster image (GS v 0), since cheap printers have no Indic fonts. The UPI QR
for an unpaid bill is an image too (more printers take a raster than GS ( k). preview() draws the whole receipt as a
PNG for the screen. Amounts come from the saved bill (paise, engines/gst.py did the maths); nothing is computed here
except adding up the GST of lines with the same rate for the tax summary."""

import io
import textwrap
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.dates import to_ist
from app.money import format_inr

FONTS = Path(__file__).resolve().parents[1] / "promote" / "fonts"
WIDTHS = (58, 80)
COLS = {58: 32, 80: 48}  # characters per line in the printer's 12x24 font
DOTS = {58: 384, 80: 576}  # printable dots per line (8 dots/mm)
CHAR_H = 24  # dot height of a text line; image rows use the same line height
BAND = 64  # image rows sent per GS v 0 command (small printers have small buffers)

ESC, GS = b"\x1b", b"\x1d"
_SCRIPT_FONT = (("ऀ", "ॿ", "NotoSansDevanagari.ttf"), ("஀", "௿", "NotoSansTamil.ttf"),
                ("ఀ", "౿", "NotoSansTelugu.ttf"))


@dataclass
class Row:
    left: str = ""
    right: str = ""
    align: str = "L"  # L | C | R (for rows without a right part)
    bold: bool = False
    big: bool = False  # double width + height
    kind: str = "text"  # text | rule | qr | feed | img | barcode
    data: str = ""  # qr: the text to encode; barcode: the item's code
    image: bytes | None = None  # img: a logo / signature (PNG), drawn 1-bit


def paper(width) -> int:
    try:
        w = int(width)
    except (TypeError, ValueError):
        return 58
    return w if w in WIDTHS else 58


def _rs(paise: int) -> str:
    return format_inr(paise).replace("₹", "Rs.")


def _n(paise: int) -> str:
    """Amount without the rupee sign, always with paise: columns line up."""
    sign = "-" if paise < 0 else ""
    rupees, p = divmod(abs(paise), 100)
    return sign + format_inr(rupees * 100).replace("₹", "") + f".{p:02d}"


def _qty(q) -> str:
    from decimal import Decimal, InvalidOperation

    from app.engines.gst import qty_text

    try:
        return qty_text(Decimal(str(q)))
    except (InvalidOperation, ValueError):
        return str(q)


def _bp(bp: int) -> str:
    return f"{bp / 100:g}%"


def build(business, contact, bill, width: int = 58, style: str = "gst", design=None) -> list[Row]:
    """The receipt as rows. Same facts as the bill PDF: GST shops get the tax invoice fields that fit on a till
    roll (GSTIN, invoice no/date, place of supply, buyer GSTIN, HSN, rate, CGST/SGST or IGST, total in words).
    style "simple": each line's final price (after discount, with GST) and the total, no tax table.
    design: the shop's bill design (engines/bill_design.py; None = the saved one): logo, tagline, contact, customer
    details, payment lines, UPI QR, terms, signature and closing line."""
    from app.engines import bill_design

    d = design if design is not None else bill_design.of(business)
    if style == "simple" or not bill.invoice_no:
        return _simple(business, contact, bill, paper(width), d)
    from app.engines import gst

    width = paper(width)
    rows: list[Row] = []
    add = rows.append
    taxed_doc = bill.doc_kind == "tax_invoice" or (bill.invoice_no and bill.doc_kind is None)
    supply = bill.doc_kind == "bill_of_supply"

    _head(business, bill, add, d, gstin=True, gst_doc=True)
    title = "TAX INVOICE" if taxed_doc else "BILL OF SUPPLY"
    add(Row(title, align="C", bold=True))
    if bill.cancelled_at:
        add(Row("*** CANCELLED ***", align="C", bold=True))
    when = to_ist(bill.created_at)
    add(Row(f"No: {bill.invoice_no or bill.number}", when.strftime("%d-%m-%Y %I:%M %p")))
    if bill.invoice_no and bill.place_of_supply:
        add(Row(f"Place of supply: {gst.STATES.get(bill.place_of_supply, '')} ({bill.place_of_supply})"))
    _buyer(contact, bill, add, d, gst_doc=True)
    add(Row(kind="rule"))
    add(Row("Item / Qty x Rate", "Amount", bold=True))
    add(Row(kind="rule"))
    tax_lines = not supply
    for it in bill.items:
        add(Row(it.get("name") or ""))
        unit = f" {it['unit']}" if it.get("unit") else ""
        gross = it.get("gross_paise", it.get("total_paise", 0) + it.get("discount_paise", 0))
        add(Row(f"  {_qty(it.get('qty'))}{unit} x {_n(it.get('price_paise', 0))}", _n(gross)))
        if it.get("discount_paise"):
            add(Row("  Discount", _n(-it["discount_paise"])))
        if tax_lines and (it.get("hsn") or it.get("gst_bp")):
            bits = [f"HSN {it['hsn']}" if it.get("hsn") else "", f"GST {_bp(it.get('gst_bp', 0))}"]
            add(Row("  " + ", ".join(b for b in bits if b)))
    add(Row(kind="rule"))
    if bill.taxable_paise is not None:
        add(Row("Taxable value" if tax_lines else "Value", _n(bill.taxable_paise)))
    if tax_lines:
        intra = not bill.igst_paise
        by_rate: dict[int, list[int]] = {}
        for it in bill.items:
            acc = by_rate.setdefault(it.get("gst_bp", 0), [0, 0, 0])
            acc[0] += it.get("cgst_paise", 0)
            acc[1] += it.get("sgst_paise", 0)
            acc[2] += it.get("igst_paise", 0)
        for bp, (c, s, i) in sorted(by_rate.items()):
            if not bp:
                continue
            if intra:
                add(Row(f"CGST @{_bp(bp // 2)}", _n(c)))
                add(Row(f"SGST @{_bp(bp - bp // 2)}", _n(s)))
            else:
                add(Row(f"IGST @{_bp(bp)}", _n(i)))
    if bill.round_off_paise:
        add(Row("Round off", _n(bill.round_off_paise)))
    _tail(business, bill, add, width)
    if bill.invoice_no:
        for part in textwrap.wrap(gst.amount_in_words(bill.total_paise), COLS[width]):
            add(Row(part))
    if supply:
        add(Row("Composition taxable person, not eligible to collect tax on supplies"))
    elif bill.invoice_no:
        add(Row("Tax payable on reverse charge: No"))
    _pay(business, bill, add, d, gst_doc=True)
    return rows


def _head(business, bill, add, d, gstin: bool, gst_doc: bool = False) -> None:
    if d.logo and d.on("logo"):
        add(Row(kind="img", image=d.logo))
    add(Row(business.legal_name or business.name or "Bill", align="C", bold=True, big=True))
    if business.legal_name and business.name and business.legal_name != business.name:
        add(Row(business.name, align="C"))
    if d.tagline:
        add(Row(d.tagline, align="C"))
    contact = d.contact or (f"Ph: {business.card_phone[-10:]}" if business.card_phone else "")
    for line in (business.address or business.city if d.on("address", gst_doc) else "",
                 contact if d.on("contact") else "",
                 f"GSTIN: {business.gstin}" if gstin and business.gstin and d.on("shop_gstin", gst_doc) else ""):
        if line:
            add(Row(line, align="C"))
    add(Row(kind="rule"))


def _buyer(contact, bill, add, d, gst_doc: bool) -> None:
    from app.engines.bills import _buyer_lines

    for n, line in enumerate(_buyer_lines(contact, bill, d, gst_doc)):
        add(Row(f"To: {line}" if n == 0 else line))
    if bill.place_of_supply and not gst_doc and d.on("place_supply"):
        from app.engines import gst

        add(Row(f"Place of supply: {gst.STATES.get(bill.place_of_supply, '')} ({bill.place_of_supply})"))


def _tail(business, bill, add, width: int) -> None:
    total = _rs(bill.total_paise)
    if width == 80 or len(f"TOTAL {total}") > COLS[width] // 2:
        add(Row("TOTAL", total, bold=True, big=width == 80 and len(f"TOTAL {total}") <= COLS[80] // 2))
    else:
        add(Row(f"TOTAL {total}", align="C", bold=True, big=True))


def _pay(business, bill, add, d, gst_doc: bool = False) -> None:
    add(Row(kind="rule"))
    if bill.paid:
        if d.on("balance") or d.on("pay_mode"):
            mode = f" ({bill.paid_via.upper()})" if bill.paid_via and d.on("pay_mode") else ""
            add(Row(f"PAID{mode}", align="C", bold=True))
    else:
        due = bill.total_paise - (bill.paid_now_paise or 0)
        if d.on("balance"):
            if bill.paid_now_paise:
                add(Row("Paid now", _n(bill.paid_now_paise)))
            add(Row("Balance due", _rs(due), bold=True))
        if business.upi_vpa and due > 0 and not bill.cancelled_at:
            from app.payments.upi import upi_uri

            if d.on("upi_id"):
                add(Row(f"Pay by UPI: {business.upi_vpa}", align="C"))
            if d.on("upi_qr"):
                add(Row(kind="qr", data=upi_uri(business.upi_vpa, business.name or "", due,
                                                f"Bill {bill.invoice_no or bill.number}")))
    if business.bank_details and d.on("bank"):
        add(Row(f"Bank: {business.bank_details}"))
    terms = d.terms_lines() if d.on("terms") else []
    if terms:
        add(Row(kind="rule"))
        add(Row("Terms & conditions", bold=True))
        for n, line in enumerate(terms, 1):
            add(Row(f"{n}. {line}" if len(terms) > 1 else line))
    if d.on("signature", gst_doc):
        add(Row(kind="feed"))
        if d.sign:
            add(Row(kind="img", image=d.sign))
        add(Row(d.sign_label or "Authorised signatory", align="R"))
    if d.footer and d.on("footer"):
        add(Row(d.footer, align="C"))
    add(Row(kind="feed"))


def _simple(business, contact, bill, width: int, d) -> list[Row]:
    from app.engines.bills import final_unit

    rows: list[Row] = []
    add = rows.append
    _head(business, bill, add, d, gstin=bool(bill.invoice_no))
    add(Row(d.title or ("INVOICE" if bill.invoice_no else "BILL"), align="C", bold=True))
    if bill.cancelled_at:
        add(Row("*** CANCELLED ***", align="C", bold=True))
    add(Row(f"No: {bill.invoice_no or bill.number}", to_ist(bill.created_at).strftime("%d-%m-%Y %I:%M %p")))
    _buyer(contact, bill, add, d, gst_doc=False)
    add(Row(kind="rule"))
    detail = d.on("discount") or d.on("gst_rate")
    for n, it in enumerate(bill.items, 1):
        bits = [f"HSN {it['hsn']}" if d.on("hsn") and it.get("hsn") else "",
                f"GST {_bp(it['gst_bp'])}" if d.on("gst_rate") and it.get("gst_bp") else ""]
        add(Row((f"{n}. " if d.on("serial") else "") + (it.get("name") or "")))
        unit = f" {it['unit']}" if it.get("unit") and d.on("unit") else ""
        rate = it.get("price_paise", 0) if detail else final_unit(it)
        qty = f"  {_qty(it.get('qty'))}{unit}" + (f" x {_n(rate)}" if d.on("rate") else "")
        add(Row(qty, _n(it.get("total_paise", 0))))
        if d.on("discount") and it.get("discount_paise"):
            add(Row("  Discount", _n(-it["discount_paise"])))
        if any(bits):
            add(Row("  " + ", ".join(b for b in bits if b)))
    add(Row(kind="rule"))
    tax = (bill.cgst_paise or 0) + (bill.sgst_paise or 0) + (bill.igst_paise or 0)
    if tax and d.on("tax_split"):
        add(Row("Taxable value", _n(bill.taxable_paise or 0)))
        for label, amount in (("IGST", bill.igst_paise),) if bill.igst_paise else (("CGST", bill.cgst_paise),
                                                                                     ("SGST", bill.sgst_paise)):
            add(Row(label, _n(amount or 0)))
    if bill.round_off_paise and d.on("round_off"):
        add(Row("Round off", _n(bill.round_off_paise)))
    _tail(business, bill, add, width)
    if d.on("words"):
        from app.engines import gst

        for part in textwrap.wrap(gst.amount_in_words(bill.total_paise), COLS[width]):
            add(Row(part))
    if tax and d.on("gst_note") and not d.on("tax_split"):
        add(Row(f"Prices include GST {_rs(tax)}", align="C"))
    _pay(business, bill, add, d)
    return rows


# ---------------------------------------------------------------- text layout


def _ascii(text: str) -> bool:
    return all(32 <= ord(c) < 127 for c in text)


def _clean(text: str) -> str:
    """One line of text: ₹ as Rs. (printer fonts have no ₹), spaces squeezed, the indent kept."""
    text = (text or "").replace("₹", "Rs.")
    indent = len(text) - len(text.lstrip(" "))
    return " " * indent + " ".join(text.split()) if text.strip() else ""


def text_lines(row: Row, width: int) -> list[str]:
    """A text row as printer lines (padded / wrapped to the columns; big rows have half as many)."""
    cols = COLS[width] // (2 if row.big else 1)
    left, right = _clean(row.left), _clean(row.right)
    if row.kind == "rule":
        return ["-" * COLS[width]]
    if not right:
        return textwrap.wrap(left, cols) or [""]
    if len(left) + 1 + len(right) <= cols:
        return [left + " " * (cols - len(left) - len(right)) + right]
    head = textwrap.wrap(left, cols) or [""]
    last = head[-1]
    if len(last) + 1 + len(right) <= cols:
        head[-1] = last + " " * (cols - len(last) - len(right)) + right
        return head
    return head + [right.rjust(cols)[:cols] if len(right) <= cols else right]


# ---------------------------------------------------------------- images


def _runs(text: str) -> list[tuple[str, str]]:
    """Split text into runs that each need one font file."""
    out: list[tuple[str, str]] = []
    for ch in text:
        f = "NotoSans.ttf"
        for lo, hi, name in _SCRIPT_FONT:
            if lo <= ch <= hi:
                f = name
                break
        if out and (out[-1][0] == f or ch == " "):
            out[-1] = (out[-1][0], out[-1][1] + ch)
        else:
            out.append((f, ch))
    return out


_font_cache: dict[tuple[str, int, bool], ImageFont.FreeTypeFont] = {}


def _font(name: str, size: int, bold: bool) -> ImageFont.FreeTypeFont:
    key = (name, size, bold)
    if key not in _font_cache:
        f = ImageFont.truetype(str(FONTS / name), size)
        try:
            f.set_variation_by_axes([700 if bold else 500, 100])
        except (OSError, ValueError):
            pass
        _font_cache[key] = f
    return _font_cache[key]


def _measure(draw, text: str, size: int, bold: bool) -> float:
    return sum(draw.textlength(t, font=_font(f, size, bold)) for f, t in _runs(text))


def _draw(draw, x: float, y: int, text: str, size: int, bold: bool) -> None:
    for f, t in _runs(text):
        font = _font(f, size, bold)
        draw.text((x, y), t, font=font, fill=0)
        x += draw.textlength(t, font=font)


def _wrap_px(draw, text: str, size: int, bold: bool, max_w: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if not line or _measure(draw, trial, size, bold) <= max_w:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line] if line or not lines else lines


def row_image(row: Row, width: int) -> Image.Image:
    """One row drawn with the Noto fonts: 1-bit, printer width. Line height matches the printer's text lines."""
    dots = DOTS[width]
    size = 40 if row.big else 21
    line_h = CHAR_H * (2 if row.big else 1) + 6
    scratch = ImageDraw.Draw(Image.new("1", (1, 1), 1))
    left, right = _clean(row.left), _clean(row.right)
    if row.kind == "qr":
        import segno

        qr = segno.make(row.data, error="m")
        scale = max(2, min(6, (dots * 2 // 3) // qr.symbol_size(border=2)[0]))
        buf = io.BytesIO()
        qr.save(buf, kind="png", scale=scale, border=2)
        code = Image.open(io.BytesIO(buf.getvalue())).convert("1")
        img = Image.new("1", (dots, code.height), 1)
        img.paste(code, ((dots - code.width) // 2, 0))
        return img
    if row.kind == "barcode":
        from app.engines.barcodes import image

        return image(row.data, dots, 120 if width == 58 else 150)
    if row.kind == "img":
        from app.engines.bill_design import thermal

        return thermal(row.image, dots, 120)
    if row.kind == "rule":
        img = Image.new("1", (dots, CHAR_H), 1)
        ImageDraw.Draw(img).line((0, CHAR_H // 2, dots, CHAR_H // 2), fill=0, width=2)
        return img
    if row.kind == "feed":
        return Image.new("1", (dots, CHAR_H * 3), 1)
    rw = _measure(scratch, right, size, row.bold) if right else 0
    indent = " " * (len(left) - len(left.lstrip(" ")))
    lines = _wrap_px(scratch, left, size, row.bold, dots)
    lines[0] = indent + lines[0]
    right_alone = bool(right) and _measure(scratch, lines[-1], size, row.bold) + rw + 10 > dots
    n = len(lines) + (1 if right_alone else 0)
    img = Image.new("1", (dots, line_h * n), 1)
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        w = _measure(d, line, size, row.bold)
        x = 0 if row.align == "L" or right else (dots - w) / 2 if row.align == "C" else dots - w
        _draw(d, x, i * line_h + 2, line, size, row.bold)
    if right:
        _draw(d, dots - rw, (n - 1) * line_h + 2, right, size, row.bold)
    return img


def _raster(img: Image.Image) -> bytes:
    """GS v 0: 1-bit image, 1 = black dot, in bands of BAND rows."""
    img = img.convert("1")
    wb = (img.width + 7) // 8
    out = bytearray()
    px = img.load()
    for top in range(0, img.height, BAND):
        h = min(BAND, img.height - top)
        out += GS + b"v0\x00" + bytes((wb & 255, wb >> 8, h & 255, h >> 8))
        for y in range(top, top + h):
            for xb in range(wb):
                byte = 0
                for bit in range(8):
                    x = xb * 8 + bit
                    if x < img.width and px[x, y] == 0:
                        byte |= 0x80 >> bit
                out.append(byte)
    return bytes(out)


# ---------------------------------------------------------------- output


def escpos(rows: list[Row], width: int = 58) -> bytes:
    width = paper(width)
    out = bytearray(ESC + b"@")  # reset
    out += ESC + b"t\x00"  # code page 437: plain ASCII only is sent as text
    for row in rows:
        if row.kind in ("qr", "feed", "img", "barcode") or not (_ascii(_clean(row.left)) and _ascii(_clean(row.right))):
            if row.kind == "feed":
                out += ESC + b"d\x04"
                continue
            out += ESC + b"a\x00" + _raster(row_image(row, width))
            continue
        align = {"L": 0, "C": 1, "R": 2}[row.align if not row.right else "L"]
        out += ESC + b"a" + bytes((align,))
        out += ESC + b"E" + (b"\x01" if row.bold else b"\x00")
        out += GS + b"!" + (b"\x11" if row.big else b"\x00")
        for line in text_lines(row, width):
            out += line.encode("ascii") + b"\n"
        out += GS + b"!\x00" + ESC + b"E\x00"
    out += ESC + b"a\x00"
    if width == 80:
        out += GS + b"V\x42\x00"  # feed and cut (58 mm printers mostly have no cutter)
    return bytes(out)


def preview(rows: list[Row], width: int = 58) -> bytes:
    """The receipt as a PNG (what the paper will look like, near enough)."""
    width = paper(width)
    parts = [row_image(row, width) for row in rows]
    pad = 16
    img = Image.new("L", (DOTS[width] + 2 * pad, sum(p.height for p in parts) + 2 * pad), 255)
    y = pad
    for p in parts:
        img.paste(p.convert("L"), (pad, y))
        y += p.height
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def pdf(rows: list[Row], width: int = 58) -> bytes:
    """The receipt as a PDF page as wide as the roll and as long as the receipt (for WhatsApp, Android printing or
    RawBT's PDF printing). Text in the Noto fonts with shaping, so Hindi/Tamil/Telugu print as letters here."""
    width = paper(width)
    height = _pdf(rows, width, 2000)[1]
    return _pdf(rows, width, height + 4)[0]


def _pdf(rows: list[Row], width: int, height: float) -> tuple[bytes, float]:
    from app.engines.bills import _PDF

    margin = 3 if width == 58 else 4
    doc = _PDF(format=(width, max(height, 40)))
    doc.set_margins(margin, margin, margin)
    doc.set_auto_page_break(False)
    doc.add_page()
    body = width - 2 * margin
    size = 8.5 if width == 58 else 9.5
    for row in rows:
        if row.kind == "rule":
            y = doc.get_y() + 1.2
            doc.set_draw_color(0)
            doc.line(margin, y, width - margin, y)
            doc.set_y(y + 1.4)
            continue
        if row.kind == "feed":
            doc.ln(4)
            continue
        if row.kind == "img":
            from PIL import Image as _Img

            with _Img.open(io.BytesIO(row.image)) as im:
                iw, ih = im.size
            k = min(body * 0.66 / iw, 20 / ih)
            doc.image(io.BytesIO(row.image), x=(width - iw * k) / 2, y=doc.get_y() + 1, w=iw * k, h=ih * k)
            doc.set_y(doc.get_y() + ih * k + 2)
            continue
        if row.kind == "barcode":
            from app.engines.barcodes import draw_pdf

            draw_pdf(doc, row.data, margin, doc.get_y() + 1, body, 14 if width == 58 else 17)
            doc.set_y(doc.get_y() + (16 if width == 58 else 19))
            continue
        if row.kind == "qr":
            import segno

            buf = io.BytesIO()
            segno.make(row.data, error="m").save(buf, kind="png", scale=6, border=2)
            side = body * 0.62
            buf.seek(0)
            doc.image(buf, x=(width - side) / 2, y=doc.get_y() + 1, w=side, h=side)
            doc.set_y(doc.get_y() + side + 2)
            continue
        doc.set_font("Helvetica", "B" if row.bold else "", size * (1.6 if row.big else 1))
        line_h = size * (1.6 if row.big else 1) * 0.45
        left, right = (row.left or "").strip(" "), (row.right or "")
        indent = (len(row.left or "") - len((row.left or "").lstrip(" "))) * 1.2
        if right and doc.get_string_width(left) + doc.get_string_width(right) + 2 + indent > body:
            doc.set_x(margin + indent)  # no room on one line: the right part goes under, right-aligned
            doc.multi_cell(body - indent, line_h, left, new_x="LMARGIN", new_y="NEXT")
            doc.cell(body, line_h, right, align="R", new_x="LMARGIN", new_y="NEXT")
        elif right:
            rw = doc.get_string_width(right) + 1
            start = doc.get_y()
            doc.set_x(margin + indent)
            doc.multi_cell(body - rw - indent, line_h, left, new_x="LMARGIN", new_y="NEXT")
            end = doc.get_y()
            doc.set_xy(width - margin - rw, end - line_h if end - line_h >= start else start)
            doc.cell(rw, line_h, right, align="R", new_x="LMARGIN", new_y="NEXT")
            doc.set_y(max(end, doc.get_y()))
        else:
            doc.set_x(margin + indent)
            doc.multi_cell(body - indent, line_h, left, align={"L": "L", "C": "C", "R": "R"}[row.align],
                           new_x="LMARGIN", new_y="NEXT")
    return bytes(doc.output()), doc.get_y() + margin
