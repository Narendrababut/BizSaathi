"""Price adjustment: change many items' sale price (or MRP) at once, and undo it.

- Which items: all, a category, a brand, the items bought from one supplier, or typed words (the bills' item
  search: short forms, spellings, typos; plus name/brand/HSN/barcode text);
  only active items that already have the price being changed (a margin needs a cost price instead).
- How: up or down by a % or by Rs per piece, or (sale price only) set to a margin % on the cost price
  (Item.cost_paise, the final purchase rate of the latest purchase; Item.purchase_paise when there is none).
- Rs amounts and rounding work on the price the customer sees: with GST when the shop charges GST on top
  (the item list keeps it before GST: converted back), as typed for MRP-style shops and shops without GST.
  Rounding: none, or to the nearest Rs 1 / 5 / 10.
- Sale price changes also move the item's second-unit price (per kg, Item.alt_price_paise) by the same % (or
  the margin on cost per kg); a Rs change leaves it as it is (a Rs per piece is not a Rs per kg). Price batches with
  their own sale price (StockBatch.sell_paise) and stock left change the same way, so the bill picks up the new
  price whichever batch it sells from.
- A sale price above the MRP (with GST) is shown and left out unless the owner ticks it (selling above MRP is
  not allowed for packed goods).
- Money is integer paise, worked out here only. Saved as a PriceChange with every old and new price; Undo puts the
  old price back on each item, batch and per-kg price still at the new one (later edits are left alone).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines import barcodes, gst, item_search, pricing, stock
from app.models import Business, Item, PriceChange, PurchaseBill, StockBatch, StockMove, Supplier, utcnow

FIELDS = ("sale", "mrp")
HOWS = ("up_pct", "down_pct", "up_amt", "down_amt", "margin")
ROUNDINGS = (0, 100, 500, 1000)
MAX_ITEMS = 2000
MAX_PCT = Decimal(500)


class PriceError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


@dataclass
class Rule:
    field: str = "sale"
    how: str = "up_pct"
    value: Decimal = Decimal(0)  # % or Rs
    rounding: int = 0  # paise

    def check(self) -> None:
        if self.field not in FIELDS:
            raise PriceError("bad_field")
        if self.how not in HOWS or (self.how == "margin" and self.field != "sale"):
            raise PriceError("bad_how")
        if self.rounding not in ROUNDINGS:
            raise PriceError("bad_rounding")
        if not self.value.is_finite() or self.value <= 0 and self.how != "margin" or self.value < 0:
            raise PriceError("bad_value")
        if self.how.endswith("_pct") or self.how == "margin":
            if self.value > MAX_PCT or (self.how == "down_pct" and self.value >= 100):
                raise PriceError("bad_value")
        elif self.value > Decimal(10_000_000):
            raise PriceError("bad_value")


def parse_value(raw: str) -> Decimal:
    text = str(raw or "").strip().replace(",", "").rstrip("%").replace("₹", "").replace("Rs", "").strip()
    try:
        v = Decimal(text)
    except InvalidOperation:
        raise PriceError("bad_value", str(raw)[:20]) from None
    if not v.is_finite():
        raise PriceError("bad_value", str(raw)[:20])
    return v


@dataclass
class Which:
    category: str = ""
    brand: str = ""
    supplier_id: int | None = None
    q: str = ""

    def words(self, supplier_name: str = "") -> str:
        parts = [f"category {self.category}" if self.category else "", f"brand {self.brand}" if self.brand else "",
                 f"from {supplier_name}" if supplier_name else "", f'"{self.q}"' if self.q else ""]
        return ", ".join(p for p in parts if p) or "all items"


def _rhu(v: Decimal) -> int:
    return int(v.quantize(Decimal(1), ROUND_HALF_UP))


def _with_gst(business: Business, gst_bp: int) -> bool:
    """The item list keeps the sale price before GST but the customer pays it with GST."""
    return gst.charges_gst(business) and not pricing.incl_prices(business) and bool(gst_bp)


def shown(business: Business, item: Item, paise: int) -> int:
    """A stored sale price as the customer pays it."""
    return _rhu(Decimal(paise) * (10000 + item.gst_bp) / 10000) if _with_gst(business, item.gst_bp) else paise


def stored(business: Business, item: Item, paise: int) -> int:
    return _rhu(Decimal(paise) * 10000 / (10000 + item.gst_bp)) if _with_gst(business, item.gst_bp) else paise


def _round(paise: int, step: int) -> int:
    if not step:
        return paise
    return max(step, _rhu(Decimal(paise) / step) * step)


def _cost(item: Item) -> int | None:
    return item.cost_paise or item.purchase_paise or None


def _sale_from_cost(business: Business, item: Item, cost: int, rule: Rule) -> int:
    """Price before GST at the margin on cost, as the customer pays it (shown)."""
    before_gst = Decimal(cost) * (10000 + int(rule.value * 100)) / 10000
    if gst.charges_gst(business) and item.gst_bp:  # the customer pays GST on top of it
        return _rhu(before_gst * (10000 + item.gst_bp) / 10000)
    return _rhu(before_gst)


def _apply(rule: Rule, old_shown: int, from_cost: int | None = None) -> int:
    if rule.how == "margin":
        new = from_cost or 0
    elif rule.how == "up_pct":
        new = _rhu(Decimal(old_shown) * (100 + rule.value) / 100)
    elif rule.how == "down_pct":
        new = _rhu(Decimal(old_shown) * (100 - rule.value) / 100)
    elif rule.how == "up_amt":
        new = old_shown + _rhu(rule.value * 100)
    else:
        new = old_shown - _rhu(rule.value * 100)
    return _round(new, rule.rounding)


@dataclass
class Change:
    item: Item
    old: int  # stored, as the item list keeps it
    new: int
    old_shown: int  # as the customer pays it
    new_shown: int
    old_alt: int | None = None
    new_alt: int | None = None
    batches: list[tuple[StockBatch, int, int]] = field(default_factory=list)  # (batch, old, new) stored
    above_mrp: bool = False
    problem: str = ""  # "" | below_zero | no_cost

    @property
    def ok(self) -> bool:
        return not self.problem


def items(session: Session, business: Business, which: Which) -> list[Item]:
    q = select(Item).where(Item.business_id == business.id, Item.active.is_(True))
    if which.category:
        q = q.where(Item.category == which.category)
    if which.brand:
        q = q.where(Item.brand == which.brand)
    if which.supplier_id is not None:
        s = session.get(Supplier, which.supplier_id)
        if s is None or s.business_id != business.id:
            raise PriceError("no_supplier")
        bought = (select(StockMove.item_id).join(PurchaseBill, PurchaseBill.id == StockMove.purchase_id)
                  .where(StockMove.business_id == business.id, PurchaseBill.supplier_id == s.id,
                         PurchaseBill.cancelled_at.is_(None)))
        q = q.where(Item.id.in_(bought))
    rows = list(session.scalars(q.order_by(Item.name)))
    return matching_words(session, business, rows, which.q)


def matching_words(session: Session, business: Business, rows: list[Item], typed: str) -> list[Item]:
    """The rows the typed words mean, best first: the item search used on bills (short forms "stblzr" ~ "Stabilizer",
    other spellings, typos, brand/category words), plus plain text inside name / brand / HSN / barcode, plus a
    scanned barcode. Nothing typed = all rows."""
    typed = " ".join((typed or "").split())
    if not typed:
        return rows
    words = typed.lower().split()
    by_id = {i.id: i for i in rows}
    order: dict[int, float] = {}
    if barcodes.looks_like(typed):
        hit = barcodes.find(session, business.id, typed)
        if hit is not None and hit.id in by_id:
            order[hit.id] = 1e9
    idx = item_search.index_for(business.id, item_search.rows_of(session, business.id))
    for h in idx.search(typed, limit=len(idx.names) or 1, miss=False):
        if h.id in by_id:
            order.setdefault(h.id, h.score)
    for i in rows:
        if i.id not in order and all(w in f"{i.name} {i.brand or ''} {i.category or ''} {i.hsn or ''} "
                                          f"{i.barcode or ''}".lower() for w in words):
            order[i.id] = 0.0
    return sorted((by_id[i] for i in order), key=lambda it: (-order[it.id], it.name.lower()))


def preview(session: Session, business: Business, which: Which, rule: Rule) -> list[Change]:
    """What the rule would do to each matching item (items without the price are left out)."""
    rule.check()
    found = items(session, business, which)
    if len(found) > MAX_ITEMS:
        raise PriceError("too_many", str(len(found)))
    out: list[Change] = []
    batches: dict[int, list[StockBatch]] = {}
    if rule.field == "sale" and found:
        ids = [i.id for i in found]
        for k in range(0, len(ids), 500):
            for b in session.scalars(select(StockBatch).where(StockBatch.business_id == business.id,
                                                              StockBatch.item_id.in_(ids[k:k + 500]),
                                                              StockBatch.sell_paise.is_not(None))):
                batches.setdefault(b.item_id, []).append(b)
    for it in found:
        out.append(_change(session, business, it, rule, batches.get(it.id, [])))
    return [c for c in out if c is not None and (c.new != c.old or c.problem)]


def _change(session: Session, business: Business, it: Item, rule: Rule, batches: list[StockBatch]) -> Change | None:
    if rule.field == "mrp":
        if not it.mrp_paise:
            return None
        new = _apply(rule, it.mrp_paise)
        return Change(it, it.mrp_paise, new, it.mrp_paise, new, problem="" if new > 0 else "below_zero")
    cost = _cost(it)
    if rule.how == "margin":
        if not cost:
            return Change(it, it.price_paise or 0, it.price_paise or 0, 0, 0, problem="no_cost") \
                if it.price_paise else None
    elif not it.price_paise:
        return None
    old = it.price_paise or 0
    old_shown = shown(business, it, old) if old else 0
    new_shown = _apply(rule, old_shown, _sale_from_cost(business, it, cost, rule) if rule.how == "margin" else None)
    if new_shown <= 0:
        return Change(it, old, old, old_shown, old_shown, problem="below_zero")
    c = Change(it, old, stored(business, it, new_shown), old_shown, new_shown)
    c.above_mrp = bool(it.mrp_paise and new_shown > it.mrp_paise)
    if it.alt_price_paise and it.alt_unit and it.alt_unit != "-":
        per = stock.dec(it.alt_per)
        if rule.how.endswith("_pct"):
            c.old_alt = it.alt_price_paise
            c.new_alt = stored(business, it, _apply(rule, shown(business, it, it.alt_price_paise)))
        elif rule.how == "margin" and per > 0:
            c.old_alt = it.alt_price_paise
            c.new_alt = stored(business, it, _round(_rhu(Decimal(_sale_from_cost(business, it, cost, Rule(
                "sale", "margin", rule.value))) / per), rule.rounding))
        if c.new_alt is not None and c.new_alt <= 0:
            c.old_alt = c.new_alt = None
    if batches:
        left = stock.left_by_batch(session, business, it)
        for b in batches:
            if left.get(b.id, Decimal(0)) <= 0:
                continue
            if rule.how == "margin":
                nb = _apply(rule, 0, _sale_from_cost(business, it, b.cost_paise, rule))
            else:
                nb = _apply(rule, shown(business, it, b.sell_paise))
            if nb > 0 and stored(business, it, nb) != b.sell_paise:
                c.batches.append((b, b.sell_paise, stored(business, it, nb)))
    return c


def record(session: Session, business: Business, which: Which, rule: Rule, chosen: set[int] | None,
           actor: str = "owner", at: datetime | None = None, note: str = "", supplier_name: str = ""
           ) -> PriceChange | None:
    """Save the new prices of the chosen items (None = every item without a problem and not above MRP)."""
    at = at or utcnow()
    changes = [c for c in preview(session, business, which, rule) if c.ok]
    if chosen is None:
        changes = [c for c in changes if not c.above_mrp]
    else:
        changes = [c for c in changes if c.item.id in chosen]
    if not changes:
        return None
    lines = []
    for c in changes:
        if rule.field == "mrp":
            c.item.mrp_paise = c.new
        else:
            c.item.price_paise = c.new
            if c.new_alt is not None:
                c.item.alt_price_paise = c.new_alt
            for b, _, nb in c.batches:
                b.sell_paise = nb
        lines.append({"item_id": c.item.id, "name": c.item.name, "old": c.old, "new": c.new,
                      "old_alt": c.old_alt, "new_alt": c.new_alt,
                      "batches": [{"id": b.id, "old": ob, "new": nb} for b, ob, nb in c.batches]})
    pc = PriceChange(business_id=business.id, field=rule.field, how=rule.how, value=gst.qty_text(rule.value),
                     rounding=rule.rounding, which=which.words(supplier_name)[:200],
                     note=(note or "").strip()[:200] or None, lines=lines, actor=actor[:40], created_at=at)
    session.add(pc)
    session.flush()
    return pc


def get(session: Session, business: Business, change_id: int) -> PriceChange:
    pc = session.get(PriceChange, change_id)
    if pc is None or pc.business_id != business.id:
        raise PriceError("not_found")
    return pc


def undo(session: Session, business: Business, pc: PriceChange, at: datetime | None = None) -> tuple[int, int]:
    """Old prices back where the new price is still there. -> (items put back, items changed since: left)."""
    if pc.business_id != business.id:
        raise PriceError("not_found")
    if pc.cancelled_at is not None:
        raise PriceError("already_undone")
    back = left = 0
    for ln in pc.lines:
        it = session.get(Item, ln["item_id"])
        if it is None or it.business_id != business.id:
            continue
        attr = "mrp_paise" if pc.field == "mrp" else "price_paise"
        if getattr(it, attr) == ln["new"]:
            setattr(it, attr, ln["old"])
            back += 1
        else:
            left += 1
        if ln.get("new_alt") is not None and it.alt_price_paise == ln["new_alt"]:
            it.alt_price_paise = ln["old_alt"]
        for bl in ln.get("batches") or []:
            b = stock.get_batch(session, business, bl["id"])
            if b is not None and b.sell_paise == bl["new"]:
                b.sell_paise = bl["old"]
    pc.cancelled_at = at or utcnow()
    session.flush()
    return back, left


def recent(session: Session, business: Business, limit: int = 20) -> list[PriceChange]:
    return list(session.scalars(select(PriceChange).where(PriceChange.business_id == business.id)
                                .order_by(PriceChange.id.desc()).limit(limit)))


def brands(session: Session, business: Business) -> list[str]:
    return sorted({b for b in session.scalars(select(Item.brand).where(
        Item.business_id == business.id, Item.active.is_(True), Item.brand.is_not(None))) if b})


def suppliers(session: Session, business: Business) -> list[Supplier]:
    return list(session.scalars(select(Supplier).where(Supplier.business_id == business.id).order_by(Supplier.name)))
