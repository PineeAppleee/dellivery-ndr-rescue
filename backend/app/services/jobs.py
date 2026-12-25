from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Job


def _utcnow() -> datetime:
    return datetime.now(UTC)


def enqueue_job(
    session: Session,
    job_type: str,
    payload: dict[str, Any],
    *,
    tenant_id: Any = None,
    priority: int = 1,
    delay_seconds: int = 0,
    max_attempts: int = 5,
) -> Job:
    job = Job(
        tenant_id=tenant_id,
        job_type=job_type,
        payload_json=payload,
        priority=priority,
        status="pending",
        attempts=0,
        max_attempts=max_attempts,
        run_after=_utcnow() + timedelta(seconds=delay_seconds),
    )
    session.add(job)
    session.flush()
    return job


def claim_next_job(session: Session) -> Job | None:
    now = _utcnow()
    stmt = (
        select(Job)
        .where(Job.status == "pending", Job.run_after <= now)
        .order_by(Job.priority, Job.run_after, Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = session.execute(stmt).scalar_one_or_none()
    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    job.locked_at = now
    session.commit()
    return job


def complete_job(session: Session, job: Job) -> None:
    job.status = "done"
    job.last_error = None
    session.commit()


def fail_job(session: Session, job: Job, error: str) -> None:
    job.last_error = error[:500]
    if job.attempts >= job.max_attempts:
        job.status = "failed"
    else:
        backoff = min(300, 5 * (2 ** (job.attempts - 1)))
        job.status = "pending"
        job.run_after = _utcnow() + timedelta(seconds=backoff)
    session.commit()
