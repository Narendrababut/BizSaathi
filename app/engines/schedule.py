"""Schedule engine: one table of jobs, run by POST /internal/tick (Cloud Scheduler, every 5 minutes)."""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Business, ScheduledJob

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
RETRY_DELAY = timedelta(minutes=15)
BATCH = 200


def schedule(session: Session, business: Business, kind: str, run_at: datetime, payload: dict) -> ScheduledJob:
    job = ScheduledJob(business_id=business.id, kind=kind, run_at=run_at, payload=payload)
    session.add(job)
    session.flush()
    return job


def cancel_jobs(session: Session, business: Business, kind: str, **match) -> int:
    """Cancel pending jobs of a kind whose payload contains all key/values in match."""
    jobs = session.scalars(select(ScheduledJob).where(
        ScheduledJob.business_id == business.id, ScheduledJob.kind == kind, ScheduledJob.status == "pending")).all()
    n = 0
    for j in jobs:
        if all(j.payload.get(k) == v for k, v in match.items()):
            j.status = "cancelled"
            n += 1
    session.flush()
    return n


def claim_due(session: Session, now: datetime) -> list[ScheduledJob]:
    """Claim due jobs. The conditional UPDATE means two overlapping ticks never run the same job."""
    ids = session.scalars(
        select(ScheduledJob.id).where(ScheduledJob.status == "pending", ScheduledJob.run_at <= now)
        .order_by(ScheduledJob.run_at).limit(BATCH)
    ).all()
    claimed = []
    for job_id in ids:
        res = session.execute(update(ScheduledJob).where(
            ScheduledJob.id == job_id, ScheduledJob.status == "pending").values(status="running"))
        if res.rowcount == 1:
            claimed.append(job_id)
    session.commit()
    return [session.get(ScheduledJob, i) for i in claimed]


def finish(session: Session, job: ScheduledJob, now: datetime, error: str | None = None) -> None:
    if error is None:
        job.status = "done"
    else:
        job.attempts += 1
        job.last_error = error[:2000]
        if job.attempts >= MAX_ATTEMPTS:
            job.status = "failed"
        else:
            job.status, job.run_at = "pending", now + RETRY_DELAY
    session.commit()
