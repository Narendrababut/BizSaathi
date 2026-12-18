"""Sales bills after the sale: cancel a bill made by mistake, or a credit note for goods returned.

- cancel_bill(): the whole bill is void (goods not supplied / wrong bill). The sales voucher is reversed, the bill's
  credit-book row gets its reversal row, and Bill.cancelled_at is set. The number is never reused (GST rule).
  A bill with credit notes can't be cancelled: return the rest instead.
- credit_note(): some or all goods come back. Lines are taken from the bill (qty per line, never more than was billed
  minus earlier returns), at the bill's own rate, discount share and GST rate; totals by gst.compute (same state
  split as the bill). Number CN/26-27/0001 per FY. Books: credit_note voucher = Dr Sales + Dr Output GST (+/- Round
  Off), Cr customer (or Cr Cash when the money is refunded). Credit book: a `return` row lowers what the customer owes
  (no row when refunded). AI never computes any of this.
"""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import bills, books, credit, gst, stock
from app.models import Account, Bill, Business, Contact, CreditNote, LedgerEntry, utcnow


class ReturnError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def label(bill: Bill) -> str:
    return bill.invoice_no or f"Bill #{bill.number}"


def notes_of(session: Session, bill: Bill) -> list[CreditNote]:
    return list(session.scalars(select(CreditNote).where(CreditNote.business_id == bill.business_id,
                                                         CreditNote.bill_id == bill.id).order_by(CreditNote.id)))


def returned_qty(session: Session, bill: Bill) -> list[Decimal]:
    """Quantity already returned per bill line."""
    out = [Decimal(0)] * len(bill.items)
    for cn in notes_of(session, bill):
        for ln in cn.lines:
            out[ln["line"]] += Decimal(ln["qty"])
    return out


def _get(session: Session, business: Business, bill: Bill) -> Bill:
    if bill.business_id != business.id:
        raise ReturnError("not_found")
    if bill.cancelled_at is not None:
        raise ReturnError("already_cancelled")
    return bill


def _not_closed(business: Business, bill: Bill) -> None:
    """A bill of a closed year can't be changed or deleted (engines/yearend.py); a return is dated today, so it can."""
    if books.year_closed(business, to_ist(bill.created_at).date()):
        raise ReturnError("year_closed")


def cancel_bill(session: Session, business: Business, bill: Bill, actor: str = "owner",
                at: datetime | None = None, reason: str = "") -> Bill:
    at = at or utcnow()
    _get(session, business, bill)
    _not_closed(business, bill)
    if notes_of(session, bill):
        raise ReturnError("has_returns")
    _undo_effects(session, business, bill, actor, at, f"{label(bill)} cancelled" + (f": {reason}" if reason else ""))
    bill.cancelled_at, bill.cancel_reason = at, (reason or "").strip()[:200] or None
    session.flush()
    return bill


def _undo_effects(session: Session, business: Business, bill: Bill, actor: str, at: datetime, text: str) -> None:
    """Take back what the bill did: its sales voucher is reversed, its credit-book row gets a reversal row and its
    stock moves get their opposites, all dated the bill's own day (so the bill's month, its GST return month and
    the stock history show neither the bill nor its reversal). Payments taken for it are separate rows and stay."""
    day = to_ist(bill.created_at).date()
    v = books.bill_voucher(session, bill.id)
    if v is not None and v.business_id == business.id:
        books.cancel(session, business, v, actor, at, text[:150], on=v.on)
    reversed_ids = select(LedgerEntry.reverses_id).where(LedgerEntry.business_id == business.id,
                                                         LedgerEntry.reverses_id.is_not(None))
    for entry in session.scalars(select(LedgerEntry).where(
            LedgerEntry.business_id == business.id, LedgerEntry.bill_id == bill.id, LedgerEntry.kind == "credit",
            LedgerEntry.id.not_in(reversed_ids))).all():
        session.add(LedgerEntry(business_id=business.id, contact_id=entry.contact_id, kind="reversal",
                                amount_paise=-entry.amount_paise, note=text[:200], reverses_id=entry.id,
                                created_at=max(entry.created_at, bill.created_at)))
    stock.reverse(session, business, at, bill_id=bill.id, on=day)
    session.flush()


def edit_bill(session: Session, business: Business, bill: Bill, lines: list[gst.LineIn], bill_discount: int = 0,
              buyer: dict | None = None, actor: str = "owner", at: datetime | None = None,
              new_at: datetime | None = None) -> Bill:
    """A saved sales bill corrected (a line removed, a quantity or rate changed): it keeps its number and date.
    What the old lines did is taken back (_undo_effects, dated the bill's own day so that month's sales and GST
    stay right), then the new lines are posted the way bills.create_invoice posts them. A bill paid in full stays
    paid in full (the new total); on a credit bill, what the customer owes follows the new total, and money already
    taken for it stays as paid. A bill with credit notes can't be edited (the notes point at its lines).
    new_at = the bill moved to another date (a missed bill typed with today's date): the old effects are taken back
    on the old day and posted again on the new one, so sales, GST month, books and stock history follow the date.
    A numbered (GST) bill stays in its financial year: its number belongs to that year's series."""
    at = at or utcnow()
    _get(session, business, bill)
    _not_closed(business, bill)
    if new_at is not None and books.year_closed(business, to_ist(new_at).date()):
        raise ReturnError("year_closed")
    if notes_of(session, bill):
        raise ReturnError("has_returns")
    if not lines:
        raise ReturnError("no_lines")
    contact = session.get(Contact, bill.contact_id)
    if new_at is not None and bill.fy and gst.fy_of(to_ist(new_at).date()) != bill.fy:
        raise ReturnError("other_fy")
    _undo_effects(session, business, bill, actor, at, f"{label(bill)} edited")
    if new_at is not None and to_ist(new_at).date() != to_ist(bill.created_at).date():
        bill.created_at = new_at
    day = bill.created_at
    buyer = {k: v for k, v in (buyer or {}).items() if v} | {"name": contact.name}
    numbered = bill.invoice_no is not None
    pos = bills.place_of_supply(business, buyer) if numbered else None
    t = gst.compute(lines, bill_discount, intra=(pos is None or pos == business.state_code),
                    taxed=_taxed(bill), round_rupee=True if numbered else None)
    bill.items, bill.total_paise, bill.discount_paise, bill.taxable_paise = t.lines, t.total, t.discount, t.taxable
    bill.cgst_paise, bill.sgst_paise, bill.igst_paise, bill.round_off_paise = t.cgst, t.sgst, t.igst, t.round_off
    bill.buyer = buyer
    if numbered:
        bill.place_of_supply = pos
    session.flush()
    books.on_bill(session, business, contact, bill, day, actor)
    stock.on_bill(session, business, bill)
    if not bill.paid and bill.total_paise > 0:
        note = f"Invoice {bill.invoice_no}" if bill.invoice_no else f"Bill #{bill.number}"
        credit.add_entry(session, business, contact, "credit", bill.total_paise, note, bill_id=bill.id, at=day)
    session.flush()
    return bill


def _taxed(bill: Bill) -> bool:
    return bill.doc_kind == "tax_invoice" or (bill.invoice_no is not None and bill.doc_kind is None)


def parse_qty(raw: str) -> Decimal | None:
    s = (raw or "").strip()
    if not s:
        return Decimal(0)
    try:
        q = Decimal(s)
    except InvalidOperation:
        return None
    return q if q >= 0 and q == q.quantize(Decimal("0.001")) else None


def credit_note(session: Session, business: Business, bill: Bill, qtys: list[Decimal], refund: bool = False,
                actor: str = "owner", at: datetime | None = None, reason: str = "") -> CreditNote:
    """qtys: quantity coming back for each line of the bill (0 = none)."""
    at = at or utcnow()
    _get(session, business, bill)
    if len(qtys) != len(bill.items) or not any(q > 0 for q in qtys):
        raise ReturnError("no_lines")
    done = returned_qty(session, bill)
    done_disc = [0] * len(bill.items)
    for cn in notes_of(session, bill):
        for ln in cn.lines:
            done_disc[ln["line"]] += ln.get("discount_paise", 0)
    lines: list[gst.LineIn] = []
    index: list[int] = []
    for i, (it, q) in enumerate(zip(bill.items, qtys, strict=True)):
        if q <= 0:
            continue
        billed = Decimal(str(it["qty"]))
        if q > billed - done[i]:
            raise ReturnError("too_many")
        disc = it.get("discount_paise", 0)
        if q == billed - done[i]:  # the last of this line: whatever discount is left, so a full return is exact
            share = disc - done_disc[i]
        else:
            share = int((Decimal(disc) * q / billed).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if disc else 0
        lines.append(gst.LineIn(it["name"], gst.qty_text(q), it["price_paise"], it.get("hsn") or "",
                                it.get("unit") or "", it.get("gst_bp", 0) if _taxed(bill) else 0, ("amt", share),
                                per=str(it.get("per") or "")))  # sold per kg: the stock comes back per kg too
        index.append(i)
    if refund and not bill.paid and credit.balance(session, session.get(Contact, bill.contact_id)) > 0:
        raise ReturnError("refund_unpaid")  # the customer still owes: lower the dues instead
    # rounded to the rupee like its bill (older simple bills kept exact paise: their credit notes do too)
    whole = bill.invoice_no is not None or bool(bill.round_off_paise) or bill.total_paise % 100 == 0
    t = gst.compute(lines, intra=bill.igst_paise == 0, taxed=_taxed(bill), round_rupee=whole)
    fy = gst.fy_of(to_ist(at).date())
    seq = (session.scalar(select(func.max(CreditNote.seq)).where(CreditNote.business_id == business.id,
                                                                CreditNote.fy == fy)) or 0) + 1
    for ln, i in zip(t.lines, index, strict=True):
        ln["line"] = i
    contact = session.get(Contact, bill.contact_id)
    cn = CreditNote(business_id=business.id, bill_id=bill.id, contact_id=contact.id, fy=fy, seq=seq,
                    number=gst.invoice_no("CN", fy, seq), lines=t.lines, taxable_paise=t.taxable,
                    cgst_paise=t.cgst, sgst_paise=t.sgst, igst_paise=t.igst, round_off_paise=t.round_off,
                    total_paise=t.total, refund=refund, reason=(reason or "").strip()[:200] or None,
                    actor=actor[:40], created_at=at)
    session.add(cn)
    session.flush()
    if books.is_on(business) and t.total > 0:
        credit_to: Account = (books.system(session, business, "cash") if refund
                              else books.party(session, business, contact))
        vl: list[tuple[Account | int, int]] = [(books.system(session, business, "sales"), t.taxable)]
        for key, amount in (("cgst_out", t.cgst), ("sgst_out", t.sgst), ("igst_out", t.igst)):
            vl.append((books.system(session, business, key), amount))
        vl.append((books.system(session, business, "round_off"), t.round_off))
        vl.append((credit_to, -t.total))
        v = books.post(session, business, "credit_note", [(a, x) for a, x in vl if x], at,
                       f"Credit note {cn.number} against {label(bill)}", actor, contact=contact, bill=bill)
        cn.voucher_id = v.id
    stock.on_credit_note(session, business, cn)
    if not refund and t.total > 0:
        credit.add_entry(session, business, contact, "return", t.total, f"Credit note {cn.number} ({label(bill)})",
                         bill_id=bill.id, at=at, actor=actor)
    session.flush()
    return cn
