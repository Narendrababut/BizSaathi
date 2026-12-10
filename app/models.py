from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Business(Base):
    """One customer account (tenant). The owner signs up from their own WhatsApp number."""

    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_wa_id: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(120))
    city: Mapped[str | None] = mapped_column(String(80))
    segment: Mapped[str | None] = mapped_column(String(20))  # retail | wholesale | real_estate | clinic
    language: Mapped[str] = mapped_column(String(8), default="en")
    plan: Mapped[str] = mapped_column(String(12), default="trial")  # trial | basic | pro | clinic
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Contact(Base):
    """A customer/retailer/patient of a business. Tenant-scoped by business_id."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("business_id", "wa_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    wa_id: Mapped[str] = mapped_column(String(20))
    name: Mapped[str | None] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(8), default="en")
    opted_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MessageLog(Base):
    """Every inbound and outbound WhatsApp message. wa_message_id makes inbound handling idempotent."""

    __tablename__ = "message_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    wa_message_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    peer_wa_id: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # text | audio | image | template | ...
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="received")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
