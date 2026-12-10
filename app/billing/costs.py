"""What each business costs us this month (estimate) vs what it pays. Feeds the founder brief and `cost <id>`.
Rates are estimates: recheck Meta's India rate card and Sarvam's price list before trusting the rupees."""

from dataclasses import dataclass
from datetime import datetime, time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.billing import plans
from app.dates import IST, to_ist
from app.models import Business, MessageLog, Subscription, UsageCounter

# paise per message (Meta, India). Replies inside the customer's 24 h window ('service') are free; utility
# templates sent inside an open window are free too, which this estimate ignores (so it errs high).
WA_PAISE = {"marketing": 80, "utility": 12, "authentication": 12, "service": 0}
VOICE_PAISE = 17  # one owner voice note through speech-to-text (~20 s)
SENT = ("sent", "delivered", "read")


@dataclass
class MonthCost:
    whatsapp: int = 0  # paise
    ai: int = 0
    voice: int = 0
    revenue: int = 0

    @property
    def total(self) -> int:
        return self.whatsapp + self.ai + self.voice


def month_start(now: datetime) -> datetime:
    d = to_ist(now).date().replace(day=1)
    return datetime.combine(d, time(0), IST)


def revenue_this_month(session: Session, business: Business, now: datetime) -> int:
    rev = 0
    if business.plan in plans.PAID and business.paid_until and business.paid_until > now:
        sub = session.scalar(select(Subscription).where(
            Subscription.business_id == business.id, Subscription.kind == "plan", Subscription.status == "active",
            Subscription.plan == business.plan).order_by(Subscription.id.desc()))
        if sub is None:
            rev += plans.PLANS[business.plan].monthly_paise
        else:
            rev += sub.amount_paise // 12 if sub.period == "yearly" else sub.amount_paise
    rev += session.scalar(select(func.coalesce(func.sum(Subscription.amount_paise), 0)).where(
        Subscription.business_id == business.id, Subscription.kind == "topup", Subscription.status == "paid",
        Subscription.created_at >= month_start(now))) or 0
    return rev


def month_cost(session: Session, business: Business, now: datetime) -> MonthCost:
    start = month_start(now)
    out = MonthCost()
    rows = session.execute(select(MessageLog.category, func.count()).where(
        MessageLog.business_id == business.id, MessageLog.direction == "out", MessageLog.status.in_(SENT),
        MessageLog.created_at >= start).group_by(MessageLog.category)).all()
    out.whatsapp = sum(WA_PAISE.get(cat or "service", 0) * n for cat, n in rows)
    voice_notes = session.scalar(select(func.count()).select_from(MessageLog).where(
        MessageLog.direction == "in", MessageLog.peer_wa_id == business.owner_wa_id, MessageLog.kind == "audio",
        MessageLog.created_at >= start)) or 0
    out.voice = voice_notes * VOICE_PAISE
    ai = session.scalar(select(UsageCounter.count).where(
        UsageCounter.business_id == business.id, UsageCounter.kind == "ai_cost",
        UsageCounter.month == plans.month_key(now)))
    out.ai = (ai or 0) // 100
    out.revenue = revenue_this_month(session, business, now)
    return out


def all_costs(session: Session, now: datetime) -> list[tuple[Business, MonthCost]]:
    businesses = session.scalars(select(Business).where(Business.onboarding_step == "done")).all()
    return sorted(((b, month_cost(session, b, now)) for b in businesses), key=lambda bc: -bc[1].total)
