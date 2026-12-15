"""Same item, written differently: "Empty Cylinder 61 KG MS R-22" is the item "Empty cylinder 61kg MS R22".

Used by the bill and purchase forms so a line joins the item the owner already has instead of becoming a duplicate
item (which would split its stock in two). Pure functions, no DB.

- key(): lower case, punctuation gone, "61kg" -> "61 kg", unit words unified (kgs/kilo -> kg, ltr/litre -> l,
  pcs/nos -> dropped), "06" -> "6", words sorted. Equal keys = the same item.
- similar(): else the closest existing name that has exactly the same numbers (sizes, models: 45 kg is never 61 kg)
  and nearly the same words. The owner is asked; nothing is merged without them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

UNITS = {"kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
         "gm": "g", "gms": "g", "gram": "g", "grams": "g", "gr": "g", "grm": "g",
         "ltr": "l", "ltrs": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l", "lt": "l", "lit": "l",
         "mtr": "m", "mtrs": "m", "meter": "m", "meters": "m", "metre": "m", "metres": "m",
         "mms": "mm", "inch": "in", "inches": "in", "ft": "feet", "foot": "feet",
         "amp": "a", "amps": "a", "ampere": "a", "watt": "w", "watts": "w", "volt": "v", "volts": "v"}
DROP = {"pcs", "pc", "piece", "pieces", "nos", "no", "qty", "the", "of", "and", "with", "for", "new"}
CLOSE = 0.86  # SequenceMatcher ratio on the sorted words, numbers already equal


def _words(name: str) -> list[str]:
    s = (name or "").lower().replace("&", " and ")
    out = []
    for w in re.findall(r"\d+(?:[.,]\d+)?|[a-z\u0900-\u0dff]+", s):  # 61kg -> 61, kg; r22 -> r, 22
        if w[0].isdigit():
            whole, _, frac = w.replace(",", ".").partition(".")
            frac = frac.rstrip("0")
            w = (whole.lstrip("0") or "0") + ("." + frac if frac else "")
        else:
            w = UNITS.get(w, w)
        if w not in DROP:
            out.append(w)
    return out


def key(name: str) -> str:
    return " ".join(sorted(_words(name)))


def _numbers(words: list[str]) -> list[str]:
    return sorted(w for w in words if w[0].isdigit())


@dataclass
class Match:
    name: str  # the existing item's name
    same: bool  # True = same key (sure); False = close (ask the owner)


def similar(name: str, existing: list[str]) -> Match | None:
    """The existing item this name most likely means, or None. An exact (case-insensitive) name is not a match:
    it already is the item."""
    if not name.strip():
        return None
    lower = name.strip().lower()
    names = [e for e in existing if e.strip().lower() != lower]
    if len(names) < len(existing):
        return None
    k, words = key(name), _words(name)
    if not k:
        return None
    best, best_ratio = None, 0.0
    nums = _numbers(words)
    for e in names:
        ek = key(e)
        if ek == k:
            return Match(e, True)
        ew = _words(e)
        if _numbers(ew) != nums:
            continue
        ratio = SequenceMatcher(None, k, ek).ratio()
        shared = set(words) & set(ew)
        letters = [w for w in shared if not w[0].isdigit()]
        if ratio >= CLOSE or (len(letters) >= 2 and abs(len(set(words)) - len(set(ew))) <= 1 and ratio >= 0.7):
            if ratio > best_ratio:
                best, best_ratio = e, ratio
    return Match(best, False) if best else None


def repeats(names: list[str]) -> set[int]:
    """Positions of lines whose item appears again (same key) on the same bill."""
    seen: dict[str, int] = {}
    out: set[int] = set()
    for i, n in enumerate(names):
        k = key(n)
        if not k:
            continue
        if k in seen:
            out |= {seen[k], i}
        else:
            seen[k] = i
    return out
