"""Stock count: set the stock to what is really on the shelf.

The owner counts the goods (all of them, a shelf, a category or just a few items) and types the counted quantity.
Each counted item whose stock in the app is different gets one StockMove of kind `count` (counted - in the app),
so the stock becomes exactly the counted number. Items not counted are left as they are.

- Append-only like every other stock move; undo = the opposite moves (cancel()), dated the count's day.
- No value on the move: the stock is then valued at the item's weighted average cost, so a shortage lowers the
  closing stock (and the profit) at cost, an excess raises it. No voucher: the P&L takes closing stock from the
  stock valuation (engines/reports.py), so the books follow by themselves.
- Price batches: a shortage is taken out of the oldest stock first (like a sale); extra stock first fills batches
  that went below zero, then goes into the newest batch.
- A sheet (xlsx/csv) with an item column and a counted column can be uploaded for a big count (read_sheet()).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import barcodes, books, gst, stock
from app.models import Business, Item, StockCount, StockMove, utcnow

MAX_LINES = 2000  # items in one count


class CountError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


@dataclass
class Change:
    item: Item
    was: Decimal  # stock in the app
    counted: Decimal

    @property
    def diff(self) -> Decimal:
        return self.counted - self.was


def parse_qty(raw) -> Decimal | None:
    """A counted quantity: a plain number, 0 or more (blank = not counted)."""
    text = str(raw if raw is not None else "").strip().replace(",", "")
    if not text:
        return None
    try:
        q = Decimal(text)
    except InvalidOperation:
        raise CountError("bad_qty", text[:20]) from None
    if not q.is_finite() or q < 0 or q > Decimal("10000000"):
        raise CountError("bad_qty", text[:20])
    return q


def items_for(session: Session, business: Business, q: str = "", category: str = "", limit: int = 100,
              offset: int = 0) -> tuple[list[Item], int]:
    """Active items for the count page (by name), optionally one category or the ones matching typed words."""
    base = select(Item).where(Item.business_id == business.id, Item.active.is_(True))
    if category:
        base = base.where(Item.category == category)
    rows = list(session.scalars(base.order_by(Item.name)))
    words = [w for w in q.lower().split() if w]
    code = barcodes.clean(q) if barcodes.looks_like(q) else None
    if code:  # a scanned / typed barcode: its item (HSN digits still match as typed)
        rows = [i for i in rows if i.barcode == code or code in (i.hsn or "")]
    elif words:
        rows = [i for i in rows if all(w in f"{i.name} {i.brand or ''} {i.hsn or ''}".lower() for w in words)]
    return rows[offset:offset + limit], len(rows)


def categories(session: Session, business: Business) -> list[str]:
    return sorted({c for c in session.scalars(select(Item.category).where(
        Item.business_id == business.id, Item.active.is_(True), Item.category.is_not(None))) if c})


def changes(session: Session, business: Business, counted: dict[int, Decimal]) -> list[Change]:
    """What the count would change, item by item (only items of this business; unchanged ones included)."""
    if len(counted) > MAX_LINES:
        raise CountError("too_many")
    if not counted:
        return []
    items = list(session.scalars(select(Item).where(Item.business_id == business.id,
                                                    Item.id.in_(list(counted))).order_by(Item.name)))
    have = stock.on_hand(session, business, items)
    return [Change(i, have[i.id], counted[i.id]) for i in items]


def _parts(session: Session, business: Business, item: Item, diff: Decimal) -> list[tuple[int | None, Decimal]]:
    """Which price batches the difference comes out of / goes into."""
    if diff < 0:
        return [(b, -q) for b, q in stock._take(session, business, item, -diff, None)]
    left = stock.left_by_batch(session, business, item)
    batches = stock._oldest_first(session, business, item)
    out: list[tuple[int | None, Decimal]] = []
    rest = diff
    for b_id in [None] + [b.id for b in batches]:
        short = -left.get(b_id, Decimal(0))
        if rest <= 0 or short <= 0:
            continue
        part = min(short, rest)
        out.append((b_id, part))
        rest -= part
    if rest > 0:
        newest = batches[-1].id if batches else None
        out.append((newest, rest))
    merged: dict[int | None, Decimal] = {}
    for b_id, q in out:
        merged[b_id] = merged.get(b_id, Decimal(0)) + q
    return list(merged.items())


def record(session: Session, business: Business, counted: dict[int, Decimal], actor: str = "owner",
           at: datetime | None = None, note: str = "") -> StockCount | None:
    """Save the count: stock of every counted item becomes the counted qty. None when nothing differs."""
    at = at or utcnow()
    found = changes(session, business, counted)
    moved = [c for c in found if c.diff != 0]
    if not moved:
        return None
    on: date = to_ist(at).date()
    sc = StockCount(business_id=business.id, kind="count", on=on, note=(note or "").strip()[:200] or None,
                    actor=actor[:40],
                    created_at=at, lines=[{"item_id": c.item.id, "name": c.item.name, "unit": c.item.unit or "",
                                           "was": gst.qty_text(c.was), "counted": gst.qty_text(c.counted)}
                                          for c in found])
    session.add(sc)
    session.flush()
    for c in moved:
        for batch_id, part in _parts(session, business, c.item, c.diff):
            session.add(StockMove(business_id=business.id, item_id=c.item.id, kind="count",
                                  qty=gst.qty_text(part), value_paise=0, count_id=sc.id, batch_id=batch_id,
                                  on=on, created_at=at))
        session.flush()  # the next item's batches see this one's moves (same item twice can't happen: dict)
    return sc


def get(session: Session, business: Business, count_id: int) -> StockCount:
    sc = session.get(StockCount, count_id)
    if sc is None or sc.business_id != business.id:
        raise CountError("not_found")
    return sc


def cancel(session: Session, business: Business, sc: StockCount, at: datetime | None = None) -> StockCount:
    """Undo a count saved by mistake: its moves get their opposites (on the count's own day)."""
    if sc.business_id != business.id:
        raise CountError("not_found")
    if sc.cancelled_at is not None:
        raise CountError("already_cancelled")
    if books.year_closed(business, sc.on):
        raise CountError("year_closed")
    at = at or utcnow()
    stock.reverse(session, business, at, count_id=sc.id, on=sc.on)
    sc.cancelled_at = at
    session.flush()
    return sc


def recent(session: Session, business: Business, limit: int = 20, kind: str = "count") -> list[StockCount]:
    return list(session.scalars(select(StockCount).where(StockCount.business_id == business.id,
                                                         StockCount.kind == kind)
                                .order_by(StockCount.id.desc()).limit(limit)))


def moved_by(session: Session, business: Business, sc: StockCount) -> dict[int, Decimal]:
    """item_id -> qty the count moved (before any undo)."""
    out: dict[int, Decimal] = {}
    for m in session.scalars(select(StockMove).where(StockMove.business_id == business.id,
                                                     StockMove.count_id == sc.id,
                                                     StockMove.cancels_id.is_(None))):
        out[m.item_id] = out.get(m.item_id, Decimal(0)) + stock.dec(m.qty)
    return out


ITEM_HEADS = ("item", "item name", "name", "product", "particulars", "description")
COUNT_HEADS = ("counted", "counted qty", "count", "physical", "physical stock", "actual", "actual stock",
               "on shelf", "closing", "qty", "quantity")


def read_sheet(session: Session, business: Business, data: bytes, filename: str = "") -> tuple[dict[int, Decimal],
                                                                                               list[str]]:
    """An uploaded count sheet (the one from count.xlsx, or any sheet with an item column and a counted column) ->
    (item_id -> counted qty, names that are not in the item list). Blank counted cells are skipped."""
    from app.engines.importer import _rows

    by_name = {i.name.lower(): i for i in session.scalars(select(Item).where(Item.business_id == business.id,
                                                                            Item.active.is_(True)))}
    counted: dict[int, Decimal] = {}
    unknown: list[str] = []
    for _title, rows in _rows(data, filename):
        name_col = qty_col = None
        for row in rows:
            cells = [str(c).strip() if c is not None else "" for c in row]
            if name_col is None:
                low = [c.lower() for c in cells]
                name_col = next((low.index(h) for h in ITEM_HEADS if h in low), None)
                qty_col = next((low.index(h) for h in COUNT_HEADS if h in low), None)
                if name_col is None or qty_col is None:
                    name_col = qty_col = None
                continue
            name = cells[name_col] if name_col < len(cells) else ""
            raw = cells[qty_col] if qty_col < len(cells) else ""
            if not name or not raw:
                continue
            item = by_name.get(" ".join(name.split()).lower())
            if item is None:
                unknown.append(name[:60])
                continue
            q = parse_qty(raw)
            if q is not None:
                counted[item.id] = q
            if len(counted) > MAX_LINES:
                raise CountError("too_many")
        if counted:
            break
    return counted, unknown[:20]
