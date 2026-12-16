"""Stock: quantities on hand per item, moved only by documents (CLAUDE.md design rule), valued at weighted average.

- A bill / credit note / purchase line moves stock only when its name matches an active Item (case ignored);
  other lines (services, one-off goods) don't.
- Opening stock = Item.opening_stock, valued at Item.purchase_paise.
- Weighted average cost = (opening value + cost of everything bought) / (opening qty + qty bought); purchase
  cost = the line's taxable value, plus its GST when no input credit was taken.
- On hand = opening + all moves. Closing stock value = on hand x average cost (used by the P&L / balance sheet).
- Cancelling a document adds the opposite moves (append-only).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import gst
from app.models import Bill, Business, Item, PurchaseBill, StockMove, utcnow

BUY = ("purchase", "purchase_return")


def _ex_gst(paise: int, gst_bp: int) -> int:
    return int((Decimal(paise) * 10000 / (10000 + gst_bp)).quantize(Decimal(1), ROUND_HALF_UP)) if gst_bp else paise


def dec(raw) -> Decimal:
    try:
        return Decimal(str(raw or "0").strip() or "0")
    except InvalidOperation:
        return Decimal(0)


def _items(session: Session, business: Business) -> dict[str, Item]:
    return {i.name.lower(): i for i in session.scalars(select(Item).where(Item.business_id == business.id,
                                                                          Item.active.is_(True)))}


def _move(session: Session, business: Business, lines: list[dict], kind: str, sign: int, on: date, at: datetime,
          cost_with_tax: bool = False, **ref) -> None:
    items = _items(session, business)
    for ln in lines:
        item = items.get(str(ln.get("name", "")).lower())
        qty = dec(ln.get("qty"))
        if item is None or qty <= 0:
            continue
        value = 0
        if kind in BUY:
            value = ln.get("taxable_paise", 0)
            if cost_with_tax:
                value += ln.get("cgst_paise", 0) + ln.get("sgst_paise", 0) + ln.get("igst_paise", 0)
        session.add(StockMove(business_id=business.id, item_id=item.id, kind=kind, qty=gst.qty_text(sign * qty),
                              value_paise=sign * value, on=on, created_at=at, **ref))
        if kind == "purchase" and value > 0:  # the item's cost price = this bill's final purchase rate per piece
            item.cost_paise = int((Decimal(value) / qty).quantize(Decimal(1), ROUND_HALF_UP))
            item.cost_incl_gst = cost_with_tax and bool(ln.get("gst_bp"))
    session.flush()


def on_bill(session: Session, business: Business, bill: Bill) -> None:
    at = bill.created_at or utcnow()
    _move(session, business, bill.items, "sale", -1, to_ist(at).date(), at, bill_id=bill.id)


def on_credit_note(session: Session, business: Business, cn) -> None:
    _move(session, business, cn.lines, "sale_return", 1, to_ist(cn.created_at).date(), cn.created_at,
          credit_note_id=cn.id)


def on_purchase(session: Session, business: Business, pb) -> None:
    kind, sign = ("purchase", 1) if pb.kind == "purchase" else ("purchase_return", -1)
    _move(session, business, pb.lines, kind, sign, pb.doc_date, pb.created_at, cost_with_tax=not pb.itc,
          purchase_id=pb.id)


def reverse(session: Session, business: Business, at: datetime | None = None, *, bill_id: int | None = None,
            purchase_id: int | None = None) -> None:
    """The document was cancelled: every move it made gets its opposite."""
    at = at or utcnow()
    q = select(StockMove).where(StockMove.business_id == business.id, StockMove.cancels_id.is_(None))
    q = q.where(StockMove.bill_id == bill_id) if bill_id is not None else q.where(StockMove.purchase_id == purchase_id)
    done = set(session.scalars(select(StockMove.cancels_id).where(StockMove.business_id == business.id,
                                                                  StockMove.cancels_id.is_not(None))))
    for m in session.scalars(q).all():
        if m.id in done:
            continue
        session.add(StockMove(business_id=business.id, item_id=m.item_id, kind=m.kind, qty=gst.qty_text(-dec(m.qty)),
                              value_paise=-m.value_paise, bill_id=m.bill_id, purchase_id=m.purchase_id,
                              cancels_id=m.id, on=to_ist(at).date(), created_at=at))
    session.flush()
    if purchase_id is not None:
        _reset_costs(session, business, {m.item_id for m in session.scalars(q.where(StockMove.kind == "purchase"))})


def cancelled_ids(session: Session, business: Business) -> set[int]:
    """Moves that a cancel has reversed."""
    return set(session.scalars(select(StockMove.cancels_id).where(StockMove.business_id == business.id,
                                                                  StockMove.cancels_id.is_not(None))))


def _reset_costs(session: Session, business: Business, item_ids: set[int]) -> None:
    """A purchase was cancelled: each of its items takes its cost price from the latest purchase still standing
    (left as it is when there is none)."""
    if not item_ids:
        return
    gone = cancelled_ids(session, business)
    for item_id in item_ids:
        item = session.get(Item, item_id)
        for m in session.scalars(select(StockMove).where(
                StockMove.business_id == business.id, StockMove.item_id == item_id, StockMove.kind == "purchase",
                StockMove.cancels_id.is_(None), StockMove.value_paise > 0).order_by(StockMove.id.desc())):
            if m.id in gone or dec(m.qty) <= 0:
                continue
            pb = session.get(PurchaseBill, m.purchase_id) if m.purchase_id else None
            item.cost_paise = int((Decimal(m.value_paise) / dec(m.qty)).quantize(Decimal(1), ROUND_HALF_UP))
            item.cost_incl_gst = bool(pb is not None and not pb.itc and any(
                ln.get("gst_bp") for ln in pb.lines if str(ln.get("name", "")).lower() == item.name.lower()))
            break
    session.flush()


@dataclass
class Row:
    item: Item
    opening: Decimal
    qty: Decimal  # on hand
    avg_paise: int  # weighted average cost per unit
    value_paise: int
    low: bool


def summary(session: Session, business: Business, upto: date | None = None) -> list[Row]:
    moves: dict[int, list[StockMove]] = {}
    q = select(StockMove).where(StockMove.business_id == business.id)
    if upto is not None:
        q = q.where(StockMove.on <= upto)
    for m in session.scalars(q):
        moves.setdefault(m.item_id, []).append(m)
    out = []
    for item in session.scalars(select(Item).where(Item.business_id == business.id).order_by(Item.name)):
        ms = moves.get(item.id, [])
        if not item.active and not ms:
            continue
        opening = dec(item.opening_stock)
        bought_qty = opening + sum((dec(m.qty) for m in ms if m.kind in BUY), Decimal(0))
        bought_val = Decimal(opening) * (item.purchase_paise or 0) + sum(m.value_paise for m in ms if m.kind in BUY)
        avg = int((bought_val / bought_qty).quantize(Decimal(1), ROUND_HALF_UP)) if bought_qty > 0 else (
            item.purchase_paise or 0)
        qty = opening + sum((dec(m.qty) for m in ms), Decimal(0))
        value = int((qty * avg).quantize(Decimal(1), ROUND_HALF_UP)) if qty > 0 else 0
        level = dec(item.reorder_level)
        out.append(Row(item, opening, qty, avg, value, bool(item.reorder_level) and qty <= level))
    return out


def opening_value(session: Session, business: Business) -> int:
    total = Decimal(0)
    for item in session.scalars(select(Item).where(Item.business_id == business.id)):
        total += dec(item.opening_stock) * (item.purchase_paise or 0)
    return int(total.quantize(Decimal(1), ROUND_HALF_UP))


def closing_value(session: Session, business: Business, upto: date | None = None) -> int:
    return sum(r.value_paise for r in summary(session, business, upto))


def item_ledger(session: Session, business: Business, item: Item) -> list[StockMove]:
    return list(session.scalars(select(StockMove).where(StockMove.business_id == business.id,
                                                        StockMove.item_id == item.id)
                                .order_by(StockMove.on, StockMove.id)))


def add_new_items(session: Session, business: Business, lines: list[gst.LineIn], at: datetime | None = None
                  ) -> list[str]:
    """A purchase's products that aren't in the item list yet become items (name, HSN, unit, GST, purchase rate), so
    the purchase that follows counts them in stock. Names already there, even switched off, are left alone."""
    known = {i.name.lower() for i in session.scalars(select(Item).where(Item.business_id == business.id))}
    added = []
    for ln in lines:
        name = " ".join(ln.name.split())[:80]
        if not name or name.lower() in known or dec(ln.qty) <= 0:
            continue
        known.add(name.lower())
        rate = _ex_gst(ln.price, ln.gst_bp) if ln.incl else ln.price  # the purchase rate is kept before GST
        session.add(Item(business_id=business.id, name=name, hsn=ln.hsn or None, unit=ln.unit or None,
                         gst_bp=ln.gst_bp, purchase_paise=rate, created_at=at or utcnow()))
        added.append(name)
    session.flush()
    return added


@dataclass
class Effect:
    name: str
    unit: str
    qty: Decimal  # what this document moved (+ in, - out), cancels included
    on_hand: Decimal  # now, after everything


def effect(session: Session, business: Business, lines: list[dict], *, bill_id: int | None = None,
           purchase_id: int | None = None) -> tuple[list[Effect], list[str]]:
    """What a bill or purchase did to stock: per item the quantity it moved and what is on hand now, and the line
    names that moved nothing because they aren't in the item list (services, or a name typed differently)."""
    q = select(StockMove).where(StockMove.business_id == business.id)
    q = q.where(StockMove.bill_id == bill_id) if bill_id is not None else q.where(StockMove.purchase_id == purchase_id)
    moved: dict[int, Decimal] = {}
    for m in session.scalars(q.order_by(StockMove.id)):
        moved[m.item_id] = moved.get(m.item_id, Decimal(0)) + dec(m.qty)
    out, names = [], set()
    for item_id, qty in moved.items():
        item = session.get(Item, item_id)
        total = dec(item.opening_stock) + sum((dec(x) for x in session.scalars(
            select(StockMove.qty).where(StockMove.business_id == business.id, StockMove.item_id == item_id))),
            Decimal(0))
        out.append(Effect(item.name, item.unit or "", qty, total))
        names.add(item.name.lower())
    untracked = [str(ln.get("name", "")) for ln in lines
                 if str(ln.get("name", "")).lower() not in names and dec(ln.get("qty")) > 0]
    return out, untracked


def item_names(session: Session, business: Business) -> list[str]:
    """Active item names, for the bill and purchase forms (pick a name and stock counts the line)."""
    return list(session.scalars(select(Item.name).where(Item.business_id == business.id, Item.active.is_(True))
                                .order_by(Item.name)))
