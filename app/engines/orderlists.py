"""Order lists: what to ask one supplier for (or any supplier: a general list), made from the wanted list or typed.

- Several lists per supplier; each list has lines (name, qty, unit) merged by name.
- Lines can come from the wanted list: customer requests (WantedItem, the line keeps their ids) and low-stock items.
- Share = WhatsApp words (wa.me from the owner's own phone; BizSaathi sends nothing) or a PDF.
- Mark ordered: the requests on the list become "ordered"; every other line gets an "ordered" WantedItem of its own
  (line["made"]), so the purchase bill that brings it in marks it arrived like any request (engines/wanted.py).
  "Not ordered yet" undoes exactly that. Deleting a list undoes it first.
No money: quantities only (staff use it too). Lines can be changed while the list is a draft.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines import gst, stock, wanted
from app.engines.credit import normalize_phone
from app.models import Business, Item, OrderList, Supplier, WantedItem, utcnow

MAX_LINES = 200


class OrderListError(ValueError):
    pass


def _clean(s, n: int) -> str | None:
    return " ".join(str(s or "").split())[:n] or None


def _qty(raw) -> str | None:
    try:
        return wanted._qty(raw)
    except wanted.WantedError:
        raise OrderListError("bad_qty") from None


def _supplier(session: Session, business: Business, supplier: str) -> tuple[int | None, str | None]:
    """Typed supplier name -> (supplier_id of a known supplier, or the typed name). Blank = general list."""
    name = _clean(supplier, 120)
    if not name:
        return None, None
    for s in session.scalars(select(Supplier).where(Supplier.business_id == business.id)):
        if s.name.lower() == name.lower():
            return s.id, None
    return None, name


def _phone(raw) -> str | None:
    if not str(raw or "").strip():
        return None
    ph = normalize_phone(raw)
    if ph is None:
        raise OrderListError("bad_phone")
    return ph


def create(session: Session, business: Business, supplier: str = "", phone: str = "", title: str = "",
           note: str = "", actor: str = "owner", at: datetime | None = None) -> OrderList:
    sid, sname = _supplier(session, business, supplier)
    ol = OrderList(business_id=business.id, supplier_id=sid, supplier_name=sname, phone=_phone(phone),
                   title=_clean(title, 80), note=_clean(note, 300), lines=[], status="draft", actor=actor[:40],
                   created_at=at or utcnow())
    session.add(ol)
    session.flush()
    return ol


def update(session: Session, business: Business, ol: OrderList, supplier: str = "", phone: str = "",
           title: str = "", note: str = "", at: datetime | None = None) -> OrderList:
    _mine(business, ol)
    ol.supplier_id, ol.supplier_name = _supplier(session, business, supplier)
    ol.phone, ol.title, ol.note = _phone(phone), _clean(title, 80), _clean(note, 300)
    ol.updated_at = at or utcnow()
    session.flush()
    return ol


def get(session: Session, business: Business, list_id: int) -> OrderList:
    ol = session.get(OrderList, list_id)
    if ol is None or ol.business_id != business.id:
        raise OrderListError("not_found")
    return ol


def _mine(business: Business, ol: OrderList) -> None:
    if ol.business_id != business.id:
        raise OrderListError("not_found")


def _draft(business: Business, ol: OrderList) -> None:
    _mine(business, ol)
    if ol.status != "draft":
        raise OrderListError("ordered")


def supplier_of(session: Session, ol: OrderList) -> Supplier | None:
    return session.get(Supplier, ol.supplier_id) if ol.supplier_id else None


def supplier_name(session: Session, ol: OrderList) -> str | None:
    """The supplier's name, or None for a general list (any supplier)."""
    s = supplier_of(session, ol)
    return s.name if s else ol.supplier_name


def phone_of(session: Session, ol: OrderList) -> str | None:
    if ol.phone:
        return ol.phone
    s = supplier_of(session, ol)
    return normalize_phone(s.phone) if s and s.phone else None


def lists(session: Session, business: Business) -> list[OrderList]:
    """Drafts first (newest first), then ordered ones (newest first)."""
    rows = session.scalars(select(OrderList).where(OrderList.business_id == business.id)).all()
    return sorted(rows, key=lambda o: (o.status != "draft", -(o.ordered_at or o.created_at).timestamp(), -o.id))


def _key(name: str) -> str:
    return wanted._key(name)


def _sum(a: str | None, b: str | None) -> str | None:
    if not a:
        return b
    if not b:
        return a
    return gst.qty_text(stock.dec(a) + stock.dec(b))


def _put(lines: list[dict], name: str, qty: str | None, unit: str | None, item_id: int | None = None,
         wanted_ids: tuple[int, ...] = ()) -> None:
    k = _key(name)
    for ln in lines:
        if _key(ln["name"]) == k and (ln.get("unit") or "") == (unit or ""):
            ln["qty"] = _sum(ln.get("qty"), qty)
            ln["wanted_ids"] = sorted(set(ln.get("wanted_ids") or []) | set(wanted_ids))
            ln["item_id"] = ln.get("item_id") or item_id
            return
    if len(lines) >= MAX_LINES:
        raise OrderListError("too_many")
    lines.append({"name": name, "qty": qty, "unit": unit, "item_id": item_id, "wanted_ids": sorted(wanted_ids),
                  "made": []})


def _item(session: Session, business: Business, name: str) -> Item | None:
    return wanted._item(session, business, name)


def add_line(session: Session, business: Business, ol: OrderList, name: str, qty: str = "", unit: str = "",
             at: datetime | None = None) -> dict:
    """A typed line (item search or any name). Same name + unit as a line already there = quantities added."""
    _draft(business, ol)
    name = _clean(name, 80)
    if not name:
        raise OrderListError("no_name")
    q = _qty(qty)
    it = _item(session, business, name)
    unit = _clean(unit, 20) or (it.unit if it and it.unit else None)
    lines = [dict(x) for x in ol.lines or []]
    _put(lines, it.name if it else name, q, unit, it.id if it else None)
    ol.lines, ol.updated_at = lines, at or utcnow()
    session.flush()
    return next(x for x in lines if _key(x["name"]) == _key(it.name if it else name))


@dataclass
class Pick:
    """Something on the wanted list that can go on an order list."""
    kind: str  # req (customer request) | low (low stock)
    id: int  # WantedItem id or Item id
    name: str
    qty: str | None
    unit: str | None
    who: str | None = None  # who asked
    on: list[str] | None = None  # names of other draft/ordered lists it is already on


def picks(session: Session, business: Business, ol: OrderList | None = None) -> list[Pick]:
    """Open requests + low-stock items, minus what this list already has. `on` = other lists holding it."""
    w = wanted.build(session, business)
    other: dict[tuple[str, int], list[str]] = {}
    here_req, here_names = set(), set()
    for o in lists(session, business):
        label = o.title or supplier_name(session, o) or f"#{o.id}"
        for ln in o.lines or []:
            for wid in ln.get("wanted_ids") or []:
                (here_req.add(wid) if ol is not None and o.id == ol.id
                 else other.setdefault(("req", wid), []).append(label))
            if ln.get("item_id"):
                if ol is not None and o.id == ol.id:
                    here_names.add(_key(ln["name"]))
                else:
                    other.setdefault(("low", ln["item_id"]), []).append(label)
    out = [Pick("req", x.id, x.name, x.qty, None, x.asked_by, other.get(("req", x.id)))
           for x in w.open if x.id not in here_req]
    out += [Pick("low", lw.item.id, lw.item.name, lw.suggest, lw.item.unit or None, None,
                 other.get(("low", lw.item.id))) for lw in w.low if _key(lw.item.name) not in here_names]
    return out


def add_picked(session: Session, business: Business, ol: OrderList, req_ids: list[int],
               low: dict[int, str], at: datetime | None = None) -> int:
    """Ticked wanted-list rows onto the list: requests by id (their qty), low-stock items by id -> qty typed."""
    _draft(business, ol)
    lines = [dict(x) for x in ol.lines or []]
    n = 0
    for wid in req_ids:
        x = session.get(WantedItem, wid)
        if x is None or x.business_id != business.id or x.status != "open":
            continue
        unit = None
        if x.item_id:
            it = session.get(Item, x.item_id)
            unit = it.unit if it and it.unit else None
        _put(lines, x.name, x.qty, unit, x.item_id, (x.id,))
        n += 1
    for item_id, qty in low.items():
        it = session.get(Item, item_id)
        if it is None or it.business_id != business.id or not it.active:
            continue
        _put(lines, it.name, _qty(qty), it.unit or None, it.id)
        n += 1
    ol.lines, ol.updated_at = lines, at or utcnow()
    session.flush()
    return n


def save_lines(session: Session, business: Business, ol: OrderList, qtys: dict[int, str],
               remove: set[int], at: datetime | None = None) -> None:
    """Edit the lines: new qty per line number, and lines to take off."""
    _draft(business, ol)
    lines = []
    for i, ln in enumerate(ol.lines or []):
        if i in remove:
            continue
        ln = dict(ln)
        if i in qtys:
            ln["qty"] = _qty(qtys[i])
        lines.append(ln)
    ol.lines, ol.updated_at = lines, at or utcnow()
    session.flush()


def mark_ordered(session: Session, business: Business, ol: OrderList, actor: str = "owner",
                 at: datetime | None = None) -> OrderList:
    _draft(business, ol)
    if not ol.lines:
        raise OrderListError("empty")
    at = at or utcnow()
    lines = []
    for ln in ol.lines:
        ln = dict(ln)
        reqs = [x for x in (session.get(WantedItem, i) for i in ln.get("wanted_ids") or [])
                if x is not None and x.business_id == business.id]
        for x in reqs:
            if x.status == "open":
                wanted.set_status(session, business, x, "ordered", at)
        if not reqs:
            w = wanted.add(session, business, ln["name"], ln.get("qty") or "", note=_clean(ol.title, 200) or "",
                           actor=actor, at=at, status="ordered")
            ln["made"] = [w.id]
        lines.append(ln)
    ol.lines, ol.status, ol.ordered_at, ol.updated_at = lines, "ordered", at, at
    session.flush()
    return ol


def unmark(session: Session, business: Business, ol: OrderList, at: datetime | None = None) -> OrderList:
    """Not ordered yet: requests still on order go back to open; the entries this list made are dropped.
    Anything that already arrived stays arrived."""
    _mine(business, ol)
    if ol.status != "ordered":
        return ol
    at = at or utcnow()
    lines = []
    for ln in ol.lines or []:
        ln = dict(ln)
        for wid in ln.get("wanted_ids") or []:
            x = session.get(WantedItem, wid)
            if x is not None and x.business_id == business.id and x.status == "ordered":
                wanted.set_status(session, business, x, "open", at)
        for wid in ln.get("made") or []:
            x = session.get(WantedItem, wid)
            if x is not None and x.business_id == business.id and x.status == "ordered":
                wanted.set_status(session, business, x, "dropped", at)
        ln["made"] = []
        lines.append(ln)
    ol.lines, ol.status, ol.ordered_at, ol.updated_at = lines, "draft", None, at
    session.flush()
    return ol


def delete(session: Session, business: Business, ol: OrderList, at: datetime | None = None) -> None:
    _mine(business, ol)
    unmark(session, business, ol, at)
    session.delete(ol)
    session.flush()


def arrived(session: Session, ol: OrderList) -> set[int]:
    """Line numbers whose goods have all arrived (a purchase bill marked them)."""
    out = set()
    for i, ln in enumerate(ol.lines or []):
        ids = (ln.get("wanted_ids") or []) + (ln.get("made") or [])
        rows = [session.get(WantedItem, x) for x in ids]
        if rows and all(r is not None and r.status in ("arrived", "done") for r in rows):
            out.add(i)
    return out


def line_text(ln: dict) -> str:
    q = " ".join(x for x in (ln.get("qty"), ln.get("unit")) if x)
    return ln["name"] + (f" - {q}" if q else "")


def share_text(session: Session, business: Business, ol: OrderList, title: str, general: str) -> str:
    sup = supplier_name(session, ol)
    head = [f"{title} - {business.name}" if business.name else title]
    if ol.title:
        head.append(ol.title)
    head.append(sup or general)
    rows = [f"{i}. {line_text(ln)}" for i, ln in enumerate(ol.lines or [], 1)]
    tail = [ol.note] if ol.note else []
    return "\n".join(head + [""] + rows + ([""] + tail if tail else []))


def pdf(session: Session, business: Business, ol: OrderList, words: dict[str, str]) -> bytes:
    """A4 purchase-order style list: the shop's heading (bill design), To: supplier, numbered lines, qty, unit.
    words = labels in the shop's language: title, to, general, item, qty, unit, date, note, made."""
    from types import SimpleNamespace

    from app.dates import to_ist
    from app.engines import bill_design
    from app.engines.bills import _head, _ScaledPDF

    d = bill_design.of(business)
    p = _ScaledPDF(format="A4")
    p.set_auto_page_break(True, 15)
    p.add_page()
    units = 180
    _head(p, business, SimpleNamespace(invoice_no=None), d, units, gst_doc=False)
    p.ln(3)
    p.set_font("Helvetica", "B", 13)
    p.cell(units, 8, words["title"].upper(), align="C", new_x="LMARGIN", new_y="NEXT")
    p.set_font("Helvetica", "", 10)
    s = supplier_of(session, ol)
    p.cell(units, 6, f"{words['to']}: {(s.name if s else ol.supplier_name) or words['general']}",
           new_x="LMARGIN", new_y="NEXT")
    if s and s.gstin:
        p.cell(units, 6, f"GSTIN: {s.gstin}", new_x="LMARGIN", new_y="NEXT")
    ph = phone_of(session, ol)
    if ph:
        p.cell(units, 6, f"Ph: {ph[-10:]}", new_x="LMARGIN", new_y="NEXT")
    day = to_ist(ol.ordered_at or ol.created_at)
    p.cell(units, 6, f"{words['date']}: {day:%d %b %Y}" + (f" · {ol.title}" if ol.title else ""),
           new_x="LMARGIN", new_y="NEXT")
    p.ln(3)
    cols = (("#", 12, "L"), (words["item"], 118, "L"), (words["qty"], 25, "R"), (words["unit"], 25, "L"))
    p.set_font("Helvetica", "B", 10)
    for h, w, a in cols:
        p.cell(w, 8, h, border="B", align=a)
    p.ln()
    p.set_font("Helvetica", "", 10)
    for i, ln in enumerate(ol.lines or [], 1):
        p.cell(12, 7, str(i))
        p.cell(118, 7, ln["name"][:70])
        p.cell(25, 7, ln.get("qty") or "", align="R")
        p.cell(25, 7, "  " + (ln.get("unit") or ""), new_x="LMARGIN", new_y="NEXT")
    p.cell(units, 1, "", border="T", new_x="LMARGIN", new_y="NEXT")
    if ol.note:
        p.ln(3)
        p.multi_cell(units, 6, f"{words['note']}: {ol.note}", new_x="LMARGIN", new_y="NEXT")
    p.ln(4)
    p.set_text_color(130)
    p.set_font("Helvetica", "", 8)
    p.cell(units, 5, words["made"], new_x="LMARGIN", new_y="NEXT")
    return bytes(p.output())

