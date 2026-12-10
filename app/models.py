from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Stores naive UTC, always returns aware UTC (SQLite drops tz info; Postgres keeps it)."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime not allowed; use aware UTC")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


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
    onboarding_step: Mapped[str] = mapped_column(String(12), default="type")  # type | name | city | done
    upi_vpa: Mapped[str | None] = mapped_column(String(80))
    trial_ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    paid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)  # paid plans: end of the paid period
    last_nudge_on: Mapped[date | None] = mapped_column(Date)  # trial / renewal nudges, at most one a day
    paused: Mapped[bool] = mapped_column(default=False)  # founder kill switch: nothing goes to its customers
    paused_reason: Mapped[str | None] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(8), unique=True)  # public shop code: "PRICE <code>"
    price_list: Mapped[str | None] = mapped_column(Text)  # wholesale: today's rates, broadcast on request
    price_list_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    pending: Mapped[dict | None] = mapped_column(JSON)  # command waiting for the owner to pick a customer
    last_summary_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Contact(Base):
    """A customer/retailer/patient of a business. Tenant-scoped by business_id."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("business_id", "wa_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    wa_id: Mapped[str | None] = mapped_column(String(20), index=True)  # None until the owner adds a number
    name: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(8), default="en")
    credit_limit_paise: Mapped[int | None] = mapped_column(Integer)
    opted_in_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    opt_in_source: Mapped[str | None] = mapped_column(String(20))  # owner_attested | contact_card | self
    opted_out_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    @property
    def can_message(self) -> bool:
        return bool(self.wa_id and self.opted_in_at and not self.opted_out_at)


class LedgerEntry(Base):
    """Credit book. Append-only: corrections are reversal rows, never edits or deletes.
    amount_paise > 0 means the customer owes more (credit given); < 0 means they paid."""

    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # credit | payment | reversal
    amount_paise: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(200))
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_entries.id"), unique=True)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class Bill(Base):
    __tablename__ = "bills"
    __table_args__ = (UniqueConstraint("business_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    number: Mapped[int] = mapped_column(Integer)
    items: Mapped[list] = mapped_column(JSON)  # [{"name", "qty", "price_paise", "total_paise"}]
    total_paise: Mapped[int] = mapped_column(Integer)
    paid: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PayLink(Base):
    """Short link behind the 'Pay now' button: /pay/<token> opens the customer's UPI app."""

    __tablename__ = "pay_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    amount_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | claimed | confirmed | denied
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PaymentPromise(Base):
    __tablename__ = "payment_promises"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)
    balance_at_promise_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | kept | broken | replaced
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ScheduledJob(Base):
    """Schedule engine. Claimed with a conditional UPDATE so two ticks never run the same job."""

    __tablename__ = "scheduled_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # customer_reminder | promise_followup | owner_task
    run_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # pending | running | done | failed | cancelled
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MessageLog(Base):
    """Every inbound and outbound WhatsApp message. wa_message_id makes inbound handling idempotent."""

    __tablename__ = "message_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    wa_message_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    peer_wa_id: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # text | audio | image | template | interactive | ...
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="received")
    alerted: Mapped[bool] = mapped_column(default=False)  # owner told about a failed delivery
    category: Mapped[str | None] = mapped_column(String(12))  # outbound: marketing | utility | service (pricing)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class UsageCounter(Base):
    """Messages used per business per month (IST), by kind. extra = units bought on top of the plan."""

    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("business_id", "month", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))  # 2026-12
    kind: Mapped[str] = mapped_column(String(12))  # reminder | broadcast
    count: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[int] = mapped_column(Integer, default=0)


class Lead(Base):
    """An enquiry that is not a customer yet. Converted leads point to the Contact they became."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    wa_id: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual (ads / Instagram later)
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | won | lost
    next_follow_up: Mapped[datetime | None] = mapped_column(UTCDateTime)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Subscription(Base):
    """A plan subscription (UPI Autopay) or a one-time top-up, as created at the billing provider."""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    provider_ref: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10))  # plan | topup
    plan: Mapped[str | None] = mapped_column(String(12))
    period: Mapped[str | None] = mapped_column(String(8))  # monthly | yearly
    units: Mapped[int] = mapped_column(Integer, default=0)  # top-up: extra units
    counter: Mapped[str] = mapped_column(String(10), default="reminder")  # top-up: reminder | broadcast
    amount_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="created")  # created|active|halted|cancelled|paid
    url: Mapped[str] = mapped_column(String(300))
    current_end: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class BillingEvent(Base):
    """Provider webhook ids already handled (providers retry; handle each event once)."""

    __tablename__ = "billing_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(20))
    event_id: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("provider", "event_id"),)


class SupportTicket(Base):
    """Level 3-4 support: bugs for the founder to fix, refunds/complaints/billing for the founder to decide."""

    __tablename__ = "support_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    # bug | refund | billing | complaint | human | feature | low_rating | other
    category: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(String(300))
    details: Mapped[str | None] = mapped_column(Text)
    needs_founder: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | closed
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Approval(Base):
    """Decisions only the founder makes (refunds, discounts, partners). The bot never executes money moves."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("support_tickets.id"))
    kind: Mapped[str] = mapped_column(String(12))  # refund | discount | partner | other
    summary: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | approved | rejected
    note: Mapped[str | None] = mapped_column(String(300))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AppState(Base):
    """Small key/value store for app-wide bookkeeping (e.g. date of the last founder brief)."""

    __tablename__ = "app_state"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


class SupportInteraction(Base):
    """One question answered by the support agent, with the owner's rating."""

    __tablename__ = "support_interactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text)
    tools_used: Mapped[list] = mapped_column(JSON, default=list)
    rating: Mapped[str | None] = mapped_column(String(4))  # up | down
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("support_tickets.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
