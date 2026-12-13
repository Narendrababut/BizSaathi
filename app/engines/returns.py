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
from app.engines import books, credit, gst, stock
from app.models import Account, Bill, Business, Contact, CreditNote, LedgerEntry, Voucher, utcnow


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


def cancel_bill(session: Session, business: Business, bill: Bill, actor: str = "owner",
                at: datetime | None = None, reason: str = "") -> Bill:
    at = at or utcnow()
    _get(session, business, bill)
    if notes_of(session, bill):
        raise ReturnError("has_returns")
    v = session.scalar(select(Voucher).where(Voucher.business_id == business.id, Voucher.bill_id == bill.id,
                                             Voucher.vtype == "sales", Voucher.reverses_id.is_(None)))
    if v is not None and not books.is_cancelled(session, v):
        books.cancel(session, business, v, actor, at, f"{label(bill)} cancelled")
    reversed_ids = select(LedgerEntry.reverses_id).where(LedgerEntry.business_id == business.id,
                                                         LedgerEntry.reverses_id.is_not(None))
    entry = session.scalar(select(LedgerEntry).where(
        LedgerEntry.business_id == business.id, LedgerEntry.bill_id == bill.id, LedgerEntry.kind == "credit",
        LedgerEntry.id.not_in(reversed_ids)))
    if entry is not None:
        session.add(LedgerEntry(business_id=business.id, contact_id=entry.contact_id, kind="reversal",
                                amount_paise=-entry.amount_paise, note=f"{label(bill)} cancelled",
                                reverses_id=entry.id, created_at=at))
    bill.cancelled_at, bill.cancel_reason = at, (reason or "").strip()[:200] or None
    stock.reverse(session, business, at, bill_id=bill.id)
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
                                it.get("unit") or "", it.get("gst_bp", 0) if _taxed(bill) else 0, ("amt", share)))
        index.append(i)
    if refund and not bill.paid and credit.balance(session, session.get(Contact, bill.contact_id)) > 0:
        raise ReturnError("refund_unpaid")  # the customer still owes: lower the dues instead
    t = gst.compute(lines, intra=bill.igst_paise == 0, taxed=_taxed(bill), round_rupee=bill.invoice_no is not None)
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
