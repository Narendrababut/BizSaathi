"""Inbound WhatsApp message -> the right handler (onboarding, owner, or a shop's customer)."""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.bot import customer, onboarding, owner
from app.bot.outbox import Outbox, Sender
from app.models import Business, Contact, MessageLog

log = logging.getLogger(__name__)
CUSTOMER_PREFIXES = ("paid", "later", "promise")


@dataclass
class Inbound:
    wa_id: str
    kind: str
    text: str = ""
    reply_id: str | None = None
    contacts: list[tuple[str, str]] = field(default_factory=list)  # (name, wa_id or phone)

    @classmethod
    def from_wa(cls, msg: dict[str, Any]) -> "Inbound":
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


def handle_inbound(session: Session, sender: Sender, msg: dict[str, Any], now: datetime) -> None:
    inbound = Inbound.from_wa(msg)
    ob = Outbox(session, sender, now)
    try:
        _dispatch(session, ob, inbound, now)
        session.commit()
    except Exception:
        session.rollback()
        log.exception("handling message from %s failed", inbound.wa_id)
        try:
            ob.text(inbound.wa_id, "Sorry, something went wrong on our side. Please try again in a minute.")
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()


def _dispatch(session: Session, ob: Outbox, inbound: Inbound, now: datetime) -> None:
    if inbound.reply_id and inbound.reply_id.split(":")[0] in CUSTOMER_PREFIXES:
        customer.handle(session, ob, inbound, now)
        return
    business = session.scalar(select(Business).where(Business.owner_wa_id == inbound.wa_id))
    if business is not None:
        if business.onboarding_step != "done":
            onboarding.handle(session, ob, business, inbound, now)
        else:
            owner.handle(session, ob, business, inbound, now)
        return
    is_customer = session.scalar(select(Contact.id).where(Contact.wa_id == inbound.wa_id).limit(1))
    if is_customer and not onboarding.wants_to_join(inbound.text):
        customer.handle(session, ob, inbound, now)
        return
    onboarding.start(session, ob, inbound.wa_id)
