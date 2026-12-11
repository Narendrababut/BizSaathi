"""Lead engine: enquiries -> follow-up reminders to the owner -> won (becomes a Contact) or lost.
Leads never get messages from us: only the owner contacts them. Tenant-scoped by business_id."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines import credit
from app.engines.schedule import cancel_jobs, schedule
from app.models import Business, Contact, Lead, utcnow

KIND = "lead_followup"


def open_leads(session: Session, business: Business) -> list[Lead]:
    return list(session.scalars(select(Lead).where(Lead.business_id == business.id, Lead.status == "open")
                                .order_by(Lead.next_follow_up.is_(None), Lead.next_follow_up, Lead.id)).all())


def by_phone(session: Session, business: Business, wa_id: str) -> Lead | None:
    return session.scalar(select(Lead).where(Lead.business_id == business.id, Lead.wa_id == wa_id,
                                             Lead.status == "open"))


def find(session: Session, business: Business, name: str) -> list[Lead]:
    """Open leads matching a name: exact (case-insensitive) first, else those starting with it."""
    want = name.strip().lower()
    leads = open_leads(session, business)
    exact = [lead for lead in leads if lead.name.lower() == want]
    return exact or [lead for lead in leads if lead.name.lower().startswith(want)]


def add(session: Session, business: Business, name: str, wa_id: str, note: str, follow_up: datetime) -> Lead:
    lead = Lead(business_id=business.id, name=name.strip()[:80], wa_id=wa_id, note=note.strip()[:300] or None)
    session.add(lead)
    session.flush()
    set_follow_up(session, business, lead, follow_up)
    return lead


def set_follow_up(session: Session, business: Business, lead: Lead, when: datetime) -> None:
    cancel_jobs(session, business, KIND, lead_id=lead.id)
    schedule(session, business, KIND, when, {"lead_id": lead.id})
    lead.next_follow_up = when


def close(session: Session, business: Business, lead: Lead, status: str, now: datetime | None = None
          ) -> Contact | None:
    """status 'won' turns the lead into a customer (reusing a customer with the same number); 'lost' just closes."""
    cancel_jobs(session, business, KIND, lead_id=lead.id)
    lead.status, lead.next_follow_up, lead.closed_at = status, None, now or utcnow()
    if status != "won":
        return None
    contact = session.scalar(select(Contact).where(Contact.business_id == business.id, Contact.wa_id == lead.wa_id))
    if contact is None:
        contact = credit.create_contact(session, business, lead.name, lead.wa_id, "owner_attested")
    lead.contact_id = contact.id
    return contact
