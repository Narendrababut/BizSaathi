"""Stock adjustment: goods that left (or came into) the shop without a bill: damaged, expired, lost or stolen,
given free (samples, gifts), used in the shop, or found extra. Different from a stock count (stockcount.py), which
sets the stock to a counted number: here the owner says "3 broken, 2 expired" and why.

- Saved as a StockCount with kind `adjust` and a reason; each item gets StockMoves of kind `adjust` (out = minus,
  found = plus), so the history, Undo and price batches work exactly as for a count (stockcount._parts: out of the
  oldest stock first, extra stock into batches that went below zero, then the newest).
- No value on the move: the stock is valued at the item's weighted average cost, so goods written off lower the
  closing stock and the profit at cost (the P&L takes closing stock from the valuation). The value at average cost
  is kept on each line (`value`, signed paise) for the history and the year-end summary.
- Out can't be more than is in stock (count the stock first when the app's number is wrong).
- Dated today or an earlier day (not in the future, not before the oldest bill date, not in a closed year).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import bills, books, gst, stock, stockcount
from app.engines.stockcount import CountError
from app.models import Business, Item, StockCount, StockMove, utcnow

# reason -> direction: -1 goods went out, +1 goods came in
REASONS: dict[str, int] = {"damaged": -1, "expired": -1, "lost": -1, "free": -1, "own_use": -1, "other_out": -1,
                           "found": 1, "other_in": 1}
MAX_LINES = 500


def lines_for(session: Session, business: Business, reason: str, qtys: dict[int, Decimal]) -> list[dict]:
    """What the adjustment would do, item by item: [{item, was, qty (signed), after, value (signed paise)}]."""
    if reason not in REASONS:
        raise CountError("adj_reason")
    qtys = {i: q for i, q in qtys.items() if q}
    if not qtys:
        return []
    if len(qtys) > MAX_LINES:
        raise CountError("too_many")
    sign = REASONS[reason]
    items = list(session.scalars(select(Item).where(Item.business_id == business.id, Item.id.in_(list(qtys)))
                                 .order_by(Item.name)))
    rows = {r.item.id: r for r in stock.summary(session, business, item_ids=[i.id for i in items])}
    out = []
    for it in items:
        r = rows.get(it.id)
        was = r.qty if r is not None else stock.dec(it.opening_stock)
        avg = r.avg_paise if r is not None else (it.purchase_paise or 0)
        qty = sign * qtys[it.id]
        if sign < 0 and qtys[it.id] > max(was, Decimal(0)):
            raise CountError("adj_more", f"{it.name} ({gst.qty_text(max(was, Decimal(0)))} {it.unit or ''})".strip())
        out.append({"item": it, "was": was, "qty": qty, "after": was + qty,
                    "value": int((qty * avg).quantize(Decimal(1), ROUND_HALF_UP))})
    return out


def day_problem(business: Business, day: date, now: datetime) -> str | None:
    if books.year_closed(business, day):
        return "year_closed"
    if day > to_ist(now).date() or day < bills.earliest_bill_date(now):
        return "adj_date"
    return None


def record(session: Session, business: Business, reason: str, qtys: dict[int, Decimal], actor: str = "owner",
           at: datetime | None = None, on: date | None = None, note: str = "") -> StockCount | None:
    """Save the adjustment. None when no item has a quantity."""
    at = at or utcnow()
    on = on or to_ist(at).date()
    problem = day_problem(business, on, at)
    if problem:
        raise CountError(problem)
    found = lines_for(session, business, reason, qtys)
    if not found:
        return None
    sc = StockCount(business_id=business.id, kind="adjust", reason=reason, on=on,
                    note=(note or "").strip()[:200] or None, actor=actor[:40], created_at=at,
                    lines=[{"item_id": f["item"].id, "name": f["item"].name, "unit": f["item"].unit or "",
                            "was": gst.qty_text(f["was"]), "counted": gst.qty_text(f["after"]),
                            "qty": gst.qty_text(f["qty"]), "value": f["value"]} for f in found])
    session.add(sc)
    session.flush()
    for f in found:
        for batch_id, part in stockcount._parts(session, business, f["item"], f["qty"]):
            session.add(StockMove(business_id=business.id, item_id=f["item"].id, kind="adjust",
                                  qty=gst.qty_text(part), value_paise=0, count_id=sc.id, batch_id=batch_id,
                                  on=on, created_at=at))
        session.flush()
    return sc


def value_of(sc: StockCount) -> int:
    """Signed value at average cost of an adjustment (negative = written off)."""
    return sum(int(ln.get("value") or 0) for ln in sc.lines)
