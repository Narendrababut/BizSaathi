"""Plans and monthly usage limits. Each WhatsApp message costs us money, so limits protect the margin.
'reminder' counts payment reminders and bills sent to customers; 'broadcast' counts promotional messages."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.models import Business, UsageCounter

KINDS = ("reminder", "broadcast", "ai", "doc_ai", "gst_lookup")


@dataclass(frozen=True)
class Plan:
    key: str
    monthly_paise: int
    yearly_paise: int
    reminders: int
    broadcasts: int  # pushed marketing messages, counted per recipient (~₹0.80 each to Meta)
    staff: int
    ai: int  # AI interpreter + support answers + voice notes (each costs us money)
    # Bill/card PHOTOS (and scanned PDFs) read by AI. Excel/CSV/Word/text-PDF bills are read free and never count.
    doc_ai: int = 10
    # GSTIN lookups that reach the paid registry provider (~₹1-2 each). Numbers looked up before are free.
    gst_lookup: int = 25


PLANS = {
    # Worst case if every unit is used (utility ~₹0.12, marketing ~₹0.80, AI on Haiku): basic ~₹30, pro ~₹100.
    # trial gets Pro limits so owners see everything
    "trial": Plan("trial", 0, 0, 300, 50, 2, 500, doc_ai=50, gst_lookup=100),
    "basic": Plan("basic", 100_00, 999_00, 150, 0, 0, 200, doc_ai=10, gst_lookup=25),
    "pro": Plan("pro", 200_00, 1999_00, 300, 50, 2, 500, doc_ai=50, gst_lookup=100),
    "clinic": Plan("clinic", 499_00, 4999_00, 1000, 0, 2, 500, doc_ai=25, gst_lookup=50),
}


GRACE = timedelta(days=3)  # after the trial / paid period ends, everything still works for 3 days
# Top-up packs for the current month: counter -> (units, price). Priced well above what the messages cost us.
TOPUPS = {"reminder": (100, 50_00), "broadcast": (100, 100_00)}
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
    base = {"reminder": p.reminders, "broadcast": p.broadcasts, "ai": p.ai, "doc_ai": p.doc_ai,
            "gst_lookup": p.gst_lookup}[kind]
    return base + (counter.extra if counter else 0)


def usage(session: Session, business: Business, kind: str, now: datetime) -> tuple[int, int]:
    c = _counter(session, business, kind, now, create=False)
    return (c.count if c else 0), limit_for(business, kind, c)


def consume(session: Session, business: Business, kind: str, now: datetime) -> tuple[bool, str | None]:
    """Use one unit. Returns (allowed, notice): notice is 'usage_80'/'usage_full' when a threshold is hit, and
    'plan_expired' / 'account_paused' when nothing may be sent (then allowed is False)."""
    private = kind in ("ai", "doc_ai", "gst_lookup")  # only the owner sees the result: not blocked by pause / read-only
    if not private and business.paused:
        return False, "account_paused"
    if not private and access(business, now) == "read_only":
        return False, "plan_expired"
    c = _counter(session, business, kind, now, create=True)
    limit = limit_for(business, kind, c)
    if c.count >= limit:
        return False, None
    c.count += 1
    if private:
        return True, None
    if c.count == limit:
        return True, "usage_full"
    if limit >= 10 and c.count == (limit * 8) // 10:
        return True, "usage_80"
    return True, None


def give_back(session: Session, business: Business, kind: str, now: datetime) -> None:
    """Undo one consume() when the paid call it was for never happened (provider down)."""
    c = _counter(session, business, kind, now, create=False)
    if c is not None and c.count > 0:
        c.count -= 1


def add_cost(session: Session, business: Business, centipaise: int, now: datetime) -> None:
    """Running AI cost this month (kind 'ai_cost', in 1/100 paise). Tracked, not limited."""
    c = _counter(session, business, "ai_cost", now, create=True)
    c.count += centipaise


def meter_for(session: Session, business: Business, now: datetime):
    return lambda centipaise: add_cost(session, business, centipaise, now)


def add_extra(session: Session, business: Business, kind: str, units: int, now: datetime) -> None:
    """Extra pack bought this month (see TOPUPS)."""
    _counter(session, business, kind, now, create=True).extra += units
