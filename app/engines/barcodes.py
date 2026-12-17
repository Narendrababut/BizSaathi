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
