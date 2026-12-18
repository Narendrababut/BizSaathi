"""Scheduler tick: run due jobs and send 8 pm daily summaries. Called every 5 minutes."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.billing import plans
from app.billing.service import price_label
from app.bot import growth
from app.bot.actions import send_payment_reminder
from app.bot.outbox import Outbox, Sender
from app.bot.owner import promise_due_lines, summary_text
from app.dates import fmt_date, ist_today, to_ist
from app.engines.schedule import claim_due, finish
from app.founder import social as founder_social
from app.founder.brief import send_daily_brief
from app.founder.growth import send_weekly_growth
from app.i18n import tr
from app.models import (
    AppState,
    Business,
    Contact,
    Lead,
    LedgerEntry,
    MessageLog,
    PaymentPromise,
    ScheduledJob,
    utcnow,
)

log = logging.getLogger(__name__)
SUMMARY_HOUR = 20
NUDGE_HOUR = 10  # trial / plan nudges between 10 am and 8 pm IST


@dataclass
class TickResult:
    jobs_done: int = 0
    jobs_failed: int = 0
    summaries: int = 0
    delivery_alerts: int = 0
    nudges: int = 0
    brief: bool = False
    growth_report: bool = False
    purged: int = 0
    growth: int = 0
    social: dict | None = None


def run_tick(session: Session, sender: Sender, now: datetime) -> TickResult:
    out = TickResult()
    ob = Outbox(session, sender, now)
    for job in claim_due(session, now):
        try:
            _run_job(session, ob, job, now)
            finish(session, job, now)
            out.jobs_done += 1
        except Exception as e:  # noqa: BLE001 - retried up to MAX_ATTEMPTS
            session.rollback()
            log.exception("job %s failed", job.id)
            job = session.get(ScheduledJob, job.id)
            finish(session, job, now, repr(e))
            out.jobs_failed += 1
    out.delivery_alerts = _delivery_alerts(session, ob, now)
    out.nudges = _billing_nudges(session, ob, now)
    out.brief = send_daily_brief(session, ob, now)
    out.growth_report = send_weekly_growth(session, ob, now)
    out.social = founder_social.run(session, now)
    out.purged = purge_old_bodies(session, now)
    out.growth = growth.run_daily(session, ob, now)
    if to_ist(now).hour >= SUMMARY_HOUR:
        out.summaries = _daily_summaries(session, ob, now)
    return out


def _run_job(session: Session, ob: Outbox, job: ScheduledJob, now: datetime) -> None:
    business = session.get(Business, job.business_id)
    if job.kind == "owner_task":
        ob.notify_owner(business, tr("task_due", business.language, text=job.payload["text"]))
    elif job.kind == "customer_reminder":
        contact = session.get(Contact, job.payload["contact_id"])
        promise_id = job.payload.get("promise_id")
        if promise_id:
            promise = session.get(PaymentPromise, promise_id)
            if promise is None or promise.status != "open":
                return
        result = send_payment_reminder(session, ob, business, contact, now, promise_id,
                                       firm=bool(job.payload.get("firm")))
        if result in ("limit_reached", "plan_expired", "account_paused"):
            ob.notify_owner(business, tr(result, business.language))
        elif result not in ("sent", "scheduled", "no_dues"):
            log.info("reminder job %s skipped: %s", job.id, result)
    elif job.kind == "lead_followup":
        lead = session.get(Lead, job.payload["lead_id"])
        if lead and lead.business_id == business.id and lead.status == "open":
            note = f": {lead.note}" if lead.note else ""
            ob.notify_owner(business, tr("lead_due", business.language, name=lead.name, phone=lead.wa_id, note=note))
            lead.next_follow_up = None
    elif job.kind == "lead_nudge":
        growth.run_reply_nudge(session, ob, business, job.payload)
    elif job.kind == "item_images":  # pictures for items a purchase brought in (looked up on the web)
        from app.engines import item_images

        item_images.run_job(session, business, job.payload)
    else:
        raise ValueError(f"unknown job kind {job.kind}")


KEEP_BODIES = timedelta(days=180)  # DPDP: message text is personal data; keep metadata (costs, audit), drop text


def purge_old_bodies(session: Session, now: datetime) -> int:
    """Once a day: blank MessageLog.body older than KEEP_BODIES. Counts by wall clock, like created_at."""
    today = ist_today(now).isoformat()
    state = session.get(AppState, "purge_on")
    if state is not None and state.value == today:
        return 0
    if state is None:
        session.add(AppState(key="purge_on", value=today))
    else:
        state.value = today
    n = session.execute(update(MessageLog).where(
        MessageLog.created_at < utcnow() - KEEP_BODIES, MessageLog.body.is_not(None)).values(body=None)).rowcount
    from app.engines.purchases import purge_read_docs

    purge_read_docs(session, utcnow())  # supplier documents read but never saved
    session.commit()
    return n or 0


def nudge_text(b: Business, now: datetime) -> str | None:
    """Trial ending (3 days, 1 day, last day), plan ended (grace), read-only (first full day). Annual offered first."""
    end = plans.paid_through(b)
    if end is None:
        return None
    days = (to_ist(end).date() - ist_today(now)).days
    plan = "clinic" if b.segment == "clinic" else "pro"
    offer = {"plan": plan.title(), "y": price_label(plan, "yearly"), "m": price_label(plan, "monthly")}
    if b.plan == "trial" and days in (3, 1):
        return tr("trial_nudge", b.language, days=days, date=fmt_date(end), **offer)
    if b.plan == "trial" and days == 0:
        return tr("trial_last_day", b.language, **offer)
    if days == -1:
        return tr("grace_notice", b.language, date=fmt_date(end + plans.GRACE))
    if days == -4:
        return tr("readonly_notice", b.language)
    return None


def _billing_nudges(session: Session, ob: Outbox, now: datetime) -> int:
    if not NUDGE_HOUR <= to_ist(now).hour < SUMMARY_HOUR:
        return 0
    today = ist_today(now)
    n = 0
    for b in session.scalars(select(Business).where(
            Business.onboarding_step == "done",
            (Business.last_nudge_on.is_(None)) | (Business.last_nudge_on < today))).all():
        body = nudge_text(b, now)
        if body:
            ob.notify_owner(b, body)
            n += 1
        b.last_nudge_on = today
    session.commit()
    return n


def _daily_summaries(session: Session, ob: Outbox, now: datetime) -> int:
    today = ist_today(now)
    active = select(LedgerEntry.business_id).distinct()
    businesses = session.scalars(select(Business).where(
        Business.onboarding_step == "done", Business.id.in_(active),
        (Business.last_summary_on.is_(None)) | (Business.last_summary_on < today))).all()
    n = 0
    for b in businesses:
        try:
            body = summary_text(session, b, today)
            promises = promise_due_lines(session, b, today)
            if promises:
                body += tr("promises_due", b.language) + "\n" + "\n".join(promises)
            ob.notify_owner(b, body)
            b.last_summary_on = today
            session.commit()
            n += 1
        except Exception:  # noqa: BLE001
            session.rollback()
            log.exception("summary for business %s failed", b.id)
    return n


def _delivery_alerts(session: Session, ob: Outbox, now: datetime) -> int:
    """Proactive help: tell the owner when a message to one of their customers could not be delivered."""
    failed = session.scalars(select(MessageLog).where(
        MessageLog.direction == "out", MessageLog.status == "failed", MessageLog.alerted.is_(False),
        MessageLog.business_id.is_not(None), MessageLog.created_at >= now - timedelta(days=2))).all()
    n = 0
    for m in failed:
        m.alerted = True
        b = session.get(Business, m.business_id)
        contact = session.scalar(select(Contact).where(Contact.business_id == b.id, Contact.wa_id == m.peer_wa_id))
        if contact is None:  # a failed message to the owner themselves
            continue
        try:
            ob.notify_owner(b, tr("delivery_failed", b.language, name=contact.name, wa_id=contact.wa_id))
            n += 1
        except Exception:  # noqa: BLE001
            log.exception("delivery alert for business %s failed", b.id)
    session.commit()
    return n
