"""Per-person limits on new jobs, and the rule that applies them.

check() is pure: the job store calls it inside the transaction that would
create the job, with the owner's jobs from the last day (LOOKBACK).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from contracts.job import Job
from contracts.status import JobStatus

TOO_MANY_JOBS = "too_many_jobs"
TOO_MANY_ACTIVE_JOBS = "too_many_active_jobs"
HOUR = timedelta(hours=1)
LOOKBACK = timedelta(days=1)  # the day window, and how long a stuck job can count as active

_WORKING = {JobStatus.SPLITTING, JobStatus.TRANSCODING, JobStatus.FINALIZING}


@dataclass(frozen=True)
class Limits:
    per_hour: int = 5
    per_day: int = 20
    active: int = 2
    upload_window: timedelta = timedelta(minutes=15)  # how long an upload policy is valid


@dataclass(frozen=True)
class Refusal:
    code: str
    message: str
    retry_after: int | None  # seconds until a job would be allowed; None when unknown


def is_active(job: Job, now: datetime, limits: Limits) -> bool:
    """Being processed, or waiting for an upload whose policy is still valid."""
    if job.status == JobStatus.AWAITING_UPLOAD:
        return now - job.created_at < limits.upload_window
    return job.status in _WORKING


def check(recent: Sequence[Job], now: datetime, limits: Limits) -> Refusal | None:
    """Why the owner of recent may not start a job now, or None if they may."""
    if sum(is_active(j, now, limits) for j in recent) >= limits.active:
        return Refusal(TOO_MANY_ACTIVE_JOBS, f"at most {limits.active} jobs at a time", None)
    for window, cap in ((HOUR, limits.per_hour), (LOOKBACK, limits.per_day)):
        refusal = _over_window(recent, now, window, cap)
        if refusal:
            return refusal
    return None


def _over_window(recent: Sequence[Job], now: datetime, window: timedelta, cap: int) -> Refusal | None:
    created = sorted(j.created_at for j in recent if now - j.created_at < window)
    if len(created) < cap:
        return None
    # The oldest jobs leave the window first; one slot opens when the (count - cap + 1)th oldest does.
    frees_at = created[len(created) - cap] + window
    retry_after = max(1, int((frees_at - now).total_seconds()))
    return Refusal(TOO_MANY_JOBS, f"at most {cap} new jobs per {_name(window)}", retry_after)


def _name(window: timedelta) -> str:
    return "hour" if window == HOUR else "day"
