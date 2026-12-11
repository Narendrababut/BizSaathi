"""Price list on request: anyone sends "PRICE <shop code>" and gets the shop's saved list as a free reply (they
messaged first, so it's inside their 24 h window and costs nothing). New numbers are asked whether they want
updates: "Yes" is a real opt-in by the customer (source customer_request) and they also become a lead."""

import re
import secrets
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import fmt_date, parse_when
from app.engines import credit, leads
from app.i18n import SUPPORTED, tr
from app.models import Business, Contact, utcnow

PREFIXES = ("plsub", "plno")
_RX = re.compile(r"^\s*(?:price\s*list|pricelist|prices?|rates?|rate\s*list|रेट|விலை|ధర)\s*[:#]?\s*(\d{6})\s*$",
                 re.IGNORECASE)


def ensure_code(session: Session, business: Business) -> str:
    while business.code is None:
        code = f"{secrets.randbelow(900000) + 100000}"
        if session.scalar(select(Business.id).where(Business.code == code)) is None:
            business.code = code
            session.flush()
    return business.code


def wa_link(code: str) -> str:
    number = get_settings().wa_display_number
    return f"https://wa.me/{number}?text={quote('PRICE ' + code)}" if number else ""


def share_text(session: Session, business: Business) -> str:
    code = ensure_code(session, business)
    link = wa_link(code)
    return tr("pl_share", business.language, code=code, link=f"\n{link}" if link else "",
              page=f"{get_settings().public_base_url}/shop/{code}")


def wants_list(inbound) -> bool:
    return inbound.kind == "text" and bool(_RX.match(inbound.text))


def handle_request(session: Session, ob: Outbox, inbound, hint: str | None) -> bool:
    """False if the code isn't a shop (then the message goes through normal routing)."""
    code = _RX.match(inbound.text).group(1)
    b = session.scalar(select(Business).where(Business.code == code))
    if b is None:
        return False
    contact = session.scalar(select(Contact).where(Contact.business_id == b.id, Contact.wa_id == inbound.wa_id))
    lang = contact.language if contact else (hint if hint in SUPPORTED else b.language)
    shop = b.name or "the shop"
    if b.paused:
        ob.text(inbound.wa_id, tr("pl_unavailable", lang, shop=shop))  # from BizSaathi, so not blocked by pause
        return True
    if not b.price_list:
        ob.text(inbound.wa_id, tr("pl_none_customer", lang, shop=shop), b.id)
        return True
    ob.text(inbound.wa_id, tr("pl_reply", lang, shop=shop, date=fmt_date(b.price_list_at), text=b.price_list), b.id)
    if inbound.wa_id == b.owner_wa_id or (contact and (contact.can_message or contact.opted_out_at)):
        return True  # already subscribed, or said STOP: don't ask again
    if contact is None and leads.by_phone(session, b, inbound.wa_id) is None:
        name = inbound.profile_name or f"Customer {inbound.wa_id[-4:]}"
        lead = leads.add(session, b, name, inbound.wa_id, tr("pl_lead_note", b.language),
                         parse_when("tomorrow", ob.now))
        lead.source = "pricelist"
        ob.notify_owner(b, tr("pl_new_lead", b.language, name=lead.name, phone=inbound.wa_id))
        leads.schedule_reply_nudge(session, b, lead, ob.now)
    ob.buttons(inbound.wa_id, tr("pl_subscribe_q", lang, shop=shop),
               [(f"plsub:{code}", tr("pl_yes_btn", lang)), (f"plno:{code}", tr("pl_no_btn", lang))], b.id)
    return True


def handle_button(session: Session, ob: Outbox, inbound) -> None:
    action, _, code = inbound.reply_id.partition(":")
    b = session.scalar(select(Business).where(Business.code == code))
    if b is None:
        return
    contact = session.scalar(select(Contact).where(Contact.business_id == b.id, Contact.wa_id == inbound.wa_id))
    lang = contact.language if contact else b.language
    if action == "plno":
        ob.text(inbound.wa_id, tr("pl_no_thanks", lang), b.id)
        return
    if contact is None:
        lead = leads.by_phone(session, b, inbound.wa_id)
        name = lead.name if lead else inbound.profile_name or f"Customer {inbound.wa_id[-4:]}"
        contact = credit.create_contact(session, b, name, inbound.wa_id, "customer_request")
    else:  # an explicit Yes from the customer counts even after an earlier STOP
        contact.opted_in_at, contact.opt_in_source, contact.opted_out_at = utcnow(), "customer_request", None
    ob.text(inbound.wa_id, tr("pl_subscribed", contact.language, shop=b.name or "the shop"), b.id)
