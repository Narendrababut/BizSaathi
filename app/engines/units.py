"""Selling an item in a second unit: a 40 kg refrigerant cylinder is bought per cylinder but sold per kg, or whole,
or both. Item.alt_unit ("kg") + Item.alt_per ("40" kg in one cylinder) + Item.alt_price_paise (sale price per kg).

- Stock stays in the unit the item is bought in (Item.unit, "pcs" when empty): a sale of 10 kg takes 0.25 cylinder
  out (the bill line keeps unit "kg" and per "40", so later changes to the item don't change old bills).
- Margin is always compared in one unit: cost per kg = cost per cylinder / 40.
- The usual selling unit is learned from the shop's own earlier bills (usual()), so the bill form starts in it.
- A new item whose name says its size ("R32 40Kg", "Paint 20 L", "Wire 90 m") gets that as its second unit.
Pure maths except usual(); amounts in paise, quantities as Decimal."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Bill, Business, Item

# what a size written in an item's name means, as the unit the shop would sell it in
UNIT_WORDS = {"kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "ltr": "ltr", "ltrs": "ltr", "lit": "ltr",
              "litre": "ltr", "litres": "ltr", "liter": "ltr", "l": "ltr", "m": "m", "mtr": "m", "mtrs": "m",
              "meter": "m", "metre": "m", "meters": "m", "metres": "m", "ft": "ft", "feet": "ft"}
_SIZE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(" + "|".join(sorted(UNIT_WORDS, key=len, reverse=True)) +
                   r")(?![a-z])", re.I)
BASE = "base"
ALT = "alt"
PLACES = Decimal("0.000001")


@dataclass
class Conv:
    unit: str  # the second unit ("kg")
    per: Decimal  # second units in one bought unit (40)
    base: str  # the bought unit ("cylinder" / "pcs")


def dec(raw) -> Decimal | None:
    try:
        d = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


# a size in the name of these is the container's size or weight, not what is inside it to sell by the kg/litre:
# "Empty Cylinder 61kg MS R22" is sold as one cylinder
CONTAINER_WORDS = {"empty", "khali", "tare", "capacity", "cap"}
# HSN headings of containers / hardware sold whole: steel cylinders, drums, cans (7310, 7311), aluminium ones
# (7612, 7613), plastic ones (3923)
CONTAINER_HSN = ("7310", "7311", "7612", "7613", "3923")


def is_container(name: str, hsn: str | None = None) -> bool:
    words = set(re.findall(r"[a-z]+", (name or "").lower()))
    return bool(words & CONTAINER_WORDS) or str(hsn or "").strip().replace(" ", "").startswith(CONTAINER_HSN)


def guess(name: str, unit: str | None = None, hsn: str | None = None) -> tuple[str, Decimal] | None:
    """The size in an item's name as a second selling unit: "Refrigrnt R32 40Kg" -> ("kg", 40). Only sizes above 1,
    not already the item's own unit, and not for containers ("Empty Cylinder 61kg", HSN 7311: sold whole)."""
    if is_container(name, hsn):
        return None
    found = None
    for m in _SIZE.finditer(name or ""):
        found = m  # the last size written wins ("2 x 5 kg" -> 5 kg)
    if found is None:
        return None
    per, word = dec(found.group(1)), UNIT_WORDS[found.group(2).lower()]
    if per is None or per <= 1 or per > 100000:
        return None
    if unit and UNIT_WORDS.get(unit.strip().lower(), unit.strip().lower()) == word:
        return None
    return word, per


NONE = "-"  # Item.alt_unit when the owner said the item has no second unit (no guessing from its name)


def of(item: Item | None) -> Conv | None:
    """The item's second unit, if it has one; else the size in its name ("R32 40Kg"), unless the owner said none."""
    if item is None or item.alt_unit == NONE:
        return None
    if not item.alt_unit:
        g = guess(item.name, item.unit, item.hsn)
        return Conv(g[0], g[1], item.unit or "pcs") if g else None
    per = dec(item.alt_per)
    if per is None or per <= 0:
        return None
    return Conv(item.alt_unit, per, item.unit or "pcs")


def to_base(qty: Decimal, per) -> Decimal:
    """A quantity in the second unit as the bought unit (10 kg of a 40 kg cylinder = 0.25)."""
    p = dec(per)
    if p is None or p <= 0:
        return qty
    return (qty / p).quantize(PLACES, ROUND_HALF_UP).normalize()


def per_alt(paise: int | None, per: Decimal) -> int | None:
    """A price or cost per bought unit as per second unit (₹41,536 a cylinder = ₹1,038.40 a kg)."""
    if not paise or per <= 0:
        return None
    return int((Decimal(paise) / per).quantize(Decimal(1), ROUND_HALF_UP))


def looks_per_alt(sell: int | None, cost: int | None, per: Decimal) -> bool:
    """A selling price typed against a cost per cylinder that is really a price per kg: far below the cost, but
    sensible once the cost is per kg (between half and five times it)."""
    if not sell or not cost or per <= 1:
        return False
    alt_cost = Decimal(cost) / per
    return sell < cost / 2 and alt_cost / 2 <= sell <= alt_cost * 5


def is_alt_line(line: dict, item: Item) -> bool:
    c = of(item)
    return c is not None and str(line.get("unit") or "").strip().lower() == c.unit.lower()


def usual(session: Session, business: Business, items: list[Item], last_bills: int = 300) -> dict[int, str]:
    """Item id -> how the shop has been selling it: "alt" (per kg), "base" (whole) or "both", from its own latest
    bills. Items with a second unit only; nothing sold yet = not in the answer."""
    conv = {it.name.lower(): it for it in items if of(it) is not None}
    if not conv:
        return {}
    counts: dict[int, list[int]] = {}
    for lines in session.scalars(select(Bill.items).where(Bill.business_id == business.id,
                                                          Bill.cancelled_at.is_(None))
                                 .order_by(Bill.id.desc()).limit(last_bills)):
        for ln in lines or []:
            it = conv.get(str(ln.get("name", "")).lower())
            if it is None:
                continue
            c = counts.setdefault(it.id, [0, 0])
            c[1 if is_alt_line(ln, it) else 0] += 1
    out = {}
    for item_id, (whole, alt) in counts.items():
        if alt and whole and min(alt, whole) * 4 >= max(alt, whole):  # neither is under a fifth: both
            out[item_id] = "both"
        else:
            out[item_id] = ALT if alt > whole else BASE
    return out
