"""Scheduler tick: run due jobs and send 8 pm daily summaries. Called every 5 minutes."""

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.actions import send_payment_reminder
from app.bot.outbox import Outbox, Sender
from app.bot.owner import promise_due_lines, summary_text
from app.dates import ist_today, to_ist
from app.engines.schedule import claim_due, finish
from app.models import Business, Contact, LedgerEntry, PaymentPromise, ScheduledJob

log = logging.getLogger(__name__)
SUMMARY_HOUR = 20


@dataclass
class TickResult:
    jobs_done: int = 0
    jobs_failed: int = 0
    summaries: int = 0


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
    if to_ist(now).hour >= SUMMARY_HOUR:
        out.summaries = _daily_summaries(session, ob, now)
    return out


def _run_job(session: Session, ob: Outbox, job: ScheduledJob, now: datetime) -> None:
    business = session.get(Business, job.business_id)
    if job.kind == "owner_task":
        ob.notify_owner(business, f"⏰ Reminder: {job.payload['text']}")
    elif job.kind == "customer_reminder":
        contact = session.get(Contact, job.payload["contact_id"])
        promise_id = job.payload.get("promise_id")
        if promise_id:
            promise = session.get(PaymentPromise, promise_id)
            if promise is None or promise.status != "open":
                return
        result = send_payment_reminder(session, ob, business, contact, now, promise_id)
        if result not in ("sent", "scheduled", "no_dues"):
            log.info("reminder job %s skipped: %s", job.id, result)
    else:
        raise ValueError(f"unknown job kind {job.kind}")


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
                body += "\n\nPromises due today:\n" + "\n".join(promises)
            ob.notify_owner(b, body)
            b.last_summary_on = today
            session.commit()
            n += 1
        except Exception:  # noqa: BLE001
            session.rollback()
            log.exception("summary for business %s failed", b.id)
    return n
