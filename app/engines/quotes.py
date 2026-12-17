"""Quotations (estimates): the prices offered to a customer before they buy, shared as a PDF, then turned into a
bill with one tap. A quotation moves nothing: no voucher, no stock, no credit-book row. Its maths is the bill's own
(engines/gst.py), so the bill made from it comes to the same total when the prices are unchanged."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import gst
from app.engines.bills import place_of_supply
from app.models import Bill, Business, Contact, Quote, utcnow

VALID_DAYS = 15  # usual validity printed on the quotation
MAX_VALID_DAYS = 180
STATUSES = ("open", "billed", "lost")


class QuoteError(Exception):
    pass


def create(session: Session, business: Business, contact: Contact, lines: list[gst.LineIn], form: dict,
           at: datetime | None = None, bill_discount: int = 0, buyer: dict | None = None,
           valid_days: int = VALID_DAYS, note: str = "", actor: str = "owner") -> Quote:
    at = at or utcnow()
    if not lines:
        raise QuoteError("qt_err_no_lines")
    if not 1 <= valid_days <= MAX_VALID_DAYS:
        raise QuoteError("qt_err_valid")
    buyer = {k: v for k, v in (buyer or {}).items() if v} | {"name": contact.name}
    taxed = gst.charges_gst(business)
    numbered = gst.numbered_doc(business)
    pos = place_of_supply(business, buyer) if numbered else None
    t = gst.compute(lines, bill_discount, intra=(pos == business.state_code), taxed=taxed,
                    round_rupee=True if numbered else None)
    day = to_ist(at).date()
    fy = gst.fy_of(day)
    seq = (session.scalar(select(func.max(Quote.seq)).where(Quote.business_id == business.id, Quote.fy == fy))
           or 0) + 1
    q = Quote(business_id=business.id, contact_id=contact.id, fy=fy, seq=seq, number=gst.invoice_no("QT", fy, seq),
              items=t.lines, form=form, total_paise=t.total, discount_paise=t.discount, taxable_paise=t.taxable,
              cgst_paise=t.cgst, sgst_paise=t.sgst, igst_paise=t.igst, round_off_paise=t.round_off, buyer=buyer,
              place_of_supply=pos, doc_kind=("tax_invoice" if taxed else "bill_of_supply") if numbered else None,
              valid_until=day + timedelta(days=valid_days), note=(note or "").strip()[:300] or None, actor=actor,
              created_at=at)
    session.add(q)
    session.flush()
    return q


def expired(q: Quote, today: date) -> bool:
    return q.status == "open" and q.valid_until < today


def as_bill(q: Quote) -> Bill:
    """A Bill-shaped object (never added to the session) so the bill PDF code draws the quotation. `quote_no` makes
    the PDF say QUOTATION, print the quotation number and validity, and leave out payment status and the UPI QR."""
    b = Bill(business_id=q.business_id, contact_id=q.contact_id, number=q.seq, items=q.items,
             total_paise=q.total_paise, paid=False, invoice_no=q.number if q.doc_kind else None, fy=q.fy,
             place_of_supply=q.place_of_supply, buyer=q.buyer, discount_paise=q.discount_paise,
             taxable_paise=q.taxable_paise, cgst_paise=q.cgst_paise, sgst_paise=q.sgst_paise,
             igst_paise=q.igst_paise, round_off_paise=q.round_off_paise, doc_kind=q.doc_kind, paid_now_paise=0,
             created_at=q.created_at)
    b.quote_no = q.number
    b.quote_valid = q.valid_until
    b.quote_note = q.note
    return b


def mark_billed(session: Session, business: Business, q: Quote, bill: Bill, at: datetime) -> None:
    if q.business_id != business.id or bill.business_id != business.id:
        raise QuoteError("rp_err_not_found")
    if q.status != "open":
        raise QuoteError("qt_err_closed")
    q.status, q.bill_id, q.closed_at = "billed", bill.id, at


def mark_lost(q: Quote, at: datetime) -> None:
    if q.status != "open":
        raise QuoteError("qt_err_closed")
    q.status, q.closed_at = "lost", at


def reopen(q: Quote) -> None:
    if q.status != "lost":
        raise QuoteError("qt_err_closed")
    q.status, q.closed_at = "open", None


def share_text(business: Business, q: Quote, contact: Contact) -> str:
    """Words for the owner's own WhatsApp (wa.me): BizSaathi sends nothing itself."""
    from app.money import format_inr

    lines = [f"Quotation {q.number} from {business.name or ''}".strip(), f"For: {contact.name}"]
    for it in q.items[:20]:
        lines.append(f"- {it['name']}: {it['qty']} {it.get('unit') or ''} = {format_inr(it['total_paise'])}"
                     .replace("  ", " "))
    if len(q.items) > 20:
        lines.append(f"... and {len(q.items) - 20} more")
    lines.append(f"Total: {format_inr(q.total_paise)}")
    lines.append(f"Valid until {q.valid_until.strftime('%d %b %Y')}")
    return "\n".join(lines)
