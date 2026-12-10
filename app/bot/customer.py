"""Messages from a shop's customers: reminder buttons, promises, STOP. No AI reads customer messages."""

from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.outbox import Outbox
from app.dates import IST, fmt_date, ist_today
from app.engines import credit
from app.i18n import tr
from app.models import Business, Contact, PayLink
from app.money import format_inr

STOP_WORDS = ("stop", "unsubscribe", "band karo", "band", "no more", "बंद", "बंद करो", "நிறுத்து", "ఆపు")
RESUME_WORDS = ("start reminders", "resume", "subscribe")


def handle(session: Session, ob: Outbox, inbound, now: datetime, lang_hint: str | None = None) -> None:
    wa_id = inbound.wa_id
    contacts = session.scalars(select(Contact).where(Contact.wa_id == wa_id)).all()
    if lang_hint:  # they wrote in their own script: remember it for their reminders
        for c in contacts:
            c.language = lang_hint
    lang = lang_hint or (contacts[0].language if contacts else "en")

    if inbound.reply_id:
        action, _, arg = inbound.reply_id.partition(":")
        token, _, days = arg.partition(":")
        link = session.scalar(select(PayLink).where(PayLink.token == token))
        contact = link and session.get(Contact, link.contact_id)
        if not link or not contact or contact.wa_id != wa_id:
            ob.text(wa_id, tr("cust_expired", lang))
            return
        lang = contact.language
        business = session.get(Business, link.business_id)
        if action == "paid":
            _claim_paid(session, ob, business, contact, link)
        elif action == "later":
            ob.menu(wa_id, tr("cust_when_pay", lang), tr("cust_choose_day", lang), [
                (f"promise:{token}:{n}", tr(f"day_{n}", lang), "") for n in (1, 3, 7)], business.id)
        elif action == "promise" and days.isdigit():
            _promise(session, ob, business, contact, int(days), now)
        return

    t = inbound.text.lower().strip()
    if t in STOP_WORDS:
        for c in contacts:
            c.opted_out_at = now
        ob.text(wa_id, tr("cust_stopped", lang))
        return
    if t in RESUME_WORDS:
        for c in contacts:
            if c.opted_out_at:
                c.opted_out_at, c.opted_in_at, c.opt_in_source = None, now, "self"
        ob.text(wa_id, tr("cust_resumed", lang))
        return
    names = ", ".join(sorted({session.get(Business, c.business_id).name or "a shop" for c in contacts}))
    ob.text(wa_id, tr("cust_generic", lang, names=names))


def _claim_paid(session, ob: Outbox, business: Business, contact: Contact, link: PayLink) -> None:
    olang = business.language
    if link.status == "open":
        link.status = "claimed"
        body = tr("owner_payment_claim", olang, name=contact.name, amount=format_inr(link.amount_paise))
        if ob.in_window(business.owner_wa_id):
            ob.buttons(business.owner_wa_id, body + tr("owner_claim_q", olang),
                       [(f"confirm:{link.token}", tr("btn_received", olang)),
                        (f"deny:{link.token}", tr("btn_not_received", olang))], business.id)
        else:
            ob.notify_owner(business, body + tr("owner_claim_howto", olang, name=contact.name,
                                                rupees=link.amount_paise // 100))
    ob.text(contact.wa_id, tr("cust_thanks_paid", contact.language, shop=business.name), business.id)


def _promise(session, ob: Outbox, business: Business, contact: Contact, days: int, now: datetime) -> None:
    from app.bot.owner import record_promise  # avoid import cycle

    due = datetime.combine(ist_today(now) + timedelta(days=days), time(10), IST)
    bal = credit.balance(session, contact)
    if bal <= 0:
        ob.text(contact.wa_id, tr("cust_settled", contact.language), business.id)
        return
    record_promise(session, business, contact, due, now)
    ob.text(contact.wa_id, tr("cust_promise_noted", contact.language, date=fmt_date(due)), business.id)
    ob.notify_owner(business, tr("owner_promise_note", business.language, name=contact.name,
                                 amount=format_inr(bal), date=fmt_date(due)))
