"""Messages from a shop's customers: reminder buttons, promises, STOP."""

from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.outbox import Outbox
from app.dates import IST, fmt_date, ist_today
from app.engines import credit
from app.models import Business, Contact, PayLink
from app.money import format_inr

STOP_WORDS = ("stop", "unsubscribe", "band karo", "band", "no more")
RESUME_WORDS = ("start reminders", "resume", "subscribe")


def handle(session: Session, ob: Outbox, inbound, now: datetime) -> None:
    wa_id = inbound.wa_id
    if inbound.reply_id:
        action, _, arg = inbound.reply_id.partition(":")
        token, _, days = arg.partition(":")
        link = session.scalar(select(PayLink).where(PayLink.token == token))
        contact = link and session.get(Contact, link.contact_id)
        if not link or not contact or contact.wa_id != wa_id:
            ob.text(wa_id, "Sorry, this link has expired.")
            return
        business = session.get(Business, link.business_id)
        if action == "paid":
            _claim_paid(session, ob, business, contact, link)
        elif action == "later":
            ob.menu(wa_id, "No problem. When will you pay?", "Choose a day", [
                (f"promise:{token}:1", "Tomorrow", ""), (f"promise:{token}:3", "In 3 days", ""),
                (f"promise:{token}:7", "In a week", "")], business.id)
        elif action == "promise" and days.isdigit():
            _promise(session, ob, business, contact, int(days), now)
        return

    t = inbound.text.lower().strip()
    contacts = session.scalars(select(Contact).where(Contact.wa_id == wa_id)).all()
    if t in STOP_WORDS:
        for c in contacts:
            c.opted_out_at = now
        ob.text(wa_id, "You won't get any more reminders or bills on WhatsApp from these shops. "
                       "Reply *START REMINDERS* if you change your mind.")
        return
    if t in RESUME_WORDS:
        for c in contacts:
            if c.opted_out_at:
                c.opted_out_at, c.opted_in_at, c.opt_in_source = None, now, "self"
        ob.text(wa_id, "Done — you'll get reminders and bills on WhatsApp again.")
        return
    names = ", ".join(sorted({session.get(Business, c.business_id).name or "a shop" for c in contacts}))
    ob.text(wa_id, f"This number sends reminders and bills for {names}. For anything else, please contact "
                   "the shop directly.\n\nReply *STOP* to stop these messages. Own a business? Reply *JOIN* "
                   "to try BizSaathi free.")


def _claim_paid(session, ob, business, contact, link: PayLink) -> None:
    if link.status == "open":
        link.status = "claimed"
        body = (f"💰 *{contact.name}* says they paid {format_inr(link.amount_paise)}. "
                "Please check your UPI app.")
        if ob.in_window(business.owner_wa_id):
            ob.buttons(business.owner_wa_id, body + "\n\nDid you receive it?",
                       [(f"confirm:{link.token}", "Yes, received"), (f"deny:{link.token}", "Not received")],
                       business.id)
        else:
            ob.notify_owner(business, body + f" If you got it, send: {contact.name} paid "
                                             f"{link.amount_paise // 100}")
    ob.text(contact.wa_id, f"Thank you! 🙏 We've told {business.name}. They'll confirm once they see the payment.",
            business.id)


def _promise(session, ob, business, contact, days: int, now: datetime) -> None:
    from app.bot.owner import record_promise  # avoid import cycle

    due = datetime.combine(ist_today(now) + timedelta(days=days), time(10), IST)
    bal = credit.balance(session, contact)
    if bal <= 0:
        ob.text(contact.wa_id, "Your account is already settled. Thank you! 🙏", business.id)
        return
    record_promise(session, business, contact, due, now)
    ob.text(contact.wa_id, f"Thank you, noted for {fmt_date(due)}. 🙏", business.id)
    ob.notify_owner(business, f"📝 {contact.name} promised to pay {format_inr(bal)} by {fmt_date(due)}.")
