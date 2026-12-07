"""Per-person limits: 5 new jobs an hour, 20 a day, 2 active at a time.

check() sees the owner's jobs from the last day and the current time, and
returns why a new job is refused, or None.
"""

from datetime import UTC, datetime, timedelta

from contracts.job import Job
from contracts.limits import TOO_MANY_ACTIVE_JOBS, TOO_MANY_JOBS, Limits, check
from contracts.status import JobStatus

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
LIMITS = Limits()


def job(minutes_ago: float, status: JobStatus = JobStatus.DONE, n: int = 0) -> Job:
    created = NOW - timedelta(minutes=minutes_ago)
    return Job(f"j-{n}-{minutes_ago}", status, created_at=created, updated_at=created, owner="u-alice")


def test_defaults_match_the_spec():
    assert (LIMITS.per_hour, LIMITS.per_day, LIMITS.active) == (5, 20, 2)
    assert LIMITS.upload_window == timedelta(minutes=15)


def test_no_recent_jobs_is_allowed():
    assert check([], NOW, LIMITS) is None


def test_sixth_job_in_an_hour_is_refused_until_the_oldest_ages_out():
    """Five finished jobs in the last hour: refused, and Retry-After is when the oldest leaves the window."""
    recent = [job(50), job(40), job(30), job(20), job(10)]

    refusal = check(recent, NOW, LIMITS)

    assert refusal.code == TOO_MANY_JOBS
    assert refusal.retry_after == 10 * 60  # the 50-minute-old job ages out in 10 minutes


def test_jobs_older_than_an_hour_count_only_toward_the_day():
    """Five jobs, all over an hour old, leave the hourly window free."""
    recent = [job(61 + i) for i in range(5)]

    assert check(recent, NOW, LIMITS) is None


def test_twenty_first_job_in_a_day_is_refused():
    """Twenty jobs spread over the last day: refused until the oldest is a day old."""
    recent = [job(70 + i * 60) for i in range(20)]  # 70 min to 19 h 10 min ago, so the hour is free

    refusal = check(recent, NOW, LIMITS)

    assert refusal.code == TOO_MANY_JOBS
    assert refusal.retry_after == (24 * 60 - (70 + 19 * 60)) * 60


def test_third_active_job_is_refused_without_a_retry_time():
    """Two jobs being processed block a third; when they finish isn't known, so no Retry-After."""
    recent = [job(5, JobStatus.TRANSCODING), job(3, JobStatus.SPLITTING, n=1)]

    refusal = check(recent, NOW, LIMITS)

    assert refusal.code == TOO_MANY_ACTIVE_JOBS
    assert refusal.retry_after is None


def test_awaiting_upload_counts_only_while_its_policy_is_valid():
    """A job waiting for its upload is active for 15 minutes; after that its policy has expired."""
    fresh = [job(5, JobStatus.AWAITING_UPLOAD), job(10, JobStatus.AWAITING_UPLOAD, n=1)]
    abandoned = [job(20, JobStatus.AWAITING_UPLOAD), job(30, JobStatus.AWAITING_UPLOAD, n=1)]

    assert check(fresh, NOW, LIMITS).code == TOO_MANY_ACTIVE_JOBS
    assert check(abandoned, NOW, LIMITS) is None


def test_finished_jobs_are_not_active():
    recent = [job(5, JobStatus.DONE), job(4, JobStatus.FAILED, n=1)]

    assert check(recent, NOW, LIMITS) is None
