"""Actions shared by owner commands and the scheduler."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.billing import plans
from app.bot.outbox import Outbox
from app.dates import QUIET_END, QUIET_START, quiet_adjust, to_ist
from app.engines import credit
from app.engines.schedule import schedule
from app.i18n import tr
from app.models import Business, Contact
from app.money import format_inr
from app.payments.upi import create_paylink


def in_quiet_hours(now: datetime) -> bool:
    h = to_ist(now).hour
    return h >= QUIET_START or h < QUIET_END


def send_payment_reminder(session: Session, ob: Outbox, business: Business, contact: Contact,
                          now: datetime, promise_id: int | None = None, firm: bool = False) -> str:
    """Returns 'sent', 'scheduled' (quiet hours) or a reason key for reason_text().
    firm=True uses the firmer second-reminder template (automatic reminders, broken promises)."""
    if not contact.wa_id:
        return "no_number"
    if contact.opted_out_at:
        return "opted_out"
    if not contact.opted_in_at:
        return "no_consent"
    if not business.upi_vpa:
        return "no_upi"
    bal = credit.balance(session, contact)
    if bal <= 0:
        return "no_dues"
    if in_quiet_hours(now):
        payload = {"contact_id": contact.id, **({"promise_id": promise_id} if promise_id else {}),
                   **({"firm": True} if firm else {})}
        schedule(session, business, "customer_reminder", quiet_adjust(now), payload)
        return "scheduled"
    allowed, notice = plans.consume(session, business, "reminder", now)
    if not allowed:
        return notice or "limit_reached"
    link = create_paylink(session, business, contact, bal)
    ob.template(
        contact.wa_id, "payment_reminder_firm" if firm else "payment_reminder",
        [contact.name, business.name or "your shop", format_inr(bal)],
        business.id, contact.language, url_suffix=link.token,
        quick_replies=[f"paid:{link.token}", f"later:{link.token}"],
    )
    contact.last_reminded_at = now
    usage_notice(session, ob, business, notice, now)
    return "sent"


def usage_notice(session: Session, ob: Outbox, business: Business, notice: str | None, now: datetime) -> None:
    if notice:
        used, limit = plans.usage(session, business, "reminder", now)
        ob.notify_owner(business, tr(notice, business.language, used=used, limit=limit))


def reason_text(reason: str, contact: Contact, lang: str) -> str:
    """reason: a key in strings.py (no_number, opted_out, no_consent, no_upi, no_dues, limit_reached, ...)."""
    return tr(reason, lang, name=contact.name.split()[0] if contact.name else "?")
