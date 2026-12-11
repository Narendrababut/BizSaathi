"""Customer sends "OFFER <code>" (from a poster, Status, post or the offer message) -> gets the offer text, the
owner gets a tracked enquiry (Lead with promotion_id), and the customer may opt in to updates (their own Yes).
Referrals: the reply carries a share link "OFFER <code> <ref>"; ref is a keyed hash of the sharer's number, so a
friend who sends it becomes an enquiry with referred_by = the sharer (nothing about the sharer is revealed)."""

import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot import pricelist
from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import parse_when
from app.engines import leads
from app.i18n import SUPPORTED, tr
from app.models import Business, Contact, Lead, Promotion
from app.web.security import keyed_hash

_RX = re.compile(r"^\s*(?:offer|ऑफ़र|ऑफर|சலுகை|ఆఫర్)\s*[:#]?\s*(\d{6})(?:\s+([0-9a-f]{6}))?\s*$", re.IGNORECASE)


def new_code(session: Session) -> str:
    while True:
        code = f"{secrets.randbelow(900_000) + 100_000}"
        if not session.scalar(select(Promotion.id).where(Promotion.code == code)):
            return code


def ref_code(business_id: int, wa_id: str) -> str:
    return keyed_hash(f"ref:{business_id}:{wa_id}")[:6].upper()


def share_link(promo: Promotion, wa_id: str) -> str | None:
    number = get_settings().wa_display_number
    if not number:
        return None
    return f"https://wa.me/{number}?text=OFFER%20{promo.code}%20{ref_code(promo.business_id, wa_id)}"


def referrer(session: Session, b: Business, ref: str, not_wa_id: str) -> tuple[str, str] | None:
    """(wa_id, name) of the customer or enquiry whose ref code this is."""
    ref = ref.upper()
    people = [(c.wa_id, c.name) for c in session.scalars(select(Contact).where(
        Contact.business_id == b.id, Contact.wa_id.is_not(None)))]
    people += [(lead.wa_id, lead.name) for lead in session.scalars(select(Lead).where(Lead.business_id == b.id))]
    for wa_id, name in people:
        if wa_id != not_wa_id and ref_code(b.id, wa_id) == ref:
            return wa_id, name
    return None


def wants(inbound) -> bool:
    return inbound.kind == "text" and bool(_RX.match(inbound.text or ""))


def handle(session: Session, ob: Outbox, inbound, hint: str | None) -> bool:
    """False if the code isn't an offer (then the message goes through normal routing)."""
    m = _RX.match(inbound.text)
    promo = session.scalar(select(Promotion).where(Promotion.code == m.group(1)))
    if promo is None:
        return False
    b = session.get(Business, promo.business_id)
    contact = session.scalar(select(Contact).where(Contact.business_id == b.id, Contact.wa_id == inbound.wa_id))
    lang = contact.language if contact else (hint if hint in SUPPORTED else promo.language)
    shop = b.name or "the shop"
    if b.paused:
        ob.text(inbound.wa_id, tr("offer_unavailable", lang, shop=shop))  # from BizSaathi, so not blocked by pause
        return True
    reply = tr("offer_reply", lang, shop=shop, text=promo.text)
    link = share_link(promo, inbound.wa_id)
    if link and inbound.wa_id != b.owner_wa_id:
        reply += "\n\n" + tr("offer_share", lang, link=link)
    ob.text(inbound.wa_id, reply, b.id)
    if inbound.wa_id == b.owner_wa_id:
        return True
    if leads.by_phone(session, b, inbound.wa_id) is None:
        name = (contact.name if contact else None) or inbound.profile_name or f"Customer {inbound.wa_id[-4:]}"
        lead = leads.add(session, b, name, inbound.wa_id, promo.title, parse_when("tomorrow", ob.now))
        lead.source, lead.promotion_id = "promo", promo.id
        if contact:
            lead.contact_id = contact.id
        by = referrer(session, b, m.group(2), inbound.wa_id) if m.group(2) else None
        if by:
            lead.source, lead.referred_by = "referral", by[0]
            ob.notify_owner(b, tr("offer_new_lead_ref", b.language, name=lead.name, phone=inbound.wa_id,
                                  title=promo.title, by=by[1]))
        else:
            ob.notify_owner(b, tr("offer_new_lead", b.language, name=lead.name, phone=inbound.wa_id,
                                  title=promo.title))
        leads.schedule_reply_nudge(session, b, lead, ob.now)
    if not (contact and (contact.can_message or contact.opted_out_at)):
        code = pricelist.ensure_code(session, b)
        ob.buttons(inbound.wa_id, tr("pl_subscribe_q", lang, shop=shop),
                   [(f"plsub:{code}", tr("pl_yes_btn", lang)), (f"plno:{code}", tr("pl_no_btn", lang))], b.id)
    return True
