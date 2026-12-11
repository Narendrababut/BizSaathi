"""Customer sends "OFFER <code>" (from a poster, Status, post or the offer message) -> gets the offer text, the
owner gets a tracked enquiry (Lead with promotion_id), and the customer may opt in to updates (their own Yes)."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot import pricelist
from app.bot.outbox import Outbox
from app.dates import parse_when
from app.engines import leads
from app.i18n import SUPPORTED, tr
from app.models import Business, Contact, Promotion

_RX = re.compile(r"^\s*(?:offer|ऑफ़र|ऑफर|சலுகை|ఆఫర్)\s*[:#]?\s*(\d{6})\s*$", re.IGNORECASE)


def wants(inbound) -> bool:
    return inbound.kind == "text" and bool(_RX.match(inbound.text or ""))


def handle(session: Session, ob: Outbox, inbound, hint: str | None) -> bool:
    """False if the code isn't an offer (then the message goes through normal routing)."""
    promo = session.scalar(select(Promotion).where(Promotion.code == _RX.match(inbound.text).group(1)))
    if promo is None:
        return False
    b = session.get(Business, promo.business_id)
    contact = session.scalar(select(Contact).where(Contact.business_id == b.id, Contact.wa_id == inbound.wa_id))
    lang = contact.language if contact else (hint if hint in SUPPORTED else promo.language)
    shop = b.name or "the shop"
    if b.paused:
        ob.text(inbound.wa_id, tr("offer_unavailable", lang, shop=shop))  # from BizSaathi, so not blocked by pause
        return True
    ob.text(inbound.wa_id, tr("offer_reply", lang, shop=shop, text=promo.text), b.id)
    if inbound.wa_id == b.owner_wa_id:
        return True
    if leads.by_phone(session, b, inbound.wa_id) is None:
        name = (contact.name if contact else None) or inbound.profile_name or f"Customer {inbound.wa_id[-4:]}"
        lead = leads.add(session, b, name, inbound.wa_id, promo.title, parse_when("tomorrow", ob.now))
        lead.source, lead.promotion_id = "promo", promo.id
        if contact:
            lead.contact_id = contact.id
        ob.notify_owner(b, tr("offer_new_lead", b.language, name=lead.name, phone=inbound.wa_id, title=promo.title))
    if not (contact and (contact.can_message or contact.opted_out_at)):
        code = pricelist.ensure_code(session, b)
        ob.buttons(inbound.wa_id, tr("pl_subscribe_q", lang, shop=shop),
                   [(f"plsub:{code}", tr("pl_yes_btn", lang)), (f"plno:{code}", tr("pl_no_btn", lang))], b.id)
    return True
