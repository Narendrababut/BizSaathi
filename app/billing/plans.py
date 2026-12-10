"""Plans and monthly usage limits. Each WhatsApp message costs us money, so limits protect the margin.
'reminder' counts payment reminders and bills sent to customers; 'broadcast' counts promotional messages."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.models import Business, UsageCounter

KINDS = ("reminder", "broadcast", "ai")
AI_MONTHLY = 100  # AI interpreter + support answers + voice notes per business per month (each costs us money)


@dataclass(frozen=True)
class Plan:
    key: str
    monthly_paise: int
    yearly_paise: int
    reminders: int
    broadcasts: int
    staff: int


PLANS = {
    "trial": Plan("trial", 0, 0, 100, 20, 2),  # trial gets Pro limits so owners see everything
    "basic": Plan("basic", 100_00, 999_00, 50, 0, 0),
    "pro": Plan("pro", 200_00, 1999_00, 100, 20, 2),
    "clinic": Plan("clinic", 499_00, 4999_00, 1000, 0, 2),
}


GRACE = timedelta(days=3)  # after the trial / paid period ends, everything still works for 3 days
TOPUP_UNITS, TOPUP_PAISE = 100, 50_00
PAID = ("basic", "pro", "clinic")


def paid_through(business: Business) -> datetime | None:
    return business.trial_ends_at if business.plan == "trial" else business.paid_until


def access(business: Business, now: datetime) -> str:
    """'full', 'grace' (period over, still working) or 'read_only' (records viewable, nothing sent to customers)."""
    end = paid_through(business)
    if end is None or now < end:
        return "full"
    return "grace" if now < end + GRACE else "read_only"


def price(plan: str, period: str) -> int:
    p = PLANS[plan]
    return p.yearly_paise if period == "yearly" else p.monthly_paise


def month_key(now: datetime) -> str:
    return to_ist(now).strftime("%Y-%m")


def plan_of(business: Business) -> Plan:
    return PLANS.get(business.plan, PLANS["basic"])


def _counter(session: Session, business: Business, kind: str, now: datetime, create: bool) -> UsageCounter | None:
    c = session.scalar(select(UsageCounter).where(
        UsageCounter.business_id == business.id, UsageCounter.month == month_key(now), UsageCounter.kind == kind))
    if c is None and create:
        c = UsageCounter(business_id=business.id, month=month_key(now), kind=kind, count=0, extra=0)
        session.add(c)
        session.flush()
    return c


def limit_for(business: Business, kind: str, counter: UsageCounter | None) -> int:
    p = plan_of(business)
    base = AI_MONTHLY if kind == "ai" else p.reminders if kind == "reminder" else p.broadcasts
    return base + (counter.extra if counter else 0)


def usage(session: Session, business: Business, kind: str, now: datetime) -> tuple[int, int]:
    c = _counter(session, business, kind, now, create=False)
    return (c.count if c else 0), limit_for(business, kind, c)


def consume(session: Session, business: Business, kind: str, now: datetime) -> tuple[bool, str | None]:
    """Use one unit. Returns (allowed, notice): notice is 'usage_80'/'usage_full' when a threshold is hit, and
    'plan_expired' / 'account_paused' when nothing may be sent (then allowed is False)."""
    if kind != "ai" and business.paused:
        return False, "account_paused"
    if kind != "ai" and access(business, now) == "read_only":
        return False, "plan_expired"
    c = _counter(session, business, kind, now, create=True)
    limit = limit_for(business, kind, c)
    if c.count >= limit:
        return False, None
    c.count += 1
    if kind == "ai":
        return True, None
    if c.count == limit:
        return True, "usage_full"
    if limit >= 10 and c.count == (limit * 8) // 10:
        return True, "usage_80"
    return True, None


def add_extra(session: Session, business: Business, kind: str, units: int, now: datetime) -> None:
    """Extra pack bought this month (₹50 per 100 reminders)."""
    _counter(session, business, kind, now, create=True).extra += units
