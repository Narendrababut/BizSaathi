"""Inbound WhatsApp message -> the right handler (onboarding, owner, or a shop's customer)."""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.claude import AI, get_ai
from app.ai.stt import STT, STTError, get_stt
from app.billing import plans
from app.bot import customer, offers, onboarding, owner, pricelist
from app.bot.outbox import Outbox, Sender
from app.founder import console
from app.i18n import SUPPORTED, detect_script, normalize_digits, tr
from app.logsafe import mask
from app.models import Business, Contact, MessageLog, utcnow

log = logging.getLogger(__name__)
CUSTOMER_PREFIXES = ("paid", "later", "promise")


@dataclass
class Inbound:
    wa_id: str
    kind: str
    text: str = ""
    reply_id: str | None = None
    contacts: list[tuple[str, str]] = field(default_factory=list)  # (name, wa_id or phone)
    media_id: str | None = None
    source: str = "typed"  # typed | voice
    filename: str | None = None  # documents
    profile_name: str | None = None  # sender's WhatsApp profile name (webhook "contacts"), if Meta sent it

    @classmethod
    def from_wa(cls, msg: dict[str, Any]) -> "Inbound":
        inbound = cls._parse(msg)
        inbound.profile_name = (msg.get("profile_name") or "").strip()[:60] or None
        return inbound

    @classmethod
    def _parse(cls, msg: dict[str, Any]) -> "Inbound":
        kind, wa_id = msg.get("type", "unknown"), msg["from"]
        if kind == "text":
            return cls(wa_id, kind, msg.get("text", {}).get("body", ""))
        if kind == "interactive":
            inter = msg.get("interactive", {})
            reply = inter.get("button_reply") or inter.get("list_reply") or {}
            return cls(wa_id, kind, reply.get("title", ""), reply.get("id"))
        if kind == "button":  # quick reply on a template
            b = msg.get("button", {})
            return cls(wa_id, kind, b.get("text", ""), b.get("payload"))
        if kind == "document":  # PDF / Excel / Word file
            doc = msg.get("document") or {}
            return cls(wa_id, "document", (doc.get("caption") or "").strip()[:80], media_id=doc.get("id"),
                       filename=(doc.get("filename") or "")[:120])
        if kind == "image":  # caption = the customer's name, if the owner typed one
            img = msg.get("image") or {}
            return cls(wa_id, "image", (img.get("caption") or "").strip()[:80], media_id=img.get("id"))
        if kind in ("audio", "voice"):
            return cls(wa_id, "audio", media_id=(msg.get(kind) or {}).get("id"))
        if kind == "contacts":
            cards = []
            for c in msg.get("contacts", []):
                name = (c.get("name") or {}).get("formatted_name", "")
                for p in c.get("phones", []):
                    cards.append((name, p.get("wa_id") or p.get("phone", "")))
            return cls(wa_id, kind, contacts=cards)
        return cls(wa_id, kind)

    @property
    def summary(self) -> str:
        if self.reply_id:
            return f"[{self.reply_id}] {self.text}"
        if self.contacts:
            return "[contacts] " + ", ".join(f"{n} {p}" for n, p in self.contacts)
        return self.text or f"[{self.kind}]"


def record_inbound(session: Session, msg: dict[str, Any]) -> bool:
    """Store an inbound message. Returns False if this WhatsApp message id was already processed."""
    inbound = Inbound.from_wa(msg)
    session.add(MessageLog(direction="in", wa_message_id=msg["id"], peer_wa_id=inbound.wa_id,
                           kind=inbound.kind, body=inbound.summary))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        log.info("duplicate inbound message %s ignored", msg["id"])
        return False
    return True


_UNSET = object()
MAX_PER_MINUTE = 30  # inbound messages per sender; more is a bot or a loop, not a person


def _flooding(session: Session, wa_id: str) -> bool:
    """Counts by wall-clock time, like MessageLog.created_at (the message being handled is already stored)."""
    n = session.scalar(select(func.count()).select_from(MessageLog).where(
        MessageLog.direction == "in", MessageLog.peer_wa_id == wa_id,
        MessageLog.created_at >= utcnow() - timedelta(minutes=1)))
    return (n or 0) > MAX_PER_MINUTE


def handle_inbound(session: Session, sender: Sender, msg: dict[str, Any], now: datetime,
                   ai: AI | None | object = _UNSET, stt: STT | None | object = _UNSET) -> None:
    """ai/stt default to the configured services; tests and the simulator pass their own (or None)."""
    inbound = Inbound.from_wa(msg)
    if _flooding(session, inbound.wa_id):
        log.warning("rate limit: dropped a message from %s", mask(inbound.wa_id))
        return
    ob = Outbox(session, sender, now)
    ai = get_ai() if ai is _UNSET else ai
    lang = "en"
    try:
        business = session.scalar(select(Business).where(Business.owner_wa_id == inbound.wa_id))
        lang = business.language if business else lang
        if inbound.kind == "audio":
            inbound, lang = _transcribe(ob, sender, inbound, business, get_stt() if stt is _UNSET else stt, lang)
            if inbound is None:
                session.commit()
                return
        _dispatch(session, ob, inbound, now, ai, business)
        session.commit()
    except Exception:
        session.rollback()
        log.exception("handling message from %s failed", mask(inbound.wa_id))
        try:
            ob.text(inbound.wa_id, tr("error", lang))
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()


def _transcribe(ob: Outbox, sender: Sender, inbound: Inbound, business: Business | None, stt: STT | None,
                lang: str) -> tuple[Inbound | None, str]:
    """Voice note -> text. Owners see what was heard; money entries from voice are confirmed later."""
    if business is not None and stt is not None and not plans.consume(ob.session, business, "ai", ob.now)[0]:
        ob.text(inbound.wa_id, tr("voice_limit", lang), business.id)
        return None, lang
    try:
        if stt is None or not inbound.media_id:
            raise STTError("voice notes not configured")
        audio, mime = sender.download_media(inbound.media_id)
        text, heard_lang = stt.transcribe(audio, mime)
    except Exception:  # noqa: BLE001 - any failure: ask them to type instead
        log.exception("voice note from %s failed", mask(inbound.wa_id))
        ob.text(inbound.wa_id, tr("voice_failed", lang), business.id if business else None)
        return None, lang
    lang = heard_lang or detect_script(text) or lang
    if business is not None:
        ob.text(inbound.wa_id, tr("voice_heard", lang, text=text), business.id)
    return Inbound(inbound.wa_id, "text", normalize_digits(text), source="voice"), lang


def _dispatch(session: Session, ob: Outbox, inbound: Inbound, now: datetime, ai: AI | None,
              business: Business | None) -> None:
    hint = detect_script(inbound.text) if inbound.kind == "text" else None
    if inbound.kind == "text" and console.is_founder(inbound.wa_id) and console.handle(
            session, ob, inbound.wa_id, inbound.text, now):
        return
    if offers.wants(inbound) and offers.handle(session, ob, inbound, hint):
        return
    if pricelist.wants_list(inbound) and pricelist.handle_request(session, ob, inbound, hint):
        return
    if inbound.reply_id and inbound.reply_id.split(":")[0] in pricelist.PREFIXES:
        pricelist.handle_button(session, ob, inbound)
        return
    if inbound.reply_id and inbound.reply_id.split(":")[0] in CUSTOMER_PREFIXES:
        customer.handle(session, ob, inbound, now)
        return
    if business is not None:
        if hint and hint in SUPPORTED:  # owner wrote in Hindi/Tamil/Telugu script: reply in it
            business.language = hint
        if business.onboarding_step != "done":
            onboarding.handle(session, ob, business, inbound, now)
        else:
            owner.handle(session, ob, business, inbound, now, ai)
        return
    is_customer = session.scalar(select(Contact.id).where(Contact.wa_id == inbound.wa_id).limit(1))
    if is_customer and not onboarding.wants_to_join(inbound.text):
        customer.handle(session, ob, inbound, now, hint)
        return
    onboarding.start(session, ob, inbound.wa_id, hint or "en")
