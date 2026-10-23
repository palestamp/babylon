"""Background jobs: work runs in a thread pool, state and progress live in the `Job` table.

The request that starts a job returns at once; the job page polls `Job` through HTMX. A job whose
process died stays pending/running, so readers fail it once it has made no progress for
`JOB_STALE_SECONDS`; `purge_jobs` deletes finished jobs after `JOB_RETENTION_HOURS`.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.db import connection
from django.utils import timezone

from ..models import Job

logger = logging.getLogger(__name__)

INTERRUPTED = "The job was interrupted. Please try again."
FAILED = "Something went wrong. Please try again."


@dataclass
class JobOutcome:
    redirect_url: str
    warnings: list[str] = field(default_factory=list)


class JobError(Exception):
    """Raised by a job body to fail with a message that is safe to show the user."""


class JobProgress:
    """Appends progress messages to a job (what the poller shows)."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self._messages: list[str] = []

    def write(self, message: str) -> None:
        self._messages.append(message)
        Job.objects.filter(pk=self.job_id).update(messages=self._messages, updated_at=timezone.now())


def start_job(
    kind: str,
    user: User | AnonymousUser | None,
    work: Callable[[JobProgress], JobOutcome],
) -> Job:
    job = Job.objects.create(kind=kind, user=user if isinstance(user, User) else None)
    if settings.JOBS_EAGER:
        run_job(job.pk, work)
        return job
    _executor().submit(run_job, job.pk, work, True)
    return job


@cache
def _executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=settings.JOB_WORKERS, thread_name_prefix="job")


def run_job(job_id: str, work: Callable[[JobProgress], JobOutcome], in_thread: bool = False) -> None:
    """Run `work` and record the outcome. Never raises: failures are stored on the job."""
    try:
        _set(job_id, status=Job.Status.RUNNING)
        try:
            outcome = work(JobProgress(job_id))
        except JobError as e:
            _set(job_id, status=Job.Status.FAILED, error=str(e)[:500])
        except Exception:
            logger.exception("job %s failed", job_id)
            _set(job_id, status=Job.Status.FAILED, error=FAILED)
        else:
            _set(job_id, status=Job.Status.DONE, redirect_url=outcome.redirect_url, warnings=outcome.warnings)
    finally:
        if in_thread:
            connection.close()


def _set(job_id: str, **fields: object) -> None:
    Job.objects.filter(pk=job_id).update(updated_at=timezone.now(), **fields)


def fail_stale_jobs() -> int:
    cutoff = timezone.now() - timedelta(seconds=settings.JOB_STALE_SECONDS)
    return Job.objects.filter(status__in=(Job.Status.PENDING, Job.Status.RUNNING), updated_at__lt=cutoff).update(
        status=Job.Status.FAILED, error=INTERRUPTED, updated_at=timezone.now()
    )


def get_job(job_id: str, user: User | AnonymousUser) -> Job | None:
    """The user's job, with an interrupted one marked failed; None if unknown or someone else's."""
    if not isinstance(user, User):
        return None
    job = Job.objects.filter(pk=job_id, user=user).first()
    if job is not None and job.is_active:
        fail_stale_jobs()
        job.refresh_from_db()
    return job


def purge_jobs() -> int:
    fail_stale_jobs()
    cutoff = timezone.now() - timedelta(hours=settings.JOB_RETENTION_HOURS)
    deleted, _ = (
        Job.objects.filter(updated_at__lt=cutoff).exclude(status__in=(Job.Status.PENDING, Job.Status.RUNNING)).delete()
    )
    return deleted
