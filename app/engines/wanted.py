"""Wanted list: what to order from suppliers.

Two sources, shown together:
- Requests: a customer asked for something the shop didn't have (or the owner noted it). Each is a WantedItem with
  who asked, so the owner can tell them when it comes. Status open -> ordered -> arrived -> done
  (customer told), or dropped.
- Low stock: items at or below their reorder level (engines/stock.py) that aren't already on the list. Suggested
  qty refills to twice the warning level. "Ordered" on a low-stock item adds it to the list as ordered, so it stops
  showing until it arrives.

A purchase bill (not a supplier credit note) marks open/ordered requests with the same item name (case ignored)
as arrived; cancelling that purchase puts them back to ordered. Read-only otherwise: nothing here moves stock or
money, and nothing is sent to customers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines import gst, stock
from app.engines.credit import normalize_phone
from app.models import Business, Item, WantedItem, utcnow

STATUSES = ("open", "ordered", "arrived", "done", "dropped")  # done = customer told, off the list
ACTIVE = ("open", "ordered")


class WantedError(ValueError):
    pass


def _key(name: str) -> str:
    return " ".join(str(name or "").split()).lower()


def _qty(raw) -> str | None:
    raw = str(raw or "").strip()
    if not raw:
        return None
    q = stock.dec(raw)
    if q <= 0 or q != q.quantize(Decimal("0.001")):
        raise WantedError("bad_qty")
    return gst.qty_text(q)


def _item(session: Session, business: Business, name: str) -> Item | None:
    k = _key(name)
    for it in session.scalars(select(Item).where(Item.business_id == business.id, Item.active.is_(True))):
        if _key(it.name) == k:
            return it
    return None


def add(session: Session, business: Business, name: str, qty: str = "", asked_by: str = "", phone: str = "",
        note: str = "", actor: str = "owner", at: datetime | None = None, status: str = "open") -> WantedItem:
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise WantedError("no_name")
    if status not in ACTIVE:
        raise WantedError("bad_status")
    ph = None
    if str(phone or "").strip():
        ph = normalize_phone(phone)
        if ph is None:
            raise WantedError("bad_phone")
    item = _item(session, business, name)
    w = WantedItem(business_id=business.id, name=item.name if item else name, qty=_qty(qty),
                   asked_by=" ".join(str(asked_by or "").split())[:80] or None, phone=ph,
                   note=" ".join(str(note or "").split())[:200] or None, item_id=item.id if item else None,
                   status=status, actor=actor[:40], created_at=at or utcnow())
    session.add(w)
    session.flush()
    return w


def get(session: Session, business: Business, wanted_id: int) -> WantedItem:
    w = session.get(WantedItem, wanted_id)
    if w is None or w.business_id != business.id:
        raise WantedError("not_found")
    return w


def set_status(session: Session, business: Business, w: WantedItem, status: str,
               at: datetime | None = None) -> WantedItem:
    if w.business_id != business.id:
        raise WantedError("not_found")
    if status not in STATUSES:
        raise WantedError("bad_status")
    w.status = status
    w.updated_at = at or utcnow()
    if status != "arrived":
        w.purchase_id = None
    session.flush()
    return w


def order_low_item(session: Session, business: Business, item: Item, qty: str, actor: str = "owner",
                   at: datetime | None = None) -> WantedItem:
    """A low-stock item was ordered: it goes on the list as ordered (until a purchase bill brings it in)."""
    if item.business_id != business.id:
        raise WantedError("not_found")
    return add(session, business, item.name, qty, actor=actor, at=at, status="ordered")


def on_purchase(session: Session, business: Business, pb) -> list[WantedItem]:
    """A purchase bill came in: requests for the same items have arrived."""
    if pb.kind != "purchase":
        return []
    names = {_key(ln.get("name", "")) for ln in pb.lines if stock.dec(ln.get("qty")) > 0}
    done = []
    for w in session.scalars(select(WantedItem).where(WantedItem.business_id == business.id,
                                                      WantedItem.status.in_(ACTIVE))):
        if _key(w.name) in names:
            w.status, w.purchase_id, w.updated_at = "arrived", pb.id, pb.created_at or utcnow()
            done.append(w)
    session.flush()
    return done


def on_purchase_cancel(session: Session, business: Business, pb, at: datetime | None = None) -> None:
    for w in session.scalars(select(WantedItem).where(WantedItem.business_id == business.id,
                                                      WantedItem.purchase_id == pb.id)):
        w.status, w.purchase_id, w.updated_at = "ordered", None, at or utcnow()
    session.flush()


@dataclass
class Low:
    item: Item
    on_hand: Decimal
    level: Decimal
    suggest: str  # qty to order: refill to twice the warning level


@dataclass
class Wanted:
    open: list[WantedItem]
    ordered: list[WantedItem]
    arrived: list[WantedItem]  # recent, so the owner can tell the customers who asked
    low: list[Low]

    @property
    def to_order(self) -> int:
        return len(self.open) + len(self.low)


def build(session: Session, business: Business, arrived_limit: int = 30) -> Wanted:
    rows = session.scalars(select(WantedItem).where(WantedItem.business_id == business.id,
                                                    WantedItem.status.in_(("open", "ordered", "arrived")))
                           .order_by(WantedItem.created_at, WantedItem.id)).all()
    open_ = [w for w in rows if w.status == "open"]
    ordered = [w for w in rows if w.status == "ordered"]
    arrived = sorted((w for w in rows if w.status == "arrived"), key=lambda w: (w.updated_at or w.created_at, w.id),
                     reverse=True)[:arrived_limit]
    listed = {_key(w.name) for w in open_ + ordered}
    low = []
    for r in stock.low_rows(session, business):
        if r.low and r.item.active and _key(r.item.name) not in listed:
            level = stock.dec(r.item.reorder_level)
            need = max(level * 2 - r.qty, Decimal(1))
            low.append(Low(r.item, r.qty, level, gst.qty_text(need)))
    return Wanted(open_, ordered, arrived, low)


def order_lines(w: Wanted) -> list[tuple[str, str]]:
    """(name, qty) to ask the supplier for: open requests merged by name (qty added up when every request says
    one) plus low-stock suggestions (with the item's unit)."""
    merged: dict[str, list] = {}
    for x in w.open:
        m = merged.setdefault(_key(x.name), [x.name, Decimal(0), True])
        if x.qty:
            m[1] += stock.dec(x.qty)
        else:
            m[2] = False
    out = [(name, gst.qty_text(total) if all_qty and total > 0 else "") for name, total, all_qty in merged.values()]
    out += [(lw.item.name, f"{lw.suggest} {lw.item.unit}".strip()) for lw in w.low]
    return out


def share_text(business: Business, w: Wanted, title: str) -> str:
    lines = [f"{title} - {business.name}" if business.name else title]
    for i, (name, qty) in enumerate(order_lines(w), 1):
        lines.append(f"{i}. {name}" + (f" - {qty}" if qty else ""))
    return "\n".join(lines)
