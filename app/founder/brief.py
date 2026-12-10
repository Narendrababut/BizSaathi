"""Founder's daily brief (9 am IST via tick, or the `brief` command)."""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.billing import plans
from app.billing.costs import all_costs
from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import fmt_date, ist_today, to_ist
from app.models import Approval, AppState, Business, MessageLog, ScheduledJob, Subscription, SupportTicket
from app.money import format_inr

BRIEF_HOUR = 9


def _count(session: Session, stmt) -> int:
    return session.scalar(select(func.count()).select_from(stmt.subquery())) or 0


def mrr_paise(session: Session, now: datetime) -> tuple[int, int]:
    """(paying businesses, monthly recurring revenue). Yearly plans count as 1/12 a month."""
    paying = session.scalars(select(Business).where(
        Business.plan.in_(plans.PAID), Business.paid_until > now)).all()
    total = 0
    for b in paying:
        sub = session.scalar(select(Subscription).where(
            Subscription.business_id == b.id, Subscription.kind == "plan", Subscription.status == "active",
            Subscription.plan == b.plan).order_by(Subscription.id.desc()))
        if sub is None:
            total += plans.PLANS[b.plan].monthly_paise  # set up by hand
        else:
            total += sub.amount_paise // 12 if sub.period == "yearly" else sub.amount_paise
    return len(paying), total


def brief_text(session: Session, now: datetime) -> str:
    day, week = now - timedelta(days=1), now - timedelta(days=7)
    done = Business.onboarding_step == "done"
    signups = _count(session, select(Business.id).where(Business.created_at >= day))
    total = _count(session, select(Business.id).where(done))
    active = _count(session, select(MessageLog.business_id).where(
        MessageLog.business_id.is_not(None), MessageLog.direction == "in", MessageLog.created_at >= week).distinct())
    trials_ending = _count(session, select(Business.id).where(
        done, Business.plan == "trial", Business.trial_ends_at >= now,
        Business.trial_ends_at < now + timedelta(days=3)))
    paying, mrr = mrr_paise(session, now)
    tickets = _count(session, select(SupportTicket.id).where(
        SupportTicket.status == "open", SupportTicket.needs_founder.is_(True)))
    approvals = _count(session, select(Approval.id).where(Approval.status == "open"))
    low = _count(session, select(SupportTicket.id).where(
        SupportTicket.category == "low_rating", SupportTicket.created_at >= day))
    failed_jobs = _count(session, select(ScheduledJob.id).where(
        ScheduledJob.status == "failed", ScheduledJob.run_at >= day))
    failed_msgs = _count(session, select(MessageLog.id).where(
        MessageLog.status == "failed", MessageLog.created_at >= day))
    paused = _count(session, select(Business.id).where(Business.paused.is_(True)))
    costs = all_costs(session, now)
    cost_total, rev_total = sum(c.total for _, c in costs), sum(c.revenue for _, c in costs)
    losing = [f"{b.name or b.id} {_rs(c.total)}/{_rs(c.revenue)}" for b, c in costs if c.total > c.revenue][:3]
    return "\n".join([
        f"☀️ *BizSaathi brief — {fmt_date(to_ist(now))}*",
        f"Signups (24 h): {signups} · Businesses: {total} · Active (7 days): {active}",
        f"Trials ending in 3 days: {trials_ending}",
        f"Paying: {paying} · MRR: {format_inr(mrr).removesuffix('.00')}",
        f"Open tickets: {tickets} · Approvals waiting: {approvals} · Low ratings (24 h): {low}",
        f"Failed jobs (24 h): {failed_jobs} · Failed messages (24 h): {failed_msgs} · Paused: {paused}",
        f"Month so far: est. cost {_rs(cost_total)} · revenue {_rs(rev_total)}"
        + (f" · costing more than they pay: {', '.join(losing)}" if losing else ""),
    ])


def _rs(paise: int) -> str:
    return format_inr(paise).removesuffix(".00")


def send_daily_brief(session: Session, ob: Outbox, now: datetime) -> bool:
    founder = get_settings().founder_wa_id
    if not founder or to_ist(now).hour < BRIEF_HOUR:
        return False
    today = ist_today(now).isoformat()
    state = session.get(AppState, "brief_on")
    if state is not None and state.value == today:
        return False
    if state is None:
        session.add(AppState(key="brief_on", value=today))
    else:
        state.value = today
    session.commit()
    ob.notify(founder, brief_text(session, now), None, "en")
    session.commit()
    return True
