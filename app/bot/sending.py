"""Rules for sending to customers, shared by the WhatsApp bot and the web app, so both enforce the same limits.
Money amounts in messages always come from plain code (format_inr), never from AI."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.billing import plans
from app.bot.actions import in_quiet_hours
from app.bot.outbox import Outbox, SendFailed
from app.models import Bill, Business, Contact, LedgerEntry
from app.money import format_inr


def broadcast_recipients(session: Session, b: Business) -> list[Contact]:
    """Customers who agreed to messages, most recently active first."""
    contacts = [c for c in session.scalars(select(Contact).where(
        Contact.business_id == b.id, Contact.wa_id.is_not(None), Contact.opted_in_at.is_not(None),
        Contact.opted_out_at.is_(None))).all() if c.can_message]
    last = dict(session.execute(select(LedgerEntry.contact_id, func.max(LedgerEntry.id)).where(
        LedgerEntry.business_id == b.id).group_by(LedgerEntry.contact_id)).all())
    return sorted(contacts, key=lambda c: (last.get(c.id, 0), c.id), reverse=True)


@dataclass
class Allowance:
    reason: str | None  # None = ok; else a strings.py key (broadcast_quiet, broadcast_limit, ...)
    recipients: list[Contact]
    count: int  # how many we may send now
    left: int  # broadcast units left this month
    limit: int


def broadcast_allowance(session: Session, b: Business, now: datetime, only: set[int] | None = None) -> Allowance:
    """only: limit to these contact ids (e.g. win-back: customers who stopped coming)."""
    used, limit = plans.usage(session, b, "broadcast", now)
    left = max(limit - used, 0)
    if in_quiet_hours(now):
        return Allowance("broadcast_quiet", [], 0, left, limit)
    if b.paused:
        return Allowance("account_paused", [], 0, left, limit)
    if plans.access(b, now) == "read_only":
        return Allowance("plan_expired", [], 0, left, limit)
    if limit == 0:
        return Allowance("broadcast_not_in_plan", [], 0, left, limit)
    if left == 0:
        return Allowance("broadcast_limit", [], 0, left, limit)
    recipients = broadcast_recipients(session, b)
    if only is not None:
        recipients = [c for c in recipients if c.id in only]
    if not recipients:
        return Allowance("broadcast_no_customers", [], 0, left, limit)
    return Allowance(None, recipients, min(len(recipients), left), left, limit)


def broadcast(session: Session, ob: Outbox, b: Business, now: datetime, template: str,
              params_for, image: tuple[bytes, str] | None = None, only: set[int] | None = None) -> int:
    """Send a marketing template to opted-in customers, one broadcast unit each. params_for(contact) -> params.
    Returns how many were sent. Caller has already shown the count and cost and got the owner's yes."""
    a = broadcast_allowance(session, b, now, only)
    if a.reason:
        return 0
    sent = 0
    for c in a.recipients[:a.count]:
        allowed, _ = plans.consume(session, b, "broadcast", now)
        if not allowed:
            break
        try:
            ob.template(c.wa_id, template, params_for(c), b.id, c.language, image=image)
            sent += 1
        except SendFailed:
            continue
    return sent


def send_bill(session: Session, ob: Outbox, b: Business, contact: Contact, bill: Bill, pdf,
              filename: str, now: datetime) -> tuple[str, str | None]:
    """Send a bill PDF to the customer if they agreed to messages. Returns (status, usage notice):
    status 'sent', 'no_consent', or a limit reason key. `pdf` = bytes, or a function that makes them: then the PDF
    (~0.5 s, a few seconds for the first one after a restart) is made only when it really goes out."""
    if not contact.can_message:
        return "no_consent", None
    allowed, notice = plans.consume(session, b, "reminder", now)
    if not allowed:
        return notice or "limit_reached", None
    if callable(pdf):
        pdf = pdf()
    ob.template(contact.wa_id, "bill_document",
                [contact.name, str(bill.number), b.name or "your shop", format_inr(bill.total_paise)],
                b.id, contact.language, document=(pdf, filename))
    return "sent", notice
