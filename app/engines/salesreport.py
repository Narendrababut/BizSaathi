"""Sales reports (read-only), like the leading billing apps' "Sale report / Item-wise profit / Party report":
for a period, sales by item (qty, sales, cost, profit), by customer, by day, and the totals. Bills that are
cancelled are left out; customer returns (credit notes) are taken off in the period they were made.

Profit = sales before GST - cost of the goods sold. The cost of each sale is its stock move's price batch (the final
purchase rate per piece), else the item's cost price; lines whose item has no known cost are counted in sales but
their profit is shown as not known (never guessed)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import IST, to_ist
from app.engines import credit, stock
from app.models import Bill, Business, Contact, CreditNote, Item, StockBatch, StockMove


@dataclass
class ItemRow:
    name: str
    unit: str
    qty: Decimal = Decimal(0)
    sales: int = 0  # with GST, as billed (after discounts)
    taxable: int = 0  # before GST
    cost: int = 0
    cost_known: bool = True

    @property
    def profit(self) -> int | None:
        return self.taxable - self.cost if self.cost_known else None

    @property
    def margin_pct(self) -> float | None:
        p = self.profit
        return round(p * 100 / self.taxable, 1) if p is not None and self.taxable > 0 else None


@dataclass
class PartyRow:
    contact_id: int
    name: str
    bills: int = 0
    sales: int = 0
    due_now: int = 0


@dataclass
class DayRow:
    day: date
    bills: int = 0
    sales: int = 0


@dataclass
class Report:
    start: date
    end: date
    bills: int = 0
    sales: int = 0  # bills with GST
    returns: int = 0  # credit notes with GST
    taxable: int = 0  # net, before GST
    tax: int = 0  # net GST
    cost: int = 0
    unknown_cost: int = 0  # taxable value of lines whose cost isn't known
    items: list[ItemRow] = field(default_factory=list)
    parties: list[PartyRow] = field(default_factory=list)
    days: list[DayRow] = field(default_factory=list)

    @property
    def net(self) -> int:
        return self.sales - self.returns

    @property
    def profit(self) -> int:
        return self.taxable - self.unknown_cost - self.cost

    @property
    def avg_bill(self) -> int:
        return self.sales // self.bills if self.bills else 0


def _span(start: date, end: date) -> tuple[datetime, datetime]:
    return datetime.combine(start, time(0), IST), datetime.combine(end + timedelta(days=1), time(0), IST)


def _taxable(line: dict) -> int:
    t = line.get("taxable_paise")
    return int(t) if t is not None else int(line.get("total_paise", 0))


def build(session: Session, business: Business, start: date, end: date) -> Report:
    lo, hi = _span(start, end)
    rep = Report(start=start, end=end)
    bills = session.scalars(select(Bill).where(Bill.business_id == business.id, Bill.created_at >= lo,
                                               Bill.created_at < hi, Bill.cancelled_at.is_(None))).all()
    notes = session.scalars(select(CreditNote).where(CreditNote.business_id == business.id,
                                                     CreditNote.created_at >= lo, CreditNote.created_at < hi)).all()
    items: dict[tuple[str, str], ItemRow] = {}
    parties: dict[int, PartyRow] = {}
    days: dict[date, DayRow] = {}
    names = {c.id: c.name for c in session.scalars(select(Contact).where(Contact.business_id == business.id))}

    def item_row(line: dict) -> ItemRow:
        name = " ".join(str(line.get("name", "")).split())
        key = (name.lower(), (line.get("unit") or "").lower())
        if key not in items:
            items[key] = ItemRow(name=name, unit=line.get("unit") or "")
        return items[key]

    def party(cid: int) -> PartyRow:
        if cid not in parties:
            parties[cid] = PartyRow(contact_id=cid, name=names.get(cid, ""))
        return parties[cid]

    for b in bills:
        rep.bills += 1
        rep.sales += b.total_paise
        rep.tax += b.cgst_paise + b.sgst_paise + b.igst_paise
        rep.taxable += b.taxable_paise if b.taxable_paise is not None else b.total_paise
        p = party(b.contact_id)
        p.bills += 1
        p.sales += b.total_paise
        d = days.setdefault(to_ist(b.created_at).date(), DayRow(day=to_ist(b.created_at).date()))
        d.bills += 1
        d.sales += b.total_paise
        for line in b.items or []:
            r = item_row(line)
            r.qty += stock.dec(line.get("qty", 0))
            r.sales += int(line.get("total_paise", 0))
            r.taxable += _taxable(line)
    for n in notes:
        rep.returns += n.total_paise
        rep.tax -= n.cgst_paise + n.sgst_paise + n.igst_paise
        rep.taxable -= n.taxable_paise
        party(n.contact_id).sales -= n.total_paise
        d = days.setdefault(to_ist(n.created_at).date(), DayRow(day=to_ist(n.created_at).date()))
        d.sales -= n.total_paise
        for line in n.lines or []:
            r = item_row(line)
            r.qty -= stock.dec(line.get("qty", 0))
            r.sales -= int(line.get("total_paise", 0))
            r.taxable -= _taxable(line)
    _costs(session, business, items, [b.id for b in bills], [n.id for n in notes])
    for r in items.values():
        if r.cost_known:
            rep.cost += r.cost
        else:
            rep.unknown_cost += r.taxable
    contacts = {c.id: c for c in session.scalars(select(Contact).where(Contact.id.in_(list(parties))))} \
        if parties else {}
    for p in parties.values():
        c = contacts.get(p.contact_id)
        p.due_now = credit.balance(session, c) if c is not None and c.name != credit.CASH_SALE else 0
    rep.items = sorted(items.values(), key=lambda r: -r.sales)
    rep.parties = sorted(parties.values(), key=lambda r: -r.sales)
    rep.days = sorted(days.values(), key=lambda r: r.day, reverse=True)
    return rep


def _costs(session: Session, business: Business, items: dict, bill_ids: list[int], note_ids: list[int]) -> None:
    """Cost of goods sold per item row from the stock moves of these bills and credit notes."""
    if not bill_ids and not note_ids:
        return
    conds = []
    if bill_ids:
        conds.append(StockMove.bill_id.in_(bill_ids) & (StockMove.kind == "sale"))
    if note_ids:
        conds.append(StockMove.credit_note_id.in_(note_ids) & (StockMove.kind == "sale_return"))
    from sqlalchemy import or_

    gone = stock.cancelled_ids(session, business)
    moves = [m for m in session.scalars(select(StockMove).where(
        StockMove.business_id == business.id, StockMove.cancels_id.is_(None), or_(*conds))) if m.id not in gone]
    item_of = {it.id: it for it in session.scalars(select(Item).where(
        Item.business_id == business.id, Item.id.in_({m.item_id for m in moves})))} if moves else {}
    batch_of = {b.id: b for b in session.scalars(select(StockBatch).where(
        StockBatch.id.in_({m.batch_id for m in moves if m.batch_id})))} if moves else {}
    cost_by_name: dict[str, int] = defaultdict(int)
    unknown: set[str] = set()
    for m in moves:
        it = item_of.get(m.item_id)
        if it is None:
            continue
        batch = batch_of.get(m.batch_id) if m.batch_id else None
        per = batch.cost_paise if batch is not None else it.cost_paise
        if not per:
            unknown.add(it.name.lower())
            continue
        cost_by_name[it.name.lower()] += int((-stock.dec(m.qty) * per).to_integral_value())
    moved = {item_of[m.item_id].name.lower() for m in moves if m.item_id in item_of}
    rows_of: dict[str, list[ItemRow]] = defaultdict(list)
    for (name, _unit), r in items.items():
        rows_of[name].append(r)
    for name, rows in rows_of.items():
        if name in unknown or name not in moved:
            for r in rows:
                r.cost_known = False
            continue
        total, left = cost_by_name.get(name, 0), cost_by_name.get(name, 0)
        base = sum(max(r.taxable, 0) for r in rows)
        for i, r in enumerate(rows):  # one item sold in two units (per kg and whole): its cost shared by value
            r.cost = left if i == len(rows) - 1 else (total * max(r.taxable, 0) // base if base else 0)
            left -= r.cost
