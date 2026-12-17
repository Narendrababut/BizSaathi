"""Item barcodes: the code printed under the bars on a pack, read by the phone camera (browser BarcodeDetector in
app.js) or typed by a USB / Bluetooth scanner (it types the code + Enter like a keyboard), or typed by hand.

clean() makes one stored form of a code, so the same pack always finds the same item:
  - spaces, dashes and other punctuation between digits are dropped ("8 901234 567890" -> "8901234567890")
  - a 12-digit UPC-A is kept as the EAN-13 a scanner may also send for it ("0" in front)
  - letters (Code 128 / Code 39 labels the shop prints itself) are upper-cased
problem() says why a typed code can't be right: the last digit of EAN-8 / UPC-A / EAN-13 / GTIN-14 is a check digit,
so one digit typed wrong is caught before it is saved. Every query filters by business_id (invariant 2).
"""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Item

MAX_LEN = 48
MIN_LEN = 4
_KEEP = re.compile(r"[^A-Z0-9.\-/+$%]")  # what Code 128 / Code 39 labels carry; spaces go
CHECKED = (8, 12, 13, 14)  # EAN-8, UPC-A, EAN-13, GTIN-14 end with a check digit


def check_digit_ok(digits: str) -> bool:
    """GS1 check digit: from the right, the digits before the check digit weigh 3, 1, 3, 1 ..."""
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if k % 2 == 0 else 1) for k, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def clean(raw: str | None) -> str | None:
    """The stored form of a code, or None when nothing usable is left."""
    if not raw:
        return None
    s = unicodedata.normalize("NFKC", str(raw)).strip().upper()
    digits = re.sub(r"[\s\-.]", "", s)
    if digits.isdigit():
        s = digits
    else:
        s = _KEEP.sub("", s)
    if len(s) == 12 and s.isdigit():  # UPC-A -> EAN-13
        s = "0" + s
    if not (MIN_LEN <= len(s) <= MAX_LEN):
        return None
    return s


def problem(raw: str | None) -> str | None:
    """None when the code can be saved, else why not: 'short' | 'long' | 'check' (a digit typed wrong)."""
    s = clean(raw)
    if s is None:
        left = re.sub(r"\s", "", str(raw or ""))
        return "long" if len(left) > MAX_LEN else "short"
    if s.isdigit() and len(s) in CHECKED and not check_digit_ok(s):
        return "check"
    return None


def find(session: Session, business_id: int, raw: str | None) -> Item | None:
    """The shop's active item with this barcode (as scanned or typed), or None."""
    code = clean(raw)
    if code is None:
        return None
    return session.scalar(select(Item).where(Item.business_id == business_id, Item.barcode == code,
                                             Item.active.is_(True)))


def owner_of(session: Session, business_id: int, code: str) -> Item | None:
    """Any item of the shop (removed ones too: the code stays theirs until changed) holding this stored code."""
    return session.scalar(select(Item).where(Item.business_id == business_id, Item.barcode == code))


def looks_like(q: str) -> bool:
    """A search box value that is a scanned code, not words: digits only, 6 or more (EAN-8 and up)."""
    s = re.sub(r"[\s\-]", "", q or "")
    return len(s) >= 6 and s.isdigit()


# ---------------------------------------------------------------- codes made by BizSaathi

OWN_PREFIX = "21"  # GS1 "restricted circulation" range 20-29: codes for use inside one shop, never on a retail pack


def generated(code: str | None) -> bool:
    """A code BizSaathi made (in-store EAN-13 starting 21): a real pack barcode scanned later may replace it."""
    return bool(code) and len(code) == 13 and code.isdigit() and code.startswith(OWN_PREFIX)


def _with_check(body: str) -> str:
    total = sum(int(d) * (3 if k % 2 == 0 else 1) for k, d in enumerate(reversed(body)))
    return body + str((10 - total % 10) % 10)


def _own_code(n: int, taken) -> str | None:
    for _ in range(50):
        code = _with_check(OWN_PREFIX + f"{n % 10**10:010d}")
        if not taken(code):
            return code
        n += 10**9  # taken (typed in by hand): another free number
    return None


def assign(session: Session, item: Item) -> str | None:
    """Give an item without a barcode one of the shop's own: 21 + the item's number (10 digits) + check digit. Never
    the same as another item's code. -> the code given, or None when it already had one."""
    if item.barcode:
        return None
    if item.id is None:
        session.flush()
    code = _own_code(item.id, lambda c: owner_of(session, item.business_id, c) is not None)
    if code:
        item.barcode = code
        session.flush()
    return code


def assign_missing(session: Session, business_id: int, limit: int = 20000) -> int:
    """Codes for every active item of the shop that has none (the codes in use read once). -> how many were given."""
    items = list(session.scalars(select(Item).where(Item.business_id == business_id, Item.active.is_(True),
                                                    Item.barcode.is_(None)).order_by(Item.id).limit(limit)))
    if not items:
        return 0
    used = set(session.scalars(select(Item.barcode).where(Item.business_id == business_id,
                                                          Item.barcode.is_not(None))))
    given = 0
    for it in items:
        code = _own_code(it.id, used.__contains__)
        if code:
            it.barcode = code
            used.add(code)
            given += 1
    session.flush()
    return given


def missing(session: Session, business_id: int) -> int:
    from sqlalchemy import func

    return session.scalar(select(func.count()).select_from(Item).where(
        Item.business_id == business_id, Item.active.is_(True), Item.barcode.is_(None))) or 0


# ---------------------------------------------------------------- drawing the bars

_L = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
_R = tuple("".join("1" if b == "0" else "0" for b in c) for c in _L)
_G = tuple(c[::-1] for c in _R)
_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")
# Code 128 symbol widths (bar, space, bar, space, bar, space), values 0-102, then Start A/B/C; Stop has 7 widths
_C128 = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213", "221312",
    "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132", "221231", "213212",
    "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211", "212123", "212321", "232121",
    "111323", "131123", "131321", "112313", "132113", "132311", "211313", "231113", "231311", "112133", "112331",
    "132131", "113123", "113321", "133121", "313121", "211331", "231131", "213113", "213311", "213131", "311123",
    "311321", "331121", "312113", "312311", "332111", "314111", "221411", "431111", "111224", "111422", "121124",
    "121421", "141122", "141221", "112214", "112412", "122114", "122411", "142112", "142211", "241211", "221114",
    "413111", "241112", "134111", "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112",
    "421211", "212141", "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311",
    "113141", "114131", "311141", "411131", "211412", "211214", "211232")
_STOP = "2331112"


def _widths_to_bits(widths: str) -> str:
    return "".join(("1" if k % 2 == 0 else "0") * int(w) for k, w in enumerate(widths))


def modules(code: str) -> tuple[str, str]:
    """(symbology, bars as '1' = black module / '0' = white), quiet zones not included. EAN-13 / EAN-8 for numeric
    codes of that length with a right check digit, else Code 128 (set C for even digit runs, set B otherwise)."""
    if code.isdigit() and len(code) == 13 and check_digit_ok(code):
        par = _PARITY[int(code[0])]
        left = "".join((_L if p == "L" else _G)[int(d)] for p, d in zip(par, code[1:7], strict=True))
        right = "".join(_R[int(d)] for d in code[7:])
        return "ean13", "101" + left + "01010" + right + "101"
    if code.isdigit() and len(code) == 8 and check_digit_ok(code):
        left = "".join(_L[int(d)] for d in code[:4])
        return "ean8", "101" + left + "01010" + "".join(_R[int(d)] for d in code[4:]) + "101"
    if code.isdigit() and len(code) % 2 == 0:
        values = [105] + [int(code[i:i + 2]) for i in range(0, len(code), 2)]
    else:
        values = [104] + [ord(c) - 32 for c in code if 32 <= ord(c) < 127]
    check = (values[0] + sum(k * v for k, v in enumerate(values[1:], start=1))) % 103
    bits = "".join(_widths_to_bits(_C128[v]) for v in values + [check]) + _widths_to_bits(_STOP)
    return "code128", bits


def image(code: str, width: int, height: int, text: bool = True):
    """The barcode as a 1-bit picture `width` x `height` dots (bars as wide as fit, whole dots each so a scanner
    reads them), with the code written under the bars when text."""
    from PIL import Image, ImageDraw, ImageFont

    kind, bits = modules(code)
    quiet = 11 if kind.startswith("ean") else 10
    unit = max(1, width // (len(bits) + 2 * quiet))
    bar_w = unit * len(bits)
    text_h = max(14, height // 5) if text else 0
    img = Image.new("1", (width, height), 1)
    d = ImageDraw.Draw(img)
    x0 = (width - bar_w) // 2
    for i, b in enumerate(bits):
        if b == "1":
            d.rectangle((x0 + i * unit, 0, x0 + (i + 1) * unit - 1, height - text_h - 3), fill=0)
    if text:
        from app.engines.bills import FONT_DIR

        try:
            font = ImageFont.truetype(str(FONT_DIR / "NotoSans.ttf"), text_h)
        except OSError:
            font = ImageFont.load_default()
        tw = d.textlength(code, font=font)
        d.text(((width - tw) / 2, height - text_h - 2), code, font=font, fill=0)
    return img


def draw_pdf(doc, code: str, x: float, y: float, w: float, h: float, text: bool = True) -> None:
    """The barcode on an fpdf page (millimetres): sharp bars at any print size, the code under them."""
    kind, bits = modules(code)
    quiet = 11 if kind.startswith("ean") else 10
    unit = w / (len(bits) + 2 * quiet)
    text_h = min(3.2, h * 0.24) if text else 0
    bar_h = h - text_h - (0.6 if text else 0)
    doc.set_fill_color(0)
    i = 0
    while i < len(bits):  # runs of black modules as one rectangle each
        if bits[i] == "1":
            j = i
            while j < len(bits) and bits[j] == "1":
                j += 1
            doc.rect(x + (quiet + i) * unit, y, (j - i) * unit, bar_h, style="F")
            i = j
        else:
            i += 1
    if text:
        doc.set_font("Helvetica", "", text_h * 2.6)
        doc.set_xy(x, y + bar_h + 0.3)
        doc.cell(w, text_h, code, align="C")
