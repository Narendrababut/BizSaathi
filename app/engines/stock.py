"""Stock: quantities on hand per item, moved only by documents (CLAUDE.md design rule), valued at weighted average.

- A bill / credit note / purchase line moves stock only when its name matches an active Item (case ignored);
  other lines (services, one-off goods) don't.
- Opening stock = Item.opening_stock, valued at Item.purchase_paise.
- Weighted average cost = (opening value + cost of everything bought) / (opening qty + qty bought); purchase
  cost = the line's taxable value, plus its GST when no input credit was taken.
- On hand = opening + all moves. Closing stock value = on hand x average cost (used by the P&L / balance sheet).
- Cancelling a document adds the opposite moves (append-only).
- Price batches (StockBatch): every purchase line goes into the item's batch at that final purchase rate per piece
  (a new rate = a new batch), so the same item bought at two prices is two lines of stock with their own qty and
  sale price. A sale takes the batch the bill line names (batch_id, picked on the bill), else the oldest stock
  first: opening / pre-batch stock, then batches by date. Qty left per batch = sum of its moves.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import gst, units
from app.models import Bill, Business, Item, PurchaseBill, StockBatch, StockMove, utcnow

BUY = ("purchase", "purchase_return")


def _ex_gst(paise: int, gst_bp: int) -> int:
    return int((Decimal(paise) * 10000 / (10000 + gst_bp)).quantize(Decimal(1), ROUND_HALF_UP)) if gst_bp else paise


def dec(raw) -> Decimal:
    try:
        return Decimal(str(raw or "0").strip() or "0")
    except InvalidOperation:
        return Decimal(0)


def _items(session: Session, business: Business, names=None, active: bool = True) -> dict[str, Item]:
    """Active (or, active=False, all) items by lower-case name. With `names`, only the items so named are loaded: a
    bill touches a few items, and loading all 10,000 rows of a big shop as objects made every Save take seconds."""
    q = select(Item).where(Item.business_id == business.id)
    if active:
        q = q.where(Item.active.is_(True))
    if names is None:
        return {i.name.lower(): i for i in session.scalars(q)}
    want = {" ".join(str(n or "").split()).lower() for n in names} - {""}
    if not want:
        return {}
    ids = [i for i, n in session.execute(q.with_only_columns(Item.id, Item.name))  # plain rows: cheap for 10k items
           if n.lower() in want]
    if not ids:
        return {}
    return {i.name.lower(): i for i in session.scalars(q.where(Item.id.in_(ids)).order_by(Item.id))}


OLD_STOCK = "0"  # bill line batch_id for opening stock / stock from before batches


def _per_piece(value: int, qty: Decimal) -> int:
    return int((Decimal(value) / qty).quantize(Decimal(1), ROUND_HALF_UP))


def _batch_for(session: Session, business: Business, item: Item, cost: int, incl: bool, on: date,
               at: datetime) -> StockBatch:
    """The item's batch at this purchase rate per piece; a new one for a new rate."""
    b = session.scalar(select(StockBatch).where(StockBatch.business_id == business.id, StockBatch.item_id == item.id,
                                                StockBatch.cost_paise == cost, StockBatch.cost_incl_gst == incl))
    if b is None:
        b = StockBatch(business_id=business.id, item_id=item.id, cost_paise=cost, cost_incl_gst=incl, first_on=on,
                       created_at=at)
        session.add(b)
        session.flush()
    elif on < b.first_on:
        b.first_on = on
    return b


def left_by_batch(session: Session, business: Business, item: Item) -> dict[int | None, Decimal]:
    """Qty on hand per batch of the item; key None = opening stock and stock moved before batches existed."""
    out: dict[int | None, Decimal] = {None: dec(item.opening_stock)}
    for b_id, qty in session.execute(select(StockMove.batch_id, StockMove.qty).where(
            StockMove.business_id == business.id, StockMove.item_id == item.id)):
        out[b_id] = out.get(b_id, Decimal(0)) + dec(qty)
    return out


def _oldest_first(session: Session, business: Business, item: Item) -> list[StockBatch]:
    return list(session.scalars(select(StockBatch).where(StockBatch.business_id == business.id,
                                                         StockBatch.item_id == item.id)
                                .order_by(StockBatch.first_on, StockBatch.id)))


def _take(session: Session, business: Business, item: Item, qty: Decimal, chosen) -> list[tuple[int | None, Decimal]]:
    """Where a sale of qty comes from: the batch picked on the bill, else oldest stock first. More than is on hand:
    the rest from the newest batch (stock goes below zero there, as it would without batches)."""
    batches = _oldest_first(session, business, item)
    ids = {b.id for b in batches}
    if str(chosen) == OLD_STOCK:
        return [(None, qty)]
    if str(chosen or "").isdigit() and int(chosen) in ids:
        return [(int(chosen), qty)]
    left = left_by_batch(session, business, item)
    out: list[tuple[int | None, Decimal]] = []
    rest = qty
    for b_id in [None] + [b.id for b in batches]:
        have = left.get(b_id, Decimal(0))
        if rest <= 0 or have <= 0:
            continue
        part = min(have, rest)
        out.append((b_id, part))
        rest -= part
    if rest > 0:
        last = batches[-1].id if batches else None
        if out and out[-1][0] == last:
            out[-1] = (last, out[-1][1] + rest)
        else:
            out.append((last, rest))
    return out


def _returned_to(session: Session, business: Business, item: Item, bill_id: int | None) -> int | None:
    """A customer return goes back into the batch the bill sold it from (the last one, if several)."""
    if bill_id is None:
        return None
    return session.scalar(select(StockMove.batch_id).where(
        StockMove.business_id == business.id, StockMove.bill_id == bill_id, StockMove.item_id == item.id,
        StockMove.kind == "sale", StockMove.cancels_id.is_(None)).order_by(StockMove.id.desc()).limit(1))


def _supplier_return_from(session: Session, business: Business, item: Item, cost: int, incl: bool) -> int | None:
    """Goods sent back to the supplier leave the batch bought at the same rate, else the newest batch with stock."""
    b = session.scalar(select(StockBatch.id).where(StockBatch.business_id == business.id,
                                                   StockBatch.item_id == item.id, StockBatch.cost_paise == cost,
                                                   StockBatch.cost_incl_gst == incl))
    if b is not None:
        return b
    left = left_by_batch(session, business, item)
    for batch in reversed(_oldest_first(session, business, item)):
        if left.get(batch.id, Decimal(0)) > 0:
            return batch.id
    return None


def _move(session: Session, business: Business, lines: list[dict], kind: str, sign: int, on: date, at: datetime,
          cost_with_tax: bool = False, from_bill: int | None = None, **ref) -> None:
    items = _items(session, business, [ln.get("name") for ln in lines])
    for ln in lines:
        item = items.get(str(ln.get("name", "")).lower())
        qty = dec(ln.get("qty"))
        if item is None or qty <= 0:
            continue
        if ln.get("per") and kind not in BUY:  # sold in the second unit (10 kg of a 40 kg cylinder = 0.25)
            qty = units.to_base(qty, ln["per"])
        value = 0
        if kind in BUY:
            value = ln.get("taxable_paise", 0)
            if cost_with_tax:
                value += ln.get("cgst_paise", 0) + ln.get("sgst_paise", 0) + ln.get("igst_paise", 0)
        incl = cost_with_tax and bool(ln.get("gst_bp"))
        parts: list[tuple[int | None, Decimal]] = [(None, qty)]
        if kind == "purchase" and value > 0:
            parts = [(_batch_for(session, business, item, _per_piece(value, qty), incl, on, at).id, qty)]
        elif kind == "purchase_return" and value > 0:
            parts = [(_supplier_return_from(session, business, item, _per_piece(value, qty), incl), qty)]
        elif kind == "sale":
            parts = _take(session, business, item, qty, ln.get("batch_id"))
        elif kind == "sale_return":
            parts = [(_returned_to(session, business, item, from_bill), qty)]
        for batch_id, part in parts:
            share = value if len(parts) == 1 else 0  # only buys carry a value, and they never split
            session.add(StockMove(business_id=business.id, item_id=item.id, kind=kind, qty=gst.qty_text(sign * part),
                                  value_paise=sign * share, on=on, created_at=at, batch_id=batch_id, **ref))
        if kind == "purchase" and value > 0:  # the item's cost price = this bill's final purchase rate per piece
            item.cost_paise = _per_piece(value, qty)
            item.cost_incl_gst = incl
    session.flush()


def on_bill(session: Session, business: Business, bill: Bill) -> None:
    at = bill.created_at or utcnow()
    _move(session, business, bill.items, "sale", -1, to_ist(at).date(), at, bill_id=bill.id)


def on_credit_note(session: Session, business: Business, cn) -> None:
    _move(session, business, cn.lines, "sale_return", 1, to_ist(cn.created_at).date(), cn.created_at,
          from_bill=cn.bill_id, credit_note_id=cn.id)


def on_purchase(session: Session, business: Business, pb) -> None:
    kind, sign = ("purchase", 1) if pb.kind == "purchase" else ("purchase_return", -1)
    _move(session, business, pb.lines, kind, sign, pb.doc_date, pb.created_at, cost_with_tax=not pb.itc,
          purchase_id=pb.id)


def reverse(session: Session, business: Business, at: datetime | None = None, *, bill_id: int | None = None,
            purchase_id: int | None = None, count_id: int | None = None, on: date | None = None) -> None:
    """The document was cancelled: every move it made gets its opposite (dated `on`, else the day of `at`)."""
    at = at or utcnow()
    on = on or to_ist(at).date()
    q = select(StockMove).where(StockMove.business_id == business.id, StockMove.cancels_id.is_(None))
    if bill_id is not None:
        q = q.where(StockMove.bill_id == bill_id)
    elif count_id is not None:
        q = q.where(StockMove.count_id == count_id)
    else:
        q = q.where(StockMove.purchase_id == purchase_id)
    done = set(session.scalars(select(StockMove.cancels_id).where(StockMove.business_id == business.id,
                                                                  StockMove.cancels_id.is_not(None))))
    for m in session.scalars(q).all():
        if m.id in done:
            continue
        session.add(StockMove(business_id=business.id, item_id=m.item_id, kind=m.kind, qty=gst.qty_text(-dec(m.qty)),
                              value_paise=-m.value_paise, bill_id=m.bill_id, purchase_id=m.purchase_id,
                              count_id=m.count_id, batch_id=m.batch_id, cancels_id=m.id, on=on, created_at=at))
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


def summary(session: Session, business: Business, upto: date | None = None,
            item_ids: list[int] | None = None) -> list[Row]:
    """Every item's stock (or only item_ids': a few items without reading every move of a 10,000-item shop)."""
    if item_ids is not None:
        out: list[Row] = []
        ids = sorted(set(item_ids))
        for k in range(0, len(ids), 500):  # IN lists of a sensible size
            out += _summary(session, business, upto, ids[k:k + 500])
        return sorted(out, key=lambda r: r.item.name)
    return _summary(session, business, upto, None)


def low_rows(session: Session, business: Business) -> list[Row]:
    """Items at or below their reorder level. Only items with a level are worked out (Home, wanted list)."""
    ids = list(session.scalars(select(Item.id).where(Item.business_id == business.id, Item.reorder_level.is_not(None),
                                                     Item.reorder_level != "")))
    return [r for r in summary(session, business, item_ids=ids) if r.low] if ids else []


def _summary(session: Session, business: Business, upto: date | None, ids: list[int] | None) -> list[Row]:
    moves: dict[int, list] = {}
    # Only the three columns the sums need, as plain rows: building a StockMove object per move was most of the
    # Stock page's time on a 10,000-item shop (load test 2026-12-18).
    q = select(StockMove.item_id, StockMove.kind, StockMove.qty, StockMove.value_paise).where(
        StockMove.business_id == business.id)
    if upto is not None:
        q = q.where(StockMove.on <= upto)
    if ids is not None:
        q = q.where(StockMove.item_id.in_(ids))
    for m in session.execute(q):
        moves.setdefault(m.item_id, []).append(m)
    out = []
    iq = select(Item).where(Item.business_id == business.id)
    if ids is not None:
        iq = iq.where(Item.id.in_(ids))
    for item in session.scalars(iq.order_by(Item.name)):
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
    known = {n.lower() for n in session.scalars(select(Item.name).where(Item.business_id == business.id))}
    added, made = [], []
    for ln in lines:
        name = " ".join(ln.name.split())[:80]
        if not name or name.lower() in known or dec(ln.qty) <= 0:
            continue
        known.add(name.lower())
        rate = _ex_gst(ln.price, ln.gst_bp) if ln.incl else ln.price  # the purchase rate is kept before GST
        alt = units.guess(name, ln.unit, ln.hsn)  # "R32 40Kg": sold per kg too, 40 kg in one
        new = Item(business_id=business.id, name=name, hsn=ln.hsn or None, unit=ln.unit or None,
                   alt_unit=alt[0] if alt else None, alt_per=gst.qty_text(alt[1]) if alt else None,
                   gst_bp=ln.gst_bp, purchase_paise=rate, created_at=at or utcnow())
        session.add(new)
        made.append(new)
        added.append(name)
    session.flush()
    from app.engines import barcodes

    for it in made:  # the shop's own barcode, to print on a label (a pack's own code scanned on the line replaces it)
        barcodes.assign(session, it)
    return added


@dataclass
class Effect:
    name: str
    unit: str
    qty: Decimal  # what this document moved (+ in, - out), cancels included
    on_hand: Decimal  # now, after everything


def effect(session: Session, business: Business, lines: list[dict], *, bill_id: int | None = None,
           purchase_id: int | None = None, count_id: int | None = None) -> tuple[list[Effect], list[str]]:
    """What a bill or purchase did to stock: per item the quantity it moved and what is on hand now, and the line
    names that moved nothing because they aren't in the item list (services, or a name typed differently)."""
    q = select(StockMove).where(StockMove.business_id == business.id)
    if bill_id is not None:
        q = q.where(StockMove.bill_id == bill_id)
    elif count_id is not None:
        q = q.where(StockMove.count_id == count_id)
    else:
        q = q.where(StockMove.purchase_id == purchase_id)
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


def on_hand(session: Session, business: Business, items: list[Item]) -> dict[int, Decimal]:
    """Item id -> qty on hand now, for a few items (one query)."""
    out = {it.id: dec(it.opening_stock) for it in items}
    if not out:
        return out
    for item_id, qty in session.execute(select(StockMove.item_id, StockMove.qty).where(
            StockMove.business_id == business.id, StockMove.item_id.in_(list(out)))):
        out[item_id] += dec(qty)
    return out


def item_names(session: Session, business: Business) -> list[str]:
    """Active item names, for the bill and purchase forms (pick a name and stock counts the line)."""
    return list(session.scalars(select(Item.name).where(Item.business_id == business.id, Item.active.is_(True))
                                .order_by(Item.name)))


# ---------------- price batches ----------------

@dataclass
class Lot:
    """One price batch of an item as the forms show it. batch None = opening / older stock."""
    batch: StockBatch | None
    qty: Decimal  # on hand
    cost_paise: int | None
    sell_paise: int | None  # the batch's own sale price, else the item's
    own_price: bool  # the batch has its own sale price

    @property
    def key(self) -> str:
        return str(self.batch.id) if self.batch is not None else OLD_STOCK


def lots(session: Session, business: Business, item: Item, in_stock: bool = False) -> list[Lot]:
    """The item's stock per purchase price, oldest first (the order a sale takes them in)."""
    left = left_by_batch(session, business, item)
    out = []
    if left.get(None, Decimal(0)) > 0:
        out.append(Lot(None, left[None], item.purchase_paise, item.price_paise, False))
    for b in _oldest_first(session, business, item):
        qty = left.get(b.id, Decimal(0))
        if in_stock and qty <= 0:
            continue
        out.append(Lot(b, qty, b.cost_paise, b.sell_paise or item.price_paise, b.sell_paise is not None))
    return out


def lots_for_sale(session: Session, business: Business, items: list[Item]) -> dict[int, list[Lot]]:
    """For the sales bill: items whose stock on hand is at more than one purchase price -> their lots in stock."""
    out = {}
    has = set(session.scalars(select(StockBatch.item_id).where(StockBatch.business_id == business.id)))
    for it in items:
        if it.id not in has:
            continue
        ls = lots(session, business, it, in_stock=True)
        if len(ls) > 1:
            out[it.id] = ls
    return out


def get_batch(session: Session, business: Business, batch_id: int) -> StockBatch | None:
    b = session.get(StockBatch, batch_id)
    return b if b is not None and b.business_id == business.id else None


def set_batch_prices(session: Session, business: Business, purchase_id: int, sells: dict[str, int],
                     alts: dict[str, int] | None = None) -> int:
    """The sale prices typed on a purchase bill's lines (item name lowercased -> price, stored like
    Item.price_paise) onto the batches that purchase filled. -> batches changed."""
    n = 0
    for m in session.scalars(select(StockMove).where(StockMove.business_id == business.id,
                                                     StockMove.purchase_id == purchase_id,
                                                     StockMove.kind == "purchase", StockMove.batch_id.is_not(None),
                                                     StockMove.cancels_id.is_(None))):
        item = session.get(Item, m.item_id)
        b = get_batch(session, business, m.batch_id)
        price = sells.get(item.name.lower()) if item is not None else None
        alt = (alts or {}).get(item.name.lower()) if item is not None else None
        if b is not None and price and b.sell_paise != price:
            b.sell_paise = price
            n += 1
        if b is not None and alt and b.sell_alt_paise != alt:  # its sale price per kg (second unit)
            b.sell_alt_paise = alt
            n += 1
    session.flush()
    return n


def batch_items(session: Session, business: Business, purchase_id: int) -> list[int]:
    """Items a purchase moved (for picture lookups)."""
    return sorted(set(session.scalars(select(StockMove.item_id).where(StockMove.business_id == business.id,
                                                                      StockMove.purchase_id == purchase_id))))
