"""Per-supplier layouts, learned from the owner's own corrections. No AI.

Every supplier's PDF puts its columns in its own places, and the same supplier always prints the same way. When
the owner saves a purchase that was read from a document, learn() finds the saved lines in that document's text
(the quantity and rate numbers, then the code, description, HSN, unit, discount and GST near them) and keeps
where each column sits, relative to the row that holds the quantity and rate. apply() reads the next document
from that supplier with those positions. Like doc_reader, it only COPIES what is printed: every amount is
recomputed by engines/gst.py and the owner checks the form before saving.

A layout is kept only if apply() reads the same document back with the same quantities and rates.
"""

import re
from collections import Counter
from decimal import Decimal, InvalidOperation

MAX_ROWS = 600
NEAR = range(-3, 5)  # rows above/below the quantity row where an item's other cells can sit
STOP = re.compile(r"(?i)^\s*(total|sub\s*-?\s*total|net\s*amount|grand\s*total|amount\s*(chargeable|in\s*words)|"
                  r"taxable\s*value\s*total|tax\s*amount\s*in\s*words)\b")
LETTERS = re.compile(r"[A-Za-zऀ-ൿ]")
VERSION = 1

Tok = tuple[int, int, str]  # start, end, text on its line


def lines_of(text: str) -> list[str]:
    return [ln for ln in (text or "").expandtabs(8).splitlines()[:MAX_ROWS] if ln.strip()]


def _tokens(line: str) -> list[Tok]:
    return [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", line)]


def _spans(line: str) -> list[Tok]:
    return [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]


def dec(text: str) -> Decimal | None:
    s = re.sub(r"(?i)^(?:rs\.?|inr|₹)", "", str(text or "").strip()).replace(",", "").rstrip("%").strip()
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _hits(a: Tok, x: list[int]) -> int:
    """How much token a overlaps the column x = [start, end] (> 0 = inside, 0 = touching)."""
    return min(a[1], x[1]) - max(a[0], x[0])


def _at(line: str, x: list[int], spans: bool = False) -> list[Tok]:
    return [t for t in (_spans(line) if spans else _tokens(line)) if _hits(t, x) > 0]


def _best(line: str, x: list[int]) -> Tok | None:
    found = _at(line, x)
    return max(found, key=lambda t: _hits(t, x)) if found else None


# ---------------- learning ----------------

def _anchor_candidates(lines: list[str], qty: Decimal, rate: Decimal) -> list[tuple[int, Tok, Tok]]:
    out = []
    for n, ln in enumerate(lines):
        toks = _tokens(ln)
        qs = [t for t in toks if dec(t[2]) == qty]
        rs = [t for t in toks if dec(t[2]) == rate]
        out += [(n, a, b) for a in qs for b in rs if a != b]
        if len(out) > 60:
            break
    return out


def _same(c: tuple[int, Tok, Tok], d: tuple[int, Tok, Tok]) -> bool:
    return _hits(c[1], [d[1][0], d[1][1]]) > 0 and _hits(c[2], [d[2][0], d[2][1]]) > 0


def _find(lines: list[str], n: int, used: set, field: str, value: str) -> tuple[int, int, int] | None:
    """(dy, start, end) of the cell holding value near anchor row n."""
    want_num = dec(value) if field in ("disc", "gst", "gst_half") else None
    target = _norm(value)
    best = None
    for dy in sorted(NEAR, key=abs):
        m = n + dy
        if not 0 <= m < len(lines):
            continue
        if field == "name":
            for s, e, t in _spans(lines[m]):
                low = _norm(t)
                if len(low) >= 4 and LETTERS.search(low) and (low == target or low in target or target in low):
                    score = min(len(low), len(target))
                    if best is None or score > best[0]:
                        best = (score, dy, s, e)
            continue
        for s, e, t in _tokens(lines[m]):
            if (m, s) in used:
                continue
            if field == "hsn":
                ok = re.sub(r"\D", "", t) == target and len(target) >= 4
            elif want_num is not None:
                ok = dec(t) == want_num and (t.endswith("%") == value.strip().endswith("%") or field != "disc")
            else:
                ok = _norm(t) == target
            if ok:
                return dy, s, e
    return best[1:] if best else None


GUESS_ORDER = (0, -1, 1, 2, -2)


def _name_cells(lines: list[str], n: int, used: set) -> dict[int, tuple[int, int]]:
    """When the owner typed their own names: wordy cells near the quantity row, the wordiest per row offset."""
    out: dict[int, tuple[int, int, int]] = {}
    for dy in GUESS_ORDER:
        m = n + dy
        if not 0 <= m < len(lines):
            continue
        for s, e, t in _spans(lines[m]):
            letters = len(LETTERS.findall(t))
            if letters >= 3 and (m, s) not in used and not STOP.match(t) and (dy not in out or letters > out[dy][0]):
                out[dy] = (letters, s, e)
    return {dy: (s, e) for dy, (_, s, e) in out.items()}


def learn(text: str, rows: list[dict]) -> dict | None:
    """rows = the saved lines with the supplier's own values: qty, rate (rupees as printed), and when known name
    (the supplier's description), code, hsn, unit, disc, gst. -> layout, or None when they can't be found."""
    lines = lines_of(text)
    want = [(r, dec(r.get("qty") or "1"), dec(r.get("rate") or "")) for r in rows]
    want = [w for w in want if w[1] and w[2]]
    if not lines or not want:
        return None
    cands = [_anchor_candidates(lines, q, p) for _, q, p in want]
    pool = [c for cs in cands for c in cs]
    if not pool:
        return None
    best = max(pool, key=lambda c: (sum(any(_same(d, c) for d in cs) for cs in cands), -c[0]))
    qx, px = [best[1][0], best[1][1]], [best[2][0], best[2][1]]
    found: list[tuple[dict, int]] = []
    last = -1
    for (r, _, _), cs in zip(want, cands, strict=True):
        hit = next((c for c in cs if c[0] > last and _same(c, best)), None)
        if hit is None:
            continue
        last = hit[0]
        found.append((r, hit[0]))
        qx = [min(qx[0], hit[1][0]), max(qx[1], hit[1][1])]
        px = [min(px[0], hit[2][0]), max(px[1], hit[2][1])]
    if len(found) * 2 < len(want):
        return None
    seen: dict[str, list[tuple[int, int, int]]] = {}
    guesses: list[dict[int, tuple[int, int]]] = []
    for r, n in found:
        named = 0
        used = {(n, t[0]) for t in _tokens(lines[n]) if _hits(t, qx) > 0 or _hits(t, px) > 0}
        for field in ("code", "hsn", "unit", "disc", "gst", "name"):
            value = str(r.get(field) or "").strip()
            if not value:
                continue
            hit = _find(lines, n, used, field, value)
            if hit is None and field == "gst" and dec(value):
                hit = _find(lines, n, used, "gst_half", format(dec(value) / 2, "f"))
                field = "gst_half" if hit else field
            if hit is not None:
                seen.setdefault(field, []).append(hit)
                used.add((n + hit[0], hit[1]))
                named += field == "name"
        if not named:
            guesses.append(_name_cells(lines, n, used))
    if "name" not in seen and guesses:  # the row offset where most items have a wordy cell is the description
        dy = max(GUESS_ORDER, key=lambda d: (sum(d in g for g in guesses), -GUESS_ORDER.index(d)))
        seen["name"] = [(dy, *g[dy]) for g in guesses if dy in g]
    fields = {}
    for field, hits in seen.items():
        dy, count = Counter(h[0] for h in hits).most_common(1)[0]
        if count * 2 < len(hits):
            continue
        same = [h for h in hits if h[0] == dy]
        fields[field] = {"dy": dy, "x": [min(h[1] for h in same), max(h[2] for h in same)]}
    if "name" not in fields and "code" not in fields:
        return None
    layout = {"v": VERSION, "qty": qx, "rate": px, "fields": fields, "rows": len(found)}
    back = apply(text, layout)
    got = [(dec(i["qty"]), dec(i["rate"])) for i in back]
    if [(dec(r.get("qty") or "1"), dec(r.get("rate"))) for r, _ in found] != got[:len(found)] or \
            len(got) > len(want) + 2:
        return None  # would not read this same document back correctly: don't keep it
    return layout


# ---------------- reading with a learned layout ----------------

def _cell(lines: list[str], n: int, spec: dict, spans: bool = False) -> str:
    m = n + int(spec.get("dy", 0))
    if not 0 <= m < len(lines):
        return ""
    x = spec["x"]
    if spans:
        return " ".join(t for _, _, t in _at(lines[m], x, spans=True))
    tok = _best(lines[m], x)
    return tok[2] if tok else ""


def apply(text: str, layout: dict | None) -> list[dict]:
    """Items read with a learned layout, in doc_reader's item shape. [] when it doesn't fit this document."""
    if not layout or layout.get("v") != VERSION:
        return []
    lines = lines_of(text)
    fields = layout.get("fields") or {}
    qx, px = layout["qty"], layout["rate"]
    items: list[dict] = []
    for n, ln in enumerate(lines):
        if STOP.match(ln):
            if items:
                break
            continue
        q, p = _best(ln, qx), _best(ln, px)
        if not q or not p or q == p or not dec(q[2]) or not dec(p[2]) or dec(q[2]) <= 0 or dec(p[2]) <= 0:
            continue
        code = re.sub(r"[^A-Za-z0-9/._-]", "", _cell(lines, n, fields["code"]))[:40] if "code" in fields else ""
        name = _cell(lines, n, fields["name"], spans=True) if "name" in fields else ""
        if "name" in fields and not LETTERS.search(name):
            continue  # a tax summary or page number in the same columns, not an item
        if "code" in fields and not code and "name" not in fields:
            continue
        gst_rate = ""
        if "gst" in fields and dec(_cell(lines, n, fields["gst"])) is not None:
            gst_rate = format(dec(_cell(lines, n, fields["gst"])).normalize(), "f")
        elif "gst_half" in fields and dec(_cell(lines, n, fields["gst_half"])) is not None:
            gst_rate = format((dec(_cell(lines, n, fields["gst_half"])) * 2).normalize(), "f")
        disc = _cell(lines, n, fields["disc"]) if "disc" in fields else ""
        hsn = re.sub(r"\D", "", _cell(lines, n, fields["hsn"]))[:8] if "hsn" in fields else ""
        unit = _cell(lines, n, fields["unit"])[:10] if "unit" in fields else ""
        items.append({"name": " ".join((name or code).split())[:80], "code": code, "hsn": hsn,
                      "qty": q[2].replace(",", ""), "unit": unit if LETTERS.search(unit) else "",
                      "rate": p[2].replace(",", "").lstrip("₹"), "discount": disc if dec(disc) else "",
                      "gst_rate": gst_rate})
        if len(items) >= 60:
            break
    return items
